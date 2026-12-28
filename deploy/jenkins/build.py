"""Trusted Jenkins job. Inspect data using Git plumbing, never run the repository."""
import base64
import hashlib
import html
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

PROJECT = 'root/factory-demo'
REF = 'refs/heads/main'
MARKER = 'gitops/marker.json'
EXPERIMENT = 'Omega Factory CI'
WORKSPACE = '/api/v1/workspaces/omega/projects/'
REPOSITORY = 'factory-evidence'


class Direct(HTTPRedirectHandler):
    def redirect_request(self, *args):
        # Never forward API credentials to a redirect target.
        return None


def basic(user, password):
    token = base64.b64encode(f'{user}:{password}'.encode()).decode()
    return {'Authorization': 'Basic ' + token}


def request(method, url, *, headers=None, data=None, missing=False, timeout=30):
    headers = dict(headers or {})
    if data is not None and not isinstance(data, bytes):
        data = json.dumps(data).encode()
        headers.setdefault('Content-Type', 'application/json')
    try:
        req = Request(url, method=method, headers=headers, data=data)
        with build_opener(ProxyHandler({}), Direct()).open(req, timeout=timeout) as response:
            return response.read()
    except HTTPError as error:
        error.close()
        if error.code == 404 and missing:
            return None
        raise


def revision(event):
    sha = event.get('REVISION', '')
    if (event.get('PROJECT_PATH') != PROJECT or event.get('GIT_REF') != REF or event.get('EVENT') != 'push'
            or not re.fullmatch('[0-9a-f]{40}', sha) or sha == '0' * 40):
        raise ValueError('expected a main branch push from the Factory demo')
    return sha


def fetch(url, password, sha=None):
    with tempfile.TemporaryDirectory() as repo:
        def git(*args, **extra):
            # Keep credentials out of command arguments, the URL, disk and child process logs.
            env = dict(PATH=os.environ['PATH'], HOME=repo, GIT_TERMINAL_PROMPT='0',
                       GIT_CONFIG_NOSYSTEM='1', **extra)
            return subprocess.run(['git', *args], env=env, cwd=repo, timeout=75, check=True,
                                  capture_output=True).stdout

        git('init', '--bare', '--quiet')
        git('-c', 'http.followRedirects=false', 'fetch', '--depth=1', '--no-tags', url + '/' + PROJECT + '.git',
            REF, GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='http.extraHeader',
            GIT_CONFIG_VALUE_0='Authorization: ' + basic('factory-jenkins', password)['Authorization'])
        head = git('rev-parse', 'FETCH_HEAD').decode().strip()
        if sha is not None and sha != head:
            raise ValueError('event revision differs from the GitLab main branch')
        if git('ls-tree', '-r', '--name-only', head, 'gitops').decode().splitlines() != [MARKER]:
            raise ValueError('only the demo marker is supported under gitops/')
        blob = head + ':' + MARKER
        if int(git('cat-file', '-s', blob)) > 16384:
            raise ValueError('oversized marker')
        return head, git('cat-file', 'blob', blob)


def evidence(sha, blob):
    doc = json.loads(blob)
    if (not isinstance(doc, dict) or set(doc) != {'apiVersion', 'kind', 'metadata', 'data'}
            or doc['apiVersion'] != 'v1' or doc['kind'] != 'ConfigMap'
            or doc['metadata'] != {'name': 'factory-evidence'} or not isinstance(doc['data'], dict)
            or not doc['data'] or not all(isinstance(v, str) for v in doc['data'].values())):
        raise ValueError('expected only a factory-evidence ConfigMap with string data')
    return json.dumps({'commit': sha, 'project': PROJECT, 'path': MARKER,
                       'sha256': hashlib.sha256(blob).hexdigest()}, sort_keys=True).encode()


def artifact(sha):
    return f'/repository/{REPOSITORY}/builds/{sha}/evidence.json'


def publish(origin, password, sha, content):
    url = origin + artifact(sha)
    headers = basic('factory-publisher', password)
    existing = request('GET', url, headers=headers, missing=True)
    if existing is None:
        request('PUT', url, data=content, headers={**headers, 'Content-Type': 'application/json'})
        existing = request('GET', url, headers=headers)
    if existing != content:
        raise ValueError('Nexus evidence mismatch, refusing to replace it')


def tracking(origin, sha, links, checksum):
    api = origin + '/api/2.0/mlflow/'
    existing = request('GET', api + 'experiments/get-by-name?' + urlencode({'experiment_name': EXPERIMENT}),
                       missing=True)
    if existing is None:
        experiment = json.loads(request('POST', api + 'experiments/create', data={'name': EXPERIMENT}))['experiment_id']
    else:
        experiment = json.loads(existing)['experiment']['experiment_id']
    runs = json.loads(request('POST', api + 'runs/search', data={
        'experiment_ids': [experiment], 'max_results': 2, 'run_view_type': 'ALL',
        'filter': f"tags.`mlflow.source.git.commit` = '{sha}'",
    })).get('runs', [])
    identity = {'mlflow.source.git.commit': sha, 'mlflow.source.name': PROJECT, 'factory.sha256': checksum}
    if len(runs) > 1:
        raise ValueError('Multiple MLflow runs for this commit. Inspect the candidate before retrying.')
    if runs:
        info = runs[0]['info']
        recorded = {t['key']: t['value'] for t in runs[0]['data']['tags']}
        if (info.get('experiment_id') != experiment or info.get('lifecycle_stage') != 'active'
                or not identity.items() <= recorded.items()):
            raise ValueError('MLflow evidence mismatch')
    else:
        tags = {**links, **identity}
        info = json.loads(request('POST', api + 'runs/create', data={
            'experiment_id': experiment, 'start_time': int(time.time() * 1000), 'run_name': 'verify-' + sha[:12],
            'tags': [{'key': key, 'value': value} for key, value in tags.items()],
        }))['run']['info']
    if info['status'] not in ('RUNNING', 'FINISHED'):
        raise ValueError('Refusing to replace the outcome of an existing MLflow run')
    if info['status'] == 'RUNNING':
        request('POST', api + 'runs/update', data={'run_id': info['run_id'], 'status': 'FINISHED',
                                                   'end_time': int(time.time() * 1000)})
    return info['run_id']


def plane(origin, token, sha, links=None, run_id=None):
    headers = {'X-API-Key': 'plane_api_' + token}
    projects = json.loads(request('GET', origin + WORKSPACE, headers=headers))
    project = next(row for row in projects['results'] if row['identifier'] == 'FACT')
    endpoint = origin + WORKSPACE + project['id'] + '/work-items/'
    key = {'external_source': 'omega-factory', 'external_id': sha}
    item = request('GET', endpoint + '?' + urlencode(key), headers=headers, missing=True)
    if item is None and links is not None:
        anchors = ' · '.join(f'<a href="{html.escape(url, quote=True)}">{title}</a>' for title, url in links.items())
        item = request('POST', endpoint, headers=headers, data={
            **key, 'name': f'Review Factory candidate {sha[:12]}',
            'description_html': f'<p>{anchors}</p><p>MLflow run {run_id}</p><p>Manual Argo CD sync pending review.</p>',
        })
    if item is None:
        raise ValueError('missing Plane review item')
    result = json.loads(item)
    if result.get('external_id') != sha or result.get('external_source') != key['external_source']:
        raise ValueError('Plane returned an unrelated item')
    return result['id']


def main():
    env = os.environ
    sha = revision(env)
    _, blob = fetch(env['GITLAB_URL'], env['GITLAB_READ_TOKEN'], sha)
    content = evidence(sha, blob)
    publish(env['NEXUS_URL'], env['NEXUS_PUBLISH_PASSWORD'], sha, content)
    links = {'GitLab': f"{env['GITLAB_PUBLIC_URL']}/{PROJECT}/-/commit/{sha}",
             'Nexus': env['NEXUS_PUBLIC_URL'] + artifact(sha), 'Jenkins': env['BUILD_URL']}
    run_id = tracking(env['MLFLOW_TRACKING_URI'], sha, links, json.loads(content)['sha256'])
    item_id = plane(env['PLANE_URL'], env['PLANE_API_TOKEN'], sha, links, run_id)
    report = {**json.loads(content), 'run_id': run_id, 'work_item_id': item_id, 'links': links}
    Path('report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f'Verified {sha} · MLflow {run_id} · Plane {item_id}')


if __name__ == '__main__':
    main()
