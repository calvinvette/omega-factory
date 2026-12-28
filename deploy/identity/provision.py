"""One-time work as a local operator. Only the restricted readers go into the app."""
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.error import HTTPError
from uuid import UUID

from ..jenkins.build import REPOSITORY, artifact, basic, request
from .evidence import selected_secrets

HOME = Path.home() / '.config' / 'omega-factory'
READER = 'factory-reader'
POLICY = 'p, proj:factory:factory-reader, applications, get, factory/factory-demo, allow'


def read_json(path):
    if (path.is_symlink() or not path.is_file() or path.stat().st_uid != os.getuid()
            or path.stat().st_mode & 0o077):
        raise PermissionError('Expected a private, user-owned file at ' + str(path))
    return json.loads(path.read_text())


def jenkins(runtime):
    host = runtime.url('jenkins')
    auth = basic(READER, runtime.values['JENKINS_READER_PASSWORD'])
    for path in ('/manage/', '/job/factory-verify/config.xml'):
        try:
            request('GET', host + path, headers=auth)
        except HTTPError as error:
            if error.code == 403:
                continue
            raise
        raise ValueError('The Jenkins reader must not have administrative or configuration rights')
    result = request('GET', host + '/job/factory-verify/lastSuccessfulBuild/artifact/report.json', headers=auth)
    sha = json.loads(result)['commit']
    if not re.fullmatch('[a-f0-9]{40}', sha):
        raise ValueError('Invalid Factory evidence')
    return sha


def nexus(runtime, sha):
    origin = runtime.url('nexus')
    api = origin + '/service/rest/v1/security/'
    admin = basic('admin', runtime.values['NEXUS_ADMIN_PASSWORD'])
    allowed = [f'nx-repository-view-raw-{REPOSITORY}-read']
    role = request('GET', api + 'roles/' + READER, headers=admin, missing=True)
    if not role:
        request('POST', api + 'roles', headers=admin, data={'id': READER, 'name': READER,
                'description': 'Read Factory evidence only', 'privileges': allowed, 'roles': []})
    else:
        data = json.loads(role)
        if data.get('roles') or data.get('privileges') != allowed:
            raise ValueError('Unexpected Nexus reader permissions')
    users = json.loads(request('GET', api + 'users?userId=' + READER, headers=admin))
    existing = next((u for u in users if u['userId'] == READER), None)
    password = runtime.values['NEXUS_READER_PASSWORD']
    if existing is None:
        request('POST', api + 'users', headers=admin, data={
            'userId': READER, 'firstName': 'Factory', 'lastName': 'Evidence',
            'emailAddress': 'factory-evidence@omega.invalid', 'password': password,
            'status': 'active', 'roles': [READER]})
    elif existing.get('roles') != [READER] or existing['source'] != 'default':
        raise ValueError('Unexpected Nexus user or role')
    request('GET', origin + artifact(sha), headers=basic(READER, password))


def plane(runtime):
    script = Path(__file__).with_name('plane_reader.py').read_text()
    output = runtime.exec('api', 'python', 'manage.py', 'shell', '-c', script,
                          data=runtime.values['PLANE_READER_TOKEN'])
    project, = re.findall(r'^FACTORY_PROJECT=([0-9a-f-]+)$', output, re.MULTILINE)
    return str(UUID(project))


def argo(runtime):
    # Only one named Application. No cluster credentials or Argo administrator token in the portal.
    kubectl = ('kube', 'kubectl', '-n', 'argocd')
    project = json.loads(runtime.exec(*kubectl, 'get', 'appproject', 'factory', '-o', 'json'))
    roles = project['spec'].get('roles', [])
    existing = next((r for r in roles if r['name'] == READER), None)
    if existing is None:
        roles.append({'name': READER, 'policies': [POLICY]})
        patch = [{'op': 'test', 'path': '/metadata/resourceVersion', 'value': project['metadata']['resourceVersion']},
                 {'op': 'add', 'path': '/spec/roles', 'value': roles}]
        runtime.exec(*kubectl, 'patch', 'appproject', 'factory', '--type=json', '-p', json.dumps(patch))
    elif existing.get('policies') != [POLICY] or existing.get('groups'):
        raise ValueError('Unexpected Argo CD evidence permissions')
    api = runtime.url('argocd') + '/api/v1/'
    path = HOME / 'argo-reader.json'
    if path.exists():
        token = read_json(path)['token']
    else:
        session = json.loads(request('POST', api + 'session', data={
            'username': 'admin', 'password': runtime.values['ARGOCD_ADMIN_PASSWORD']}))
        auth = {'Authorization': 'Bearer ' + session['token']}
        url = api + 'projects/factory/roles/' + READER + '/token'
        token = json.loads(request('POST', url, headers=auth, data={'id': 'omega-factory-access'}))['token']
        with tempfile.NamedTemporaryFile(mode='w', dir=HOME, delete=False) as handle:
            json.dump({'token': token}, handle)
        try:
            os.link(handle.name, path)
        finally:
            Path(handle.name).unlink()
    request('GET', api + 'applications/factory-demo', headers={'Authorization': 'Bearer ' + token})
    return token


def prepare(runtime):
    from ..bootstrap import wait
    values = runtime.values
    config = read_json(HOME / 'identity.json')
    host = 'https://' + values['PUBLIC_HOST']
    if (values['PUBLIC_SCHEME'] != 'https' or config['origin'] != host + ':8445'
            or config['issuer'] != host + ':8443/realms/omega'):
        raise ValueError('Use the same HTTPS host for Factory and Identity')
    services = ('GITLAB', 'JENKINS', 'NEXUS', 'MLFLOW', 'PLANE', 'ARGOCD')
    config['tools'] = [host + ':' + values[name + '_PORT'] for name in services]
    sha = jenkins(runtime)
    nexus(runtime, sha)
    secrets = selected_secrets(values)
    secrets['project'] = plane(runtime)
    wait('Argo CD evidence account', lambda: secrets.update(argo=argo(runtime)) or True, timeout=45)
    return {'identity': config, 'services': secrets}
