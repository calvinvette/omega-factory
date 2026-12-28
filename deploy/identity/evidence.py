"""Only the trusted Factory demo pipeline is visible. No caller-supplied URLs or jobs."""
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from threading import Lock
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener
from uuid import UUID

from ..jenkins.build import MARKER, PROJECT, REF, WORKSPACE, Direct, artifact, basic
from .security import AccessError

JOB = 'http://jenkins:8080/job/factory-verify/'
PLANE = 'http://api:8000' + WORKSPACE
CHECKS = ('GitLab', 'Jenkins', 'Nexus', 'MLflow', 'Plane', 'Argo CD')
FAILURES = (HTTPException, OSError, KeyError, IndexError, ValueError, TypeError, AttributeError, StopIteration)


def selected_secrets(values):
    return {key: values[key] for key in ('GITLAB_READ_TOKEN', 'GITLAB_WEBHOOK_TOKEN', 'JENKINS_READER_PASSWORD',
                                         'NEXUS_READER_PASSWORD', 'PLANE_READER_TOKEN')}


def call(url, headers=None, *, data=None):
    headers = dict(headers or {})
    if data is not None:
        headers['Content-Type'] = 'application/json'
        data = json.dumps(data).encode()
    with build_opener(ProxyHandler({}), Direct()).open(Request(url, data=data, headers=headers), timeout=6) as r:
        content = r.read(1048577)
        if len(content) > 1048576:
            raise ValueError('Unexpected response size')
        return content


def check(condition):
    if not condition:
        raise ValueError('Evidence does not match the candidate')


def checked(fn, *args):
    try:
        return fn(*args)
    except FAILURES:
        return None


class Evidence:
    def __init__(self, secrets):
        self.secrets = secrets
        self.trigger = Lock()
        self.next_build = 0.0
        self.refresh = Lock()
        self.cached = None
        self.until = 0.0

    def head(self):
        git = basic('factory-jenkins', self.secrets['GITLAB_READ_TOKEN'])
        refs = call('http://gitlab/' + PROJECT + '.git/info/refs?service=git-upload-pack', git)
        # The v0 ref advertisement includes the default branch even without a checkout.
        sha, = re.findall(rb'([a-f0-9]{40}) refs/heads/main(?=[\0\n])', refs)
        return sha.decode()

    def jenkins(self):
        auth = basic('factory-reader', self.secrets['JENKINS_READER_PASSWORD'])
        data = json.loads(call(JOB + 'lastBuild/api/json?tree=number,building,result,timestamp', auth))
        number = int(data['number'])
        check(number > 0)
        if data['building'] or data['result'] != 'SUCCESS':
            return number, 'Running' if data['building'] else 'Check build', {}
        report = json.loads(call(JOB + str(number) + '/artifact/report.json', auth))
        check(report['path'] == MARKER and report['project'] == PROJECT)
        check(re.fullmatch('[a-f0-9]{64}', report['sha256']) and re.fullmatch('[a-f0-9]{40}', report['commit']))
        check(re.fullmatch('[a-f0-9]{32}', report['run_id']))
        check(str(UUID(report['work_item_id'])) == report['work_item_id'])
        return number, 'Passed', report

    def nexus(self, sha, report):
        auth = basic('factory-reader', self.secrets['NEXUS_READER_PASSWORD'])
        data = json.loads(call('http://nexus:8081' + artifact(sha), auth))
        check(data == {k: report[k] for k in ('sha256', 'project', 'commit', 'path')})
        return 'SHA-256 ' + report['sha256'][:12]

    def mlflow(self, sha, report):
        path = 'http://factory-mlflow:5000/api/2.0/mlflow/runs/get?run_id=' + report['run_id']
        run = json.loads(call(path))['run']
        tags = {t['key']: t['value'] for t in run['data']['tags']}
        check(run['info']['status'] == 'FINISHED' and tags['mlflow.source.git.commit'] == sha
              and tags['factory.sha256'] == report['sha256'])
        return 'Run ' + report['run_id'][:12]

    def plane(self, sha, report):
        auth = {'X-API-Key': 'plane_api_' + self.secrets['PLANE_READER_TOKEN']}
        project = UUID(self.secrets['project'])
        params = urlencode({'external_source': 'omega-factory', 'external_id': sha})
        item = json.loads(call(PLANE + str(project) + '/work-items/?' + params, auth))
        check(item['id'] == report['work_item_id'] and item['external_id'] == sha
              and item['external_source'] == 'omega-factory')
        return 'FACT-' + str(int(item['sequence_id']))

    def argo(self, sha):
        path = 'http://argocd-server:8080/api/v1/applications/factory-demo'
        app = json.loads(call(path, {'Authorization': 'Bearer ' + self.secrets['argo']}))
        spec, status = app['spec'], app['status']
        check(spec['project'] == 'factory' and 'automated' not in spec.get('syncPolicy', {}))
        check(not any(c['type'].endswith('Error') for c in status.get('conditions', [])))
        sync = status['sync']
        check(sha and sync['revision'] == sha and sync['status'] in ('Synced', 'OutOfSync'))
        return 'In sync' if sync['status'] == 'Synced' else 'Awaiting manual sync'

    def snapshot(self):
        # Auth is checked for every request. Cache only the shared, sanitized project state.
        with self.refresh:
            if self.cached is not None and time.monotonic() < self.until:
                return self.cached
            with ThreadPoolExecutor(max_workers=4) as pool:
                src = pool.submit(checked, self.head)
                job = pool.submit(checked, self.jenkins)
                sha = src.result()
                argo = pool.submit(checked, self.argo, sha) if sha else None
                number, status, raw = job.result() or (None, 'Unavailable', None)
                report: dict[str, str] = dict(raw) if raw else {}
                matched = bool(sha and report.get('commit') == sha)
                details = [sha and 'main · ' + sha[:12], f'#{number} · {status}' if number else None]
                if report and not matched:
                    details[1] = f'#{number} · Different revision'
                jobs = [pool.submit(checked, f, sha, report) for f in (self.nexus, self.mlflow, self.plane)] if matched else []
                details.extend([job.result() for job in jobs] if matched else [None] * 3)
                details.append(argo.result() if argo else None)
            checks = [{'name': k, 'ok': bool(v) if k != 'Jenkins' else matched, 'detail': v or 'Unverified'}
                      for k, v in zip(CHECKS, details)]
            self.cached = {'revision': sha, 'checks': checks, 'checkedAt': int(time.time()),
                           'build': number, 'running': status == 'Running'}
            self.until = time.monotonic() + 5
            return self.cached

    def verify(self, expected):
        # One queue per project. Re-read main here and again in the job to reject stale requests.
        with self.trigger:
            if time.monotonic() < self.next_build:
                raise AccessError(429)
            sha = self.head()
            if not sha or sha != expected:
                raise AccessError(409)
            event = {'object_kind': 'push', 'ref': REF, 'after': sha, 'checkout_sha': sha,
                     'project': {'path_with_namespace': PROJECT}}
            result = json.loads(call('http://jenkins:8080/generic-webhook-trigger/invoke',
                                     {'X-Gitlab-Token': self.secrets['GITLAB_WEBHOOK_TOKEN']}, data=event))
            jobs = result['jobs']
            check(set(jobs) == {'factory-verify'} and jobs['factory-verify']['triggered'] is True)
            self.next_build = time.monotonic() + 30
            self.until = 0.0
            return {'queued': sha}
