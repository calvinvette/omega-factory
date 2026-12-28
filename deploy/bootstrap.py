"""Provision the dedicated development services, then prove the candidate crossed the boundaries."""
import json
import re
import subprocess
import time
from urllib.error import HTTPError, URLError

from . import argo, memory
from .config import ROOT
from .local import compatible
from .jenkins.build import PROJECT, REPOSITORY, artifact, basic, evidence, fetch, plane as review_item, request

JOB = '/job/factory-verify/'
HOOK = '/generic-webhook-trigger/invoke'
PUBLISHER = 'factory-publisher'
PRIVILEGES = [f'nx-repository-view-raw-{REPOSITORY}-{action}' for action in ('edit', 'read')]


def wait(label, probe, timeout=360):
    deadline = time.monotonic() + timeout
    while True:
        try:
            result = probe()
            if result:
                return result
        except (URLError, TimeoutError, ConnectionError, subprocess.CalledProcessError):
            pass
        if time.monotonic() >= deadline:
            raise RuntimeError(f'Timed out waiting for {label}')
        time.sleep(3)


def plane(runtime):
    keys = ('PLANE_ADMIN_EMAIL', 'PLANE_ADMIN_PASSWORD', 'PLANE_API_TOKEN', 'PLANE_BOT_PASSWORD')
    runtime.exec('api', 'python', 'manage.py', 'shell', '-c', (ROOT / 'deploy/plane.py').read_text(),
                 data=json.dumps({k: runtime.values[k] for k in keys}))


def nexus(runtime):
    base = runtime.url('nexus') + '/service/rest/v1/'
    password = runtime.values['NEXUS_ADMIN_PASSWORD']
    admin = basic('admin', password)
    try:
        request('GET', base + 'security/roles', headers=admin)
    except HTTPError as error:
        if error.code != 401:
            raise
        first = runtime.exec('nexus', 'cat', '/nexus-data/admin.password').strip()
        request('PUT', base + 'security/users/admin/change-password', data=password.encode(),
                headers={**basic('admin', first), 'Content-Type': 'text/plain'})
    repo = base + 'repositories/raw/hosted'
    existing = request('GET', repo + '/' + REPOSITORY, headers=admin, missing=True)
    if existing is None:
        request('POST', repo, headers=admin, data={'name': REPOSITORY, 'online': True, 'storage': {
            'blobStoreName': 'default', 'strictContentTypeValidation': True, 'writePolicy': 'ALLOW_ONCE',
        }})
    elif json.loads(existing)['storage']['writePolicy'] != 'ALLOW_ONCE':
        raise ValueError('Factory repository must enforce ALLOW_ONCE')
    if json.loads(request('GET', base + 'security/anonymous', headers=admin))['enabled']:
        raise ValueError('Disable anonymous access to Factory Nexus')
    roles = base + 'security/roles'
    role = request('GET', roles + '/' + PUBLISHER, headers=admin, missing=True)
    if role is None:
        request('POST', roles, headers=admin, data={
            'id': PUBLISHER, 'name': PUBLISHER, 'description': 'Read and publish immutable evidence',
            'privileges': PRIVILEGES, 'roles': [],
        })
    elif set(json.loads(role)['privileges']) != set(PRIVILEGES) or json.loads(role)['roles']:
        raise ValueError('Unexpected Nexus publisher permissions')
    users = base + 'security/users'
    result = json.loads(request('GET', users + '?userId=' + PUBLISHER, headers=admin))
    match = next((row for row in result if row['userId'] == PUBLISHER), None)
    if match is None:
        request('POST', users, headers=admin, data={
            'userId': PUBLISHER, 'firstName': 'Factory', 'lastName': 'Publisher', 'roles': [PUBLISHER],
            'emailAddress': 'jenkins@factory.example.org', 'status': 'active',
            'password': runtime.values['NEXUS_PUBLISH_PASSWORD'],
        })
    elif match['roles'] != [PUBLISHER]:
        raise ValueError('Unexpected Nexus publisher account roles')


def jenkins(runtime, path):
    return request('GET', runtime.url('jenkins') + JOB + path,
                   headers=basic('admin', runtime.values['JENKINS_ADMIN_PASSWORD']), missing=True)


def report(runtime):
    data = jenkins(runtime, 'lastSuccessfulBuild/artifact/report.json')
    return json.loads(data) if data else {}


def gitlab(runtime, previous=None):
    config = {k: runtime.values[k] for k in ('GITLAB_WEBHOOK_TOKEN', 'GITLAB_READ_TOKEN', 'GITLAB_ARGO_TOKEN')}
    config['last_verified'] = previous
    result = runtime.exec('gitlab', 'gitlab-rails', 'runner', (ROOT / 'deploy/gitlab.rb').read_text(),
                          data=json.dumps(config))
    match = re.search(r'^FACTORY_REVISION=([a-f0-9]{40})$', result, re.MULTILINE)
    if not match:
        raise RuntimeError('GitLab project provisioning returned no revision')
    return match[1]


def register(runtime):
    namespace = getattr(runtime, 'argo_namespace', 'argocd')
    demo = getattr(runtime, 'demo_namespace', 'factory-demo')
    origin = getattr(runtime, 'gitlab_origin', 'http://gitlab')
    manifests = argo.application(namespace, demo, origin + '/root/factory-demo.git', runtime.values['GITLAB_ARGO_TOKEN'])
    argo.apply(lambda *args, **kw: runtime.exec('kube', 'kubectl', *args, **kw), manifests)


def candidate(app, sha):
    spec = app['spec']
    status = app.get('status', {})
    sync = status.get('sync', {})
    return (spec['project'] == 'factory' and 'automated' not in spec.get('syncPolicy', {})
            and sync.get('status') in ('OutOfSync', 'Synced') and sync.get('revision') == sha
            and not any(c['type'].endswith('Error') for c in status.get('conditions', [])))


def check_argo(runtime, sha):
    api = runtime.url('argocd') + '/api/v1/'
    session = json.loads(request('POST', api + 'session', data={
        'username': 'admin', 'password': runtime.values['ARGOCD_ADMIN_PASSWORD'],
    }))
    auth = {'Authorization': 'Bearer ' + session['token']}
    path = api + 'applications/factory-demo'
    request('GET', path + '?refresh=hard', headers=auth)
    wait('Argo CD to compare the private GitLab revision',
         lambda: candidate(json.loads(request('GET', path, headers=auth)), sha), timeout=210)


def check_build(runtime, sha, blob):
    result = report(runtime)
    if result.get('commit') != sha:
        raise ValueError('No successful Jenkins report for GitLab main')
    proof = evidence(sha, blob)
    received = request('GET', runtime.url('nexus') + artifact(sha),
                       headers=basic(PUBLISHER, runtime.values['NEXUS_PUBLISH_PASSWORD']))
    if received != proof or json.loads(proof)['sha256'] != result.get('sha256'):
        raise ValueError('Jenkins or Nexus evidence does not match GitLab')
    origin = runtime.url('mlflow')
    run = json.loads(request('GET', origin + '/api/2.0/mlflow/runs/get?run_id=' + result['run_id'],
                             headers=getattr(runtime, 'mlflow_headers', {})))['run']
    tags = {t['key']: t['value'] for t in run['data']['tags']}
    if (run['info']['status'] != 'FINISHED' or tags['mlflow.source.git.commit'] != sha
            or tags['factory.sha256'] != result['sha256']):
        raise ValueError('MLflow run does not match GitLab')
    if review_item(runtime.url('plane'), runtime.values['PLANE_API_TOKEN'], sha) != result['work_item_id']:
        raise ValueError('Plane item does not match Jenkins')


def check_hook(runtime, sha):
    # Jenkins hides a rejected webhook behind a 404. Prove the same event matches first.
    url = runtime.url('jenkins') + HOOK
    event = {'object_kind': 'push', 'ref': 'refs/heads/main', 'after': sha, 'checkout_sha': sha,
             'project': {'path_with_namespace': PROJECT}}
    headers = {'gwt-dry-run': 'true', 'X-Gitlab-Token': runtime.values['GITLAB_WEBHOOK_TOKEN']}
    jobs = json.loads(request('POST', url, data=event, headers=headers)).get('jobs', {})
    job = jobs.get('factory-verify', {})
    expected = {'EVENT': 'push', 'PROJECT_PATH': PROJECT, 'GIT_REF': event['ref'], 'REVISION': sha}
    if (set(jobs) != {'factory-verify'} or job.get('triggered') is not True or job.get('id') != 0
            or job.get('resolvedVariables') != expected):
        raise ValueError('The Jenkins dry run did not match the expected GitLab push')
    try:
        request('POST', url, data=event, headers={**headers, 'X-Gitlab-Token': 'invalid'})
    except HTTPError as error:
        if error.code not in (401, 403, 404):
            raise
    else:
        raise ValueError('Jenkins accepted an invalid webhook credential')


def verify(runtime):
    version = request('GET', runtime.url('mlflow') + '/version', headers=getattr(runtime, 'mlflow_headers', {}))
    if not compatible(version.decode().strip()):
        raise ValueError('Factory requires MLflow 3.18.0 or later')
    instance = json.loads(request('GET', runtime.url('plane') + '/api/instances/'))
    if not instance['instance']['is_setup_done'] or instance['config']['enable_signup']:
        raise ValueError('Plane setup is incomplete or public registration is enabled')
    sha, blob = fetch(runtime.url('gitlab'), runtime.values['GITLAB_READ_TOKEN'])
    check_build(runtime, sha, blob)
    check_argo(runtime, sha)
    check_hook(runtime, sha)
    print(f'Verified GitLab {sha}, Jenkins, Nexus, Factory MLflow, Plane and manual Argo CD comparison')


def provision(runtime):
    print('Waiting for private services and provisioning Factory credentials', flush=True)
    wait('agent PostgreSQL', lambda: runtime.exec('agent-db', 'pg_isready', '-h', 'agent-db', '-U', 'postgres', '-d', 'omega_agent'))
    memory.provision(runtime)
    for name, path in [('nexus', '/service/rest/v1/status'), ('mlflow', '/health'), ('plane', '/api/instances/'),
                       ('argocd', '/healthz'), ('gitlab', '/users/sign_in')]:
        headers = getattr(runtime, 'mlflow_headers', {}) if name == 'mlflow' else {}
        wait(name, lambda: request('GET', runtime.url(name) + path, headers=headers, timeout=8) is not None, timeout=900)
    wait('Jenkins job', lambda: jenkins(runtime, 'api/json?tree=name'))
    nexus(runtime)
    plane(runtime)
    print('Setting up GitLab readers and testing the main branch hook', flush=True)
    sha = gitlab(runtime, report(runtime).get('commit'))
    register(runtime)
    wait('Jenkins evidence', lambda: report(runtime).get('commit') == sha)
    verify(runtime)
