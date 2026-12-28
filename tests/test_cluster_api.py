"""Server-side validation in a disposable Podman K3s API with no worker or published port."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from deploy import argo, memory
from deploy.bootstrap import wait
from deploy.k8s.cluster import Cluster
from deploy.k8s.render import Render, private
from deploy.local import engine_env


@unittest.skipUnless(os.environ.get('FACTORY_TEST_API') == '1', 'requires the Factory kube image')
class ClusterAdmission(unittest.TestCase):
    def test_disposable_api(self):
        engine, env = engine_env()
        name = 'factory-api-test-' + secrets.token_hex(6)
        subprocess.run([engine, 'run', '-d', '--rm', '--name', name, '--memory=1024m', '--env', 'GOMAXPROCS=2',
                        '--cap-drop=ALL', '--cap-add=CHOWN', '--security-opt=no-new-privileges',
                        'localhost/omega-factory-kube:local'], env=env, check=True)
        self.addCleanup(subprocess.run, [engine, 'stop', '--time', '15', name], env=env, check=True)
        render = Render(registry='registry.example.org/test', tag='r1')
        cluster = Cluster('disposable', render)
        cluster.command = [engine, 'exec', '-i', name, 'kubectl']
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, env, clear=True):
            cluster.env_file = Path(directory) / 'kubernetes.env'
            wait('disposable Kubernetes API', lambda: cluster.kubectl('get', '--raw=/readyz'), timeout=150)
            self.assertFalse(cluster.check_ownership())
            with self.assertRaises(ValueError):
                cluster.ensure_crds(False)
            cluster.ensure_crds(True)
            cluster.ensure_crds(False)
            argo.apply(cluster.kubectl, render.namespaces())
            self.assertTrue(cluster.check_ownership())
            argo.apply(cluster.kubectl, render.infrastructure())
            cluster.credentials(create=True)
            self.assertTrue(cluster.env_file.is_file())
            self.assertEqual(cluster.env_file.stat().st_mode & 0o777, 0o600)
            values = cluster.values.copy()
            cluster.credentials()
            self.assertTrue(cluster.values == values)
            docs = render.secrets(values) + [
                private('agent-client', render.namespace, {'AGENT_DATABASE_URI': memory.database_uri(values)}),
                argo.password_secret(render.cd, values['ARGOCD_ADMIN_PASSWORD']),
            ]
            argo.apply(cluster.kubectl, docs)
            manifests = render.manifests()
            for doc in manifests:
                if doc['kind'] in ('Deployment', 'Job'):
                    with self.subTest(name=doc['metadata']['name']):
                        cluster.kubectl('apply', '--server-side', '--dry-run=server', '--validate=strict',
                                        '--field-manager=omega-factory', '-f', '-', data=json.dumps(doc))
            repo = cluster.gitlab_origin + '/root/factory-demo.git'
            argo.apply(cluster.kubectl, argo.application(render.cd, render.demo, repo, values['GITLAB_ARGO_TOKEN']))
            actor = f'system:serviceaccount:{render.cd}:argocd-application-controller'
            for namespace, verb, kind, permitted in [
                (render.demo, 'create', 'configmaps', True), (render.demo, 'create', 'deployments', False),
                ('default', 'create', 'configmaps', False), (render.namespace, 'get', 'secrets', False),
            ]:
                result = subprocess.run([*cluster.command, 'auth', 'can-i', verb, kind, '-n', namespace, '--as', actor],
                                        capture_output=True, text=True, timeout=60)
                self.assertEqual(result.stdout.strip(), 'yes' if permitted else 'no')
