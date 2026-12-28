import json
import unittest
from unittest.mock import patch

from deploy import argo
from deploy.config import PRIVATE
from deploy.k8s.render import Render


class Kubernetes(unittest.TestCase):
    def setUp(self):
        docs = [argo.resource('ConfigMap', 'argocd-cm')]
        with patch.object(argo, 'upstream', return_value=docs):
            self.render = Render(namespace='sample', registry='registry.example.org/omega', tag='r1')
            self.docs = self.render.manifests()
        self.deployments = {doc['metadata']['name']: doc['spec']['template']['spec'] for doc in self.docs
                            if doc['kind'] == 'Deployment'}

    def test_namespace_ingress_does_not_bypass_the_optional_tls_policy(self):
        app = {'app.kubernetes.io/part-of': 'omega-factory'}
        for doc in self.docs:
            if doc['kind'] in ('Deployment', 'Job'):
                self.assertLessEqual(app.items(), doc['spec']['template']['metadata']['labels'].items())
        for ns in ('sample', 'sample-argocd'):
            policies = [p['spec'] for p in self.docs if p['kind'] == 'NetworkPolicy'
                        and p['metadata']['namespace'] == ns and 'Ingress' in p['spec']['policyTypes']]
            self.assertTrue(any(p['podSelector'] == {} and not p.get('ingress') for p in policies))
            grants = [p['podSelector'].get('matchLabels', {}) for p in policies if p.get('ingress')]
            self.assertIn(app, grants)
            for selector in grants:
                self.assertLessEqual(app.items(), selector.items())

    def test_secret_values_and_uris_are_only_in_the_private_objects(self):
        values = {key: f'sentinel-{key}-abc' for key in PRIVATE}
        public = json.dumps(self.docs)
        self.assertNotIn('sentinel-', public)
        self.assertNotIn('postgresql://', public)
        self.assertNotIn('amqp://', public)
        self.assertFalse(any(doc['kind'] == 'Secret' for doc in self.docs))
        secrets = {(s['metadata']['namespace'], s['metadata']['name']): s['data']
                   for s in self.render.secrets(values)}
        for doc in self.docs:
            if doc['kind'] not in ('Deployment', 'Job'):
                continue
            namespace = doc['metadata']['namespace']
            for env in doc['spec']['template']['spec']['containers'][0]['env']:
                if 'valueFrom' in env:
                    ref = env['valueFrom']['secretKeyRef']
                    self.assertIn(ref['key'], secrets[namespace, ref['name']])
        self.assertNotIn('GITLAB_ROOT_PASSWORD', secrets['sample', 'jenkins-env'])
        self.assertNotIn('AGENT_DATABASE_URI', secrets['sample', 'jenkins-env'])

    def test_cluster_control_plane_uses_projected_service_accounts(self):
        self.assertNotIn('kube', self.deployments)
        self.assertEqual({name for name, spec in self.deployments.items() if spec['automountServiceAccountToken']},
                         set(argo.ACCOUNTS))
        for name in argo.ACCOUNTS:
            spec = self.deployments[name]
            self.assertEqual(spec['serviceAccountName'], name)
            self.assertIn('sample-argocd', spec['containers'][0]['args'])
            self.assertNotIn('KUBERNETES_SERVICE_HOST', json.dumps(spec))
        for doc in self.docs:
            if doc['kind'] == 'Service':
                self.assertEqual(doc['spec']['type'], 'ClusterIP')
        self.assertNotIn('cluster-admin', json.dumps(self.docs))
        self.assertNotIn('hostPath', json.dumps(self.docs))
        self.assertNotIn('host.containers.internal', json.dumps(self.docs))
        self.assertNotIn('omega-stack', json.dumps(self.docs))

    def test_every_service_and_persistent_store_has_a_native_resource(self):
        self.assertEqual(set(self.render.services) - {'kube', 'migrator'}, set(self.deployments))
        self.assertEqual(len([d for d in self.docs if d['kind'] == 'Job']), 1)
        self.assertEqual(len([d for d in self.docs if d['kind'] == 'Namespace']), 3)
        claims = {d['metadata']['name'] for d in self.docs if d['kind'] == 'PersistentVolumeClaim'}
        self.assertTrue({'agent-db', 'mlflow-db', 'mlflow-artifacts', 'plane-db', 'plane-uploads'} <= claims)
        mounted = {v['persistentVolumeClaim']['claimName'] for pod in self.deployments.values()
                   for v in pod.get('volumes', []) if 'persistentVolumeClaim' in v}
        self.assertEqual(claims, mounted)
        jenkins = self.deployments['jenkins']['containers'][0]
        self.assertEqual(jenkins['image'], 'registry.example.org/omega/omega-factory-jenkins:r1')
        self.assertIn({'name': 'MLFLOW_TRACKING_URI', 'value': 'http://factory-mlflow:5000'}, jenkins['env'])
        self.assertIn('http://127.0.0.1:18180/', json.dumps(jenkins))
        self.assertEqual(self.deployments['nexus']['securityContext']['fsGroup'], 200)
        self.assertNotIn('$$', json.dumps(self.docs))
        for pod in self.deployments.values():
            self.assertNotIn('${', json.dumps(pod['containers'][0]['env']))
        probe = self.deployments['mlflow-db']['containers'][0]['readinessProbe']
        self.assertEqual(probe['exec']['command'], ['sh', '-ec', 'pg_isready -U "${POSTGRES_USER}" -d "${POSTGRES_DB}"'])

    def test_installer_requires_a_context_and_excludes_foreign_namespaces(self):
        from deploy.k8s.cluster import Cluster
        with self.assertRaises(ValueError):
            Cluster('', self.render)
        cluster = Cluster('test-cluster', self.render)
        with patch.object(cluster, 'kubectl', return_value='{"metadata":{"name":"sample"}}'):
            with self.assertRaisesRegex(ValueError, 'unmanaged'):
                cluster.check_ownership()
        with patch.object(cluster, 'kubectl', return_value='') as call:
            cluster.exec('gitlab', 'echo', 'test', data='private')
            self.assertNotIn('private', call.call_args.args)
            self.assertIn('deployment/gitlab', call.call_args.args)
            cluster.exec('kube', 'kubectl', 'get', 'namespaces')
            self.assertEqual(call.call_args.args, ('get', 'namespaces'))

    def test_reject_unsafe_target_names_and_ambiguous_tags(self):
        for options in ({'namespace': 'default'}, {'namespace': 'omega-stack'}, {'namespace': 'kube-system'},
                        {'namespace': 'bad name'}, {'tag': 'latest'}, {'registry': 'https://registry'},
                        {'offset': 65000}):
            with self.assertRaises(ValueError):
                Render(**options)
