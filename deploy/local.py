"""Project-scoped Podman / Docker lifecycle. No machine restarts or global context switches."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess as sp
import sys
import tempfile
import time

from .config import DEFAULTS, ROOT, env_path, load

PROJECT = 'omega-factory'
NETWORK = PROJECT + '_default'
MLFLOW_IMAGE = 'ghcr.io/mlflow/mlflow:v3.19.0-full@sha256:12f5b73739987707dd1aad93c2d8b7d6cac0a12afd3562d183ecfc38ac4b216b'
PROBE = '''import json,sys,urllib.request as http
base=sys.argv[1]
version=http.urlopen(base+'/version',timeout=4).read(80).decode().strip()
req=http.Request(base+'/api/2.0/mlflow/experiments/search',b'{"max_results":1}',{'Content-Type':'application/json'})
with http.urlopen(req,timeout=4) as r:
    assert isinstance(json.load(r),dict)
print(version)'''


def compatible(version):
    return bool(re.fullmatch(r'\d+\.\d+\.\d+', version)) and tuple(map(int, version.split('.'))) >= (3, 18, 0)


def tracking(mode, stack_uri, probe):
    if mode not in ('local', 'stack', 'auto'):
        raise ValueError('invalid MLflow mode')
    if mode != 'local' and probe(stack_uri):
        return 'stack', stack_uri
    if mode == 'stack':
        raise RuntimeError('Stack MLflow is unavailable or below 3.18, check the server origin and allowed hosts')
    return 'local', 'http://factory-mlflow:5000'


def engine_env():
    engine = os.environ.get('CONTAINER_ENGINE', 'podman')
    if engine not in ('podman', 'docker'):
        raise ValueError('CONTAINER_ENGINE must be podman or docker')
    env = {k: v for k, v in os.environ.items() if k not in DEFAULTS and not k.startswith('COMPOSE_')}
    if engine == 'podman' and env.get('PODMAN_NATIVE', '1' if sys.platform == 'linux' else '0') == '1':
        env['CONTAINERS_CONF_OVERRIDE'] = str(ROOT / 'deploy/native.conf')
        for key in ('CONTAINER_HOST', 'CONTAINER_CONNECTION', 'DOCKER_HOST', 'DOCKER_CONTEXT'):
            env.pop(key, None)
    return engine, env


@contextmanager
def provider(engine, env):
    # The local API socket is accessible only to the invoking user for this command.
    if engine != 'podman' or env.get('CONTAINERS_CONF_OVERRIDE') != str(ROOT / 'deploy/native.conf'):
        yield [engine, 'compose'], env
        return
    with tempfile.TemporaryDirectory(prefix='factory-api-', dir=env.get('XDG_RUNTIME_DIR')) as tmp:
        # Podman 5 hands PATH alone to its systemd health timers. Pass the native
        # selector through to those units or they query the user's default VM.
        # Restrict the launcher to this private provider and retain no unit files.
        runner = shutil.which('systemd-run')
        if runner and Path('/run/systemd/system').is_dir():
            wrapper = Path(tmp) / 'systemd-run'
            wrapper.write_text('#!/bin/sh\nexec ' + shlex.quote(runner) +
                               ' "--setenv=CONTAINERS_CONF_OVERRIDE=$CONTAINERS_CONF_OVERRIDE" "$@"\n')
            wrapper.chmod(0o700)
            env = dict(env, PATH=tmp + os.pathsep + env['PATH'])
        sock = Path(tmp) / 'engine.sock'
        address = 'unix://' + str(sock)
        with sp.Popen([engine, 'system', 'service', '--time=0', address], env=env, stdout=sp.DEVNULL) as api:
            try:
                for _ in range(300):
                    if sock.exists():
                        break
                    if api.poll() is not None:
                        raise RuntimeError('Podman service did not start')
                    time.sleep(0.1)
                else:
                    raise RuntimeError('timed out opening private Podman socket')
                cli = ['docker', 'compose'] if shutil.which('docker') else ['docker-compose']
                yield cli, dict(env, DOCKER_HOST=address)
            finally:
                api.terminate()
                try:
                    api.wait(timeout=8)
                except sp.TimeoutExpired:
                    api.kill()


class Local:
    def __init__(self, values):
        self.values = values
        self.engine, self.env = engine_env()
        self.mode, self.uri = 'local', 'http://factory-mlflow:5000'

    def run(self, *args, **kwargs):
        return sp.run([self.engine, *args], cwd=ROOT, env=self.env, check=True, **kwargs)

    def probe(self, url):
        try:
            result = self.run('run', '--rm', '--entrypoint', 'python', MLFLOW_IMAGE, '-c', PROBE, url,
                              capture_output=True, text=True, timeout=75)
            return compatible(result.stdout.strip())
        except (sp.CalledProcessError, sp.TimeoutExpired):
            return False

    def select(self):
        self.mode, self.uri = tracking(self.values['MLFLOW_MODE'], self.values['STACK_MLFLOW_URI'], self.probe)
        print(f'MLflow mode {self.mode} ({self.uri})', flush=True)

    @contextmanager
    def connect(self):
        with provider(self.engine, self.env) as (cli, env):
            self.args = [*cli, '--env-file', str(env_path()), '-p', PROJECT, '-f', str(ROOT / 'compose.yml')]
            self.provider_env = dict(env, MLFLOW_TRACKING_URI=self.uri)
            yield self

    def compose(self, *args, **kwargs):
        return sp.run([*self.args, *args], env=self.provider_env, cwd=ROOT, check=True, **kwargs)

    def up(self):
        self.compose('config', '--quiet')
        if self.mode == 'local':
            self.compose('--profile', 'fallback', 'up', '-d', '--no-build', 'factory-mlflow')
        self.compose('up', '-d', '--no-build', 'gitlab', 'nexus', 'kube', 'argocd-redis', 'plane', 'agent-db')
        from .argo import initialize
        initialize(self)
        self.compose('up', '-d', '--no-build', 'argocd-server', 'argocd-application-controller', 'jenkins')
        from .bootstrap import provision
        provision(self)
        if self.mode == 'stack':
            self.compose('--profile', 'fallback', 'stop', 'factory-mlflow', 'mlflow-db')

    def exec(self, name, *args, data=None):
        return self.compose('exec', '-T', name, *args, input=data, text=True, capture_output=True).stdout

    def url(self, service):
        host = self.values['BIND_HOST']
        if host == '0.0.0.0':
            host = '127.0.0.1'
        return f'http://{host}:{self.values[service.upper() + "_PORT"]}'

    def build(self):
        for name in ('nexus', 'jenkins', 'kube'):
            self.run('build', '-f', f'deploy/{name}/Containerfile', '-t',
                     f'localhost/omega-factory-{name}:local', f'deploy/{name}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['dev', 'up', 'down', 'stop', 'ps', 'logs', 'build', 'config',
                                            'verify', 'bootstrap', 'verify-agents', 'engine', 'compose'])
    parser.add_argument('args', nargs=argparse.REMAINDER)
    opts = parser.parse_args()
    action = opts.command
    runtime = Local(load(setup=action == 'dev'))
    if action == 'engine':
        runtime.run(*opts.args)
        return
    if action in ('build', 'dev'):
        runtime.build()
        if action == 'build':
            return
    if action in ('up', 'dev', 'bootstrap', 'verify', 'verify-agents', 'compose'):
        runtime.select()
    with runtime.connect():
        if action in ('up', 'dev'):
            runtime.up()
        elif action == 'verify-agents':
            from .memory import verify_agents
            verify_agents(runtime)
        elif action in ('verify', 'bootstrap'):
            from .bootstrap import provision, verify
            {'verify': verify, 'bootstrap': provision}[action](runtime)
        elif action == 'compose':
            runtime.compose(*opts.args)
        elif action == 'config':
            runtime.compose('--profile', 'fallback', 'config', '--quiet')
        else:
            runtime.compose('--profile', 'fallback', action, *opts.args)


if __name__ == '__main__':
    try:
        main()
    except sp.CalledProcessError as error:
        sys.exit(f'Factory command failed (exit {error.returncode}). Check service status and private logs.')
    except (ValueError, RuntimeError, OSError) as error:
        sys.exit(str(error))
