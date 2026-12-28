"""Install the same restricted Argo CD control plane in K3s and Kubernetes."""
import base64
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import time
from urllib.error import HTTPError
from urllib.request import urlopen

import yaml

RELEASE = 'v3.6.7'
URL = f'https://raw.githubusercontent.com/argoproj/argo-cd/{RELEASE}/manifests/install.yaml'
SHA = 'd66136c93d0bb5af563e5dc784dfdf1276e13a2e2dbcd559454c84ebebcfbb04'
SERVER = 'https://kubernetes.default.svc'
RBAC = 'rbac.authorization.k8s.io'
ACCOUNTS = ('argocd-application-controller', 'argocd-server')
READ = ['get', 'list', 'watch']


def templates(content):
    if hashlib.sha256(content).hexdigest() != SHA:
        raise ValueError('Argo CD install digest mismatch')
    return list(yaml.load_all(content, Loader=getattr(yaml, 'CSafeLoader', yaml.SafeLoader)))


def upstream():
    path = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'omega-factory' / f'argo-{RELEASE}.yaml'
    if path.is_file():
        return templates(path.read_bytes())
    for delay in (1, 2, 4, None):
        try:
            with urlopen(URL, timeout=60) as stream:
                content = stream.read()
            break
        except HTTPError as error:
            if delay is None or error.code not in (500, 502, 503, 504):
                raise
            error.close()
            time.sleep(delay)
    docs = templates(content)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return docs


def resource(kind, name, namespace=None, api='v1', **attrs):
    metadata = {'name': name}
    if namespace:
        metadata['namespace'] = namespace
    return {'apiVersion': api, 'kind': kind, 'metadata': metadata, **attrs}


def secret(name, namespace, values, **labels):
    data = {key: base64.b64encode(value.encode()).decode() for key, value in values.items()}
    doc = resource('Secret', name, namespace, data=data, type='Opaque')
    doc['metadata']['labels'] = {'app.kubernetes.io/part-of': 'argocd', **labels}
    return doc


def access(namespace, demo):
    roles = []
    for suffix, ns, resources, verbs, accounts in [
        ('discovery', None, ['namespaces'], READ, ACCOUNTS),
        ('sync', demo, ['configmaps'], [*READ, 'create', 'update', 'patch', 'delete'], ACCOUNTS[:1]),
        ('view', demo, ['configmaps'], READ, ACCOUNTS[1:]),
    ]:
        kind = 'Role' if ns else 'ClusterRole'
        name = f'{namespace}-{suffix}'
        subjects = [{'kind': 'ServiceAccount', 'name': sa, 'namespace': namespace} for sa in accounts]
        roles.append(resource(kind, name, ns, RBAC + '/v1', rules=[
            {'apiGroups': [''], 'resources': resources, 'verbs': verbs},
        ]))
        roles.append(resource(kind + 'Binding', name, ns, RBAC + '/v1', subjects=subjects,
                              roleRef={'kind': kind, 'apiGroup': RBAC, 'name': name}))
    return roles


def controls(docs, namespace, demo):
    resources = []
    for doc in docs:
        name = doc['metadata']['name']
        if doc['kind'] == 'ConfigMap':
            if name == 'argocd-cm':
                doc['data'] = {'resource.respectRBAC': 'strict', 'users.anonymous.enabled': 'false'}
        elif doc['kind'] not in ('ServiceAccount', 'Role', 'RoleBinding') or name not in ACCOUNTS:
            continue
        doc['metadata']['namespace'] = namespace
        for subject in doc.get('subjects', []):
            subject['namespace'] = namespace
        resources.append(doc)
    return resources + access(namespace, demo)


def password_secret(namespace, password):
    result = subprocess.run(['htpasswd', '-niBC', '10', 'admin'], input=password + '\n',
                            capture_output=True, text=True, check=True)
    return secret('argocd-secret', namespace, {
        'admin.password': result.stdout.strip().split(':', 1)[1].replace('$2y$', '$2a$'),
        'admin.passwordMtime': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'server.secretkey': secrets.token_urlsafe(32),
    })


def application(namespace, demo, url, token):
    destination = {'server': SERVER, 'namespace': demo}
    project = resource('AppProject', 'factory', namespace, 'argoproj.io/v1alpha1', spec={
        'sourceRepos': [url], 'destinations': [destination],
        'namespaceResourceWhitelist': [{'group': '', 'kind': 'ConfigMap'}],
    })
    repository = secret('factory-demo-repo', namespace, {
        'type': 'git', 'project': 'factory', 'url': url, 'username': 'factory-argo', 'password': token,
    }, **{'argocd.argoproj.io/secret-type': 'repository'})
    app = resource('Application', 'factory-demo', namespace, 'argoproj.io/v1alpha1', spec={
        'project': 'factory', 'destination': destination,
        'source': {'repoURL': url, 'path': 'gitops', 'targetRevision': 'main'},
    })
    return [project, repository, app]


def apply(kubectl, docs):
    kubectl('apply', '--server-side', '--field-manager=omega-factory', '-f', '-',
            data=json.dumps({'apiVersion': 'v1', 'kind': 'List', 'items': docs}))


def initialize(runtime):
    def kubectl(*args, **kwargs):
        return runtime.exec('kube', 'kubectl', *args, **kwargs)

    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        try:
            if kubectl('get', '--raw=/readyz').strip() == 'ok':
                break
        except subprocess.CalledProcessError:
            pass
        time.sleep(2)
    else:
        raise RuntimeError('Factory Kubernetes API did not become ready')
    namespace, demo = 'argocd', 'factory-demo'
    docs = upstream()
    crds = [doc for doc in docs if doc['kind'] == 'CustomResourceDefinition']
    apply(kubectl, [resource('Namespace', ns) for ns in (namespace, demo)] + crds)
    kubectl('wait', '--for=condition=Established', '--timeout=60s',
            *['crd/' + doc['metadata']['name'] for doc in crds])
    apply(kubectl, controls(docs, namespace, demo))
    if not kubectl('-n', namespace, 'get', 'secret', 'argocd-secret', '--ignore-not-found', '-o', 'name').strip():
        apply(kubectl, [password_secret(namespace, runtime.values['ARGOCD_ADMIN_PASSWORD'])])
    runtime.exec('kube', 'sh', '-ec', 'for i in $(seq 1 90); do '
                 'if test -s /auth/controller/token && test -s /auth/server/token; then exit 0; fi; sleep 1; done; exit 1')
