"""Render ClusterIP services and native workloads using Compose as the image and environment catalog."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import sys

import yaml

from .. import argo, config
from ..argo import resource

SETTINGS = Path(__file__).with_name('settings.yaml')
PARAM = re.compile(r'\$\{([A-Z_]+)(?::[^}]*)?\}')
PART = 'app.kubernetes.io/part-of'
NAME = 'app.kubernetes.io/name'
MANAGED = 'app.kubernetes.io/managed-by'
CUSTOM = ('jenkins', 'nexus')
DEFAULT_REGISTRY = 'registry.example.org/omega'


def labels(name):
    return {NAME: name, PART: 'omega-factory'}


def private(name, namespace, data):
    encoded = {key: base64.b64encode(value.encode()).decode() for key, value in data.items()}
    return resource('Secret', name, namespace, type='Opaque', data=encoded)


def health(spec, port):
    if 'healthcheck' in spec:
        kind, *cmd = spec['healthcheck']['test']
        if kind == 'CMD-SHELL':
            cmd = ['sh', '-ec', cmd[0].replace('$$', '$')]
        probe = {'exec': {'command': cmd}}
    elif port:
        probe = {'tcpSocket': {'port': port}}
    else:
        return {}
    return {'startupProbe': {**probe, 'periodSeconds': 10, 'timeoutSeconds': 8, 'failureThreshold': 120},
            'readinessProbe': {**probe, 'periodSeconds': 20, 'timeoutSeconds': 8}}


def networks(namespace, cd):
    # Only the repo server may cross from Argo CD to GitLab. Keep development clients away from Stack.
    other = {'namespaceSelector': {'matchLabels': {'kubernetes.io/metadata.name': cd}},
             'podSelector': {'matchLabels': labels('argocd-repo-server')}}
    same: dict[str, dict] = {'podSelector': {}}
    resolver = {'namespaceSelector': {'matchLabels': {'kubernetes.io/metadata.name': 'kube-system'}},
                'podSelector': {'matchLabels': {'k8s-app': 'kube-dns'}}}
    # Ingress policies are additive. Keep the optional TLS gateway outside the application grant.
    peers = {'podSelector': {'matchLabels': {'app.kubernetes.io/part-of': 'omega-factory'}},
             'policyTypes': ['Ingress'], 'ingress': [{'from': [same]}]}
    return [resource('NetworkPolicy', 'factory-private', namespace, 'networking.k8s.io/v1', spec={
        'podSelector': {}, 'policyTypes': ['Ingress', 'Egress'], 'ingress': [],
        'egress': [{'to': [same]}, {'to': [resolver], 'ports': [{'port': 53, 'protocol': p} for p in ('TCP', 'UDP')]}],
    }), resource('NetworkPolicy', 'factory-git', namespace, 'networking.k8s.io/v1', spec={
        'podSelector': {'matchLabels': labels('gitlab')}, 'policyTypes': ['Ingress'],
        'ingress': [{'from': [other], 'ports': [{'port': 80, 'protocol': 'TCP'}]}],
    }), resource('NetworkPolicy', 'argocd-private', cd, 'networking.k8s.io/v1', spec={
        'podSelector': {}, 'policyTypes': ['Ingress'], 'ingress': [],
    }), *(resource('NetworkPolicy', 'factory-peers', ns, 'networking.k8s.io/v1', spec=peers)
          for ns in (namespace, cd))]


class Render:
    def __init__(self, namespace='omega-factory', registry=DEFAULT_REGISTRY, tag='dev', offset=10000,
                 storage_class=None):
        if (not re.fullmatch('[a-z][a-z0-9-]{0,38}[a-z0-9]', namespace) or namespace.startswith('kube-')
                or namespace in ('default', 'omega-stack', 'argocd')):
            raise ValueError('choose a dedicated namespace of 2 to 40 lowercase DNS characters')
        if not re.fullmatch(r'[a-z0-9][a-z0-9.-]*(?::[0-9]{1,5})?(?:/[a-z0-9][a-z0-9._-]*)*', registry):
            raise ValueError('provide a registry prefix without a scheme or credentials')
        if tag in ('latest', 'local') or not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9._-]{0,127}', tag):
            raise ValueError('supply a release tag')
        self.namespace = namespace
        self.cd, self.demo = namespace + '-argocd', namespace + '-demo'
        self.registry, self.tag, self.storage_class = registry, tag, storage_class
        self.public = {key: value for key, value in config.DEFAULTS.items() if key not in config.PRIVATE}
        for key in self.public:
            if key.endswith('_PORT'):
                value = int(self.public[key]) + offset
                if not 1024 <= value <= 65535:
                    raise ValueError('port offset outside unprivileged range')
                self.public[key] = str(value)
        self.settings = yaml.safe_load(SETTINGS.read_text())
        self.services = yaml.safe_load((config.ROOT / 'compose.yml').read_text())['services']
        # The public Podman gateway is outside the cluster installation's trust boundary.
        self.services.pop('gateway')
        order = [s for stage in self.settings['stages'] for s in stage]
        if sorted(order) != sorted(set(self.services) - {'kube'}):
            raise ValueError('Kubernetes stages must cover every service exactly once')

    def ns(self, name):
        return self.cd if name.startswith('argocd-') else self.namespace

    def image(self, name):
        if name in CUSTOM:
            return f'{self.registry}/omega-factory-{name}:{self.tag}'
        return self.services[name]['image']

    def namespaces(self):
        result = []
        for ns in (self.namespace, self.cd, self.demo):
            doc = resource('Namespace', ns)
            doc['metadata']['labels'] = {PART: 'omega-factory', MANAGED: 'omega-factory',
                                         'app.kubernetes.io/instance': self.namespace}
            result.append(doc)
        return result

    def environment(self, name, credentials=None):
        env, protected = [], {}
        public = {**self.public, **config.browser_env(self.public)}
        for key, value in self.services[name].get('environment', {}).items():
            if key.startswith('KUBERNETES_SERVICE_'):
                continue
            value = str(value)
            if set(PARAM.findall(value)) & config.PRIVATE:
                env.append({'name': key, 'valueFrom': {'secretKeyRef': {'name': name + '-env', 'key': key}}})
                if credentials is not None:
                    protected[key] = PARAM.sub(lambda m: credentials[m[1]], value)
            else:
                env.append({'name': key, 'value': PARAM.sub(lambda m: public[m[1]], value)})
        return env, protected

    def secrets(self, credentials):
        docs = []
        for name in self.services:
            _, protected = self.environment(name, credentials)
            if protected:
                docs.append(private(name + '-env', self.ns(name), protected))
        return docs

    def storage(self):
        claims = []
        for name, size in self.settings['storage'].items():
            spec = {'accessModes': ['ReadWriteOnce'], 'resources': {'requests': {'storage': size}}}
            if self.storage_class:
                spec['storageClassName'] = self.storage_class
            claims.append(resource('PersistentVolumeClaim', name, self.namespace, spec=spec))
        return claims

    def service(self, name, port):
        return resource('Service', name, self.ns(name), spec={'type': 'ClusterIP', 'selector': labels(name),
                        'ports': [{'name': 'tcp', 'port': port, 'targetPort': port}]})

    def pod(self, name):
        spec = self.services[name]
        port = self.settings['ports'].get(name)
        container = {'name': name, 'image': self.image(name), 'imagePullPolicy': 'IfNotPresent',
                     'env': self.environment(name)[0], 'resources': {'requests': self.settings['requests'].get(
                         name, {'cpu': '50m', 'memory': '128Mi'})}, **health(spec, port)}
        if port:
            container['ports'] = [{'containerPort': port}]
        if spec.get('mem_limit'):
            container['resources']['limits'] = {'memory': spec['mem_limit'].removesuffix('m') + 'Mi'}
        if 'entrypoint' in spec:
            container['command'] = spec['entrypoint']
        if 'command' in spec:
            container['args'] = [self.cd if arg == 'argocd' else arg.replace('$$', '$') for arg in spec['command']]
        pod = {'containers': [container], 'automountServiceAccountToken': name in argo.ACCOUNTS,
               'enableServiceLinks': False, 'terminationGracePeriodSeconds': 90 if name == 'gitlab' else 30}
        if name in argo.ACCOUNTS:
            pod['serviceAccountName'] = name
        if 'hostname' in spec:
            pod['hostname'] = spec['hostname']
        if name in CUSTOM or name.startswith('argocd-'):
            uid = {'jenkins': 1000, 'nexus': 200}.get(name, 999)
            pod['securityContext'] = {'runAsUser': uid, 'runAsNonRoot': True, 'fsGroup': uid}
            container['securityContext'] = {'allowPrivilegeEscalation': False, 'capabilities': {'drop': ['ALL']},
                                            'readOnlyRootFilesystem': spec.get('read_only', False)}
        mounts, volumes = [], []
        for mapping in spec.get('volumes', []):
            claim, path, *_ = mapping.split(':')
            if claim in ('server-auth', 'controller-auth'):
                continue
            mounts.append({'name': claim, 'mountPath': path})
            volumes.append({'name': claim, 'persistentVolumeClaim': {'claimName': claim}})
        if name in ('nexus', 'gitlab'):
            path, size = ('/dev/shm', '256Mi') if name == 'gitlab' else ('/tmp', '512Mi')
            mounts.append({'name': 'scratch', 'mountPath': path})
            volumes.append({'name': 'scratch', 'emptyDir': {'sizeLimit': size, 'medium': 'Memory' if name == 'gitlab' else ''}})
        if volumes:
            container['volumeMounts'], pod['volumes'] = mounts, volumes
        return pod

    def workload(self, name):
        template = {'metadata': {'labels': labels(name)}, 'spec': self.pod(name)}
        if name == 'migrator':
            template['spec']['restartPolicy'] = 'Never'
            suffix = hashlib.sha256(json.dumps(template, sort_keys=True).encode()).hexdigest()[:10]
            return resource('Job', name + '-' + suffix, self.namespace, 'batch/v1',
                            spec={'template': template, 'backoffLimit': 2, 'ttlSecondsAfterFinished': 3600})
        return resource('Deployment', name, self.ns(name), 'apps/v1', spec={
            'replicas': 1, 'strategy': {'type': 'Recreate'}, 'selector': {'matchLabels': labels(name)},
            'template': template, 'progressDeadlineSeconds': 1800, 'revisionHistoryLimit': 2,
        })

    def infrastructure(self):
        controls = argo.controls(argo.upstream(), self.cd, self.demo)
        services = [self.service(name, port) for name, port in self.settings['ports'].items()]
        return networks(self.namespace, self.cd) + controls + self.storage() + services

    def manifests(self):
        return self.namespaces() + self.infrastructure() + [self.workload(name)
            for stage in self.settings['stages'] for name in stage]


def arguments(parser):
    parser.add_argument('--namespace', default='omega-factory')
    parser.add_argument('--registry', default=DEFAULT_REGISTRY)
    parser.add_argument('--tag', default='dev')
    parser.add_argument('--offset', type=int, default=10000)
    parser.add_argument('--storage-class')
    return parser


if __name__ == '__main__':
    opts = arguments(argparse.ArgumentParser(description=__doc__)).parse_args()
    yaml.safe_dump_all(Render(**vars(opts)).manifests(), sys.stdout, sort_keys=False)
