"""Explicit-context installation and operator port forwards for Omega Factory."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import selectors
import subprocess as sp
import sys
from threading import Thread
import time

from .. import argo, bootstrap, config, memory
from ..local import MLFLOW_IMAGE, MLFLOW_URI
from .render import DEFAULT_REGISTRY, Render, arguments, labels, private, resource


class Cluster:
    def __init__(self, context, render):
        if not context.strip() or context.startswith('-'):
            raise ValueError('an explicit Kubernetes context is required')
        self.command = ['kubectl', '--context', context]
        self.render = render
        self.argo_namespace, self.demo_namespace = render.cd, render.demo
        self.gitlab_origin = f'http://gitlab.{render.namespace}.svc.cluster.local'
        state = Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config')) / 'omega-factory'
        scope = hashlib.sha256(context.encode()).hexdigest()[:16]
        self.env_file = state / scope / (render.namespace + '.env')
        self.values = {}

    def kubectl(self, *args, data=None, timeout=300):
        return sp.run([*self.command, *args], text=True, input=data, check=True, timeout=timeout,
                      capture_output=True).stdout

    def exec(self, name, *args, data=None):
        if name == 'kube':
            if args[0] != 'kubectl':
                raise ValueError('the Kubernetes backend only accepts kubectl operations')
            return self.kubectl(*args[1:], data=data)
        stdin = ['-i'] if data is not None else []
        return self.kubectl('-n', self.render.ns(name), 'exec', *stdin, 'deployment/' + name, '--', *args,
                            data=data, timeout=600)

    def url(self, service):
        return 'http://127.0.0.1:' + self.render.public[service.upper() + '_PORT']

    def check_ownership(self):
        existing = False
        for doc in self.render.namespaces():
            name = doc['metadata']['name']
            result = self.kubectl('get', 'namespace', name, '--ignore-not-found', '-o', 'json')
            if not result.strip():
                continue
            existing = True
            actual = json.loads(result)['metadata'].get('labels', {})
            if any(actual.get(key) != value for key, value in doc['metadata']['labels'].items()):
                raise ValueError('refusing unmanaged namespace ' + name)
        return existing

    def credentials(self, create=False):
        if not create and not self.env_file.is_file():
            raise ValueError(f'missing cluster credentials at {self.env_file}, restore the private file first')
        self.env_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        previous = os.environ.get('FACTORY_ENV_FILE')
        try:
            os.environ['FACTORY_ENV_FILE'] = str(self.env_file)
            self.values = config.load(setup=create)
        finally:
            if previous is None:
                os.environ.pop('FACTORY_ENV_FILE', None)
            else:
                os.environ['FACTORY_ENV_FILE'] = previous
        self.values.update(self.render.public)
        print(f'Cluster credentials at {self.env_file}', flush=True)

    def ensure_crds(self, install):
        crds = [d for d in argo.upstream() if d['kind'] == 'CustomResourceDefinition']
        names = ['crd/' + d['metadata']['name'] for d in crds]
        present = self.kubectl('get', *names, '--ignore-not-found', '-o', 'name').splitlines()
        if len(present) != len(names):
            if present or not install:
                raise ValueError('Argo CD CRDs missing or incomplete. Install compatible CRDs or opt into a fresh install.')
            # Create only. Another Argo installation may own the cluster-wide CRDs.
            for crd in crds:
                self.kubectl('create', '-f', '-', data=json.dumps(crd))
        self.kubectl('wait', '--for=condition=Established', '--timeout=90s', *names)

    def install(self, install_crds=False):
        render = self.render
        if render.registry == DEFAULT_REGISTRY or render.tag == 'dev':
            raise ValueError('supply a real registry and a versioned image tag')
        existing = self.check_ownership()
        self.credentials(create=not existing)
        self.ensure_crds(install_crds)
        argo.apply(self.kubectl, render.namespaces())
        argo.apply(self.kubectl, render.infrastructure())
        protected = render.secrets(self.values)
        protected.append(private('agent-client', render.namespace, {'AGENT_DATABASE_URI': memory.database_uri(self.values)}))
        if not self.kubectl('-n', self.argo_namespace, 'get', 'secret/argocd-secret', '--ignore-not-found', '-o', 'name').strip():
            protected.append(argo.password_secret(self.argo_namespace, self.values['ARGOCD_ADMIN_PASSWORD']))
        argo.apply(self.kubectl, protected)
        for stage in render.settings['stages']:
            print('Starting ' + ', '.join(stage), flush=True)
            docs = [render.workload(name) for name in stage]
            argo.apply(self.kubectl, docs)
            for doc in docs:
                ns = doc['metadata']['namespace']
                name = doc['metadata']['name']
                action = (['wait', '--for=condition=complete', 'job/' + name] if doc['kind'] == 'Job'
                          else ['rollout', 'status', 'deployment/' + name])
                self.kubectl('-n', ns, *action, '--timeout=1800s', timeout=1830)
        with self.forward():
            bootstrap.provision(self)

    @contextmanager
    def forward(self):
        def drain(stream):
            # kubectl writes one line per connection even after the readiness message.
            for _ in stream:
                pass

        processes = []
        readers = []
        try:
            with selectors.DefaultSelector() as selector:
                for key, service in self.render.settings['forward'].items():
                    port = self.render.public[key.upper() + '_PORT']
                    target = self.render.settings['ports'][service]
                    cmd = [*self.command, '-n', self.render.ns(service), 'port-forward', '--address', '127.0.0.1',
                           'service/' + service, f'{port}:{target}']
                    proc = sp.Popen(cmd, text=True, stdout=sp.PIPE)
                    processes.append(proc)
                    assert proc.stdout is not None
                    selector.register(proc.stdout, selectors.EVENT_READ, (key, proc.stdout))
                deadline = time.monotonic() + 90
                while selector.get_map():
                    if time.monotonic() >= deadline:
                        raise RuntimeError('Kubernetes port forwarding timed out')
                    for event, _ in selector.select(timeout=1):
                        name, stream = event.data
                        if not stream.readline().startswith('Forwarding from 127.0.0.1:'):
                            raise RuntimeError('could not forward ' + name)
                        selector.unregister(stream)
                        reader = Thread(target=drain, args=(stream,), daemon=True)
                        reader.start()
                        readers.append(reader)
                        print(name, self.url(name), flush=True)
            yield processes
        finally:
            for proc in processes:
                proc.terminate()
            for proc in processes:
                try:
                    proc.wait(timeout=5)
                except sp.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            for reader in readers:
                reader.join()
            for proc in processes:
                if proc.stdout:
                    proc.stdout.close()

    def verify_agents(self):
        name = 'verify-agents-' + secrets.token_hex(4)
        target = self.render.namespace
        env = [{'name': 'MLFLOW_TRACKING_URI', 'value': MLFLOW_URI},
               {'name': 'MLFLOW_DISABLE_TELEMETRY', 'value': 'true'},
               {'name': 'AGENT_DATABASE_URI', 'valueFrom': {'secretKeyRef': {
                   'name': 'agent-client', 'key': 'AGENT_DATABASE_URI'}}}]
        container = {'image': MLFLOW_IMAGE, 'name': 'verify', 'env': env,
                     'command': ['python', '-u', '-c', memory.ADAPTER.read_text(), 'verify']}
        pod = {'containers': [container], 'restartPolicy': 'Never', 'automountServiceAccountToken': False}
        job = resource('Job', name, target, 'batch/v1', spec={'ttlSecondsAfterFinished': 600, 'backoffLimit': 0,
                       'template': {'metadata': {'labels': labels('verify-agents')}, 'spec': pod}})
        self.kubectl('create', '-f', '-', data=json.dumps(job))
        self.kubectl('-n', target, 'wait', '--for=condition=complete', 'job/' + name, '--timeout=300s', timeout=320)
        print(self.kubectl('-n', target, 'logs', 'job/' + name))


def main():
    parser = arguments(argparse.ArgumentParser(description=__doc__))
    parser.add_argument('action', choices=['deploy', 'forward', 'verify', 'verify-agents'])
    parser.add_argument('--context', required=True)
    parser.add_argument('--install-crds', action='store_true')
    options = vars(parser.parse_args())
    action, context = options.pop('action'), options.pop('context')
    install_crds = options.pop('install_crds')
    runtime = Cluster(context, Render(**options))
    if action == 'deploy':
        runtime.install(install_crds)
        return
    if not runtime.check_ownership():
        raise ValueError('Factory installation was not found')
    if action == 'verify-agents':
        runtime.verify_agents()
        return
    with runtime.forward() as ports:
        if action == 'verify':
            runtime.credentials()
            bootstrap.verify(runtime)
        else:
            while all(proc.poll() is None for proc in ports):
                time.sleep(1)
            raise RuntimeError('a Kubernetes port forward closed')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (sp.SubprocessError, ValueError, RuntimeError, OSError) as error:
        # kubectl validation errors can echo whole Secret objects. Never print its captured output.
        if isinstance(error, sp.SubprocessError):
            sys.exit('Kubernetes command failed. Inspect the selected context, rollout status and service logs.')
        sys.exit(str(error))
