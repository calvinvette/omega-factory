import base64
import unittest

from deploy import argo


class Argo(unittest.TestCase):
    def test_only_one_repo_and_one_configmap_destination_without_auto_sync(self):
        url = 'http://gitlab/root/factory-demo.git'
        resources = argo.application('cd', 'demo', url, 'test-token')
        project, repo, app = resources
        self.assertEqual(project['spec']['sourceRepos'], [url])
        self.assertEqual(project['spec']['destinations'], [{'server': argo.SERVER, 'namespace': 'demo'}])
        self.assertEqual(project['spec']['namespaceResourceWhitelist'], [{'group': '', 'kind': 'ConfigMap'}])
        self.assertEqual(base64.b64decode(repo['data']['password']), b'test-token')
        self.assertNotIn('test-token', str(resources))
        self.assertEqual(app['spec']['project'], project['metadata']['name'])
        self.assertEqual(app['spec']['source'], {'repoURL': url, 'path': 'gitops', 'targetRevision': 'main'})
        self.assertNotIn('automated', app['spec'].get('syncPolicy', {}))
        self.assertEqual({d['metadata']['namespace'] for d in resources}, {'cd'})

    def test_no_cluster_writes_or_access_to_other_namespaces_configmaps(self):
        roles = argo.access('factory-argocd', 'factory-demo')
        rules = [rule for item in roles if item['kind'] == 'ClusterRole' for rule in item['rules']]
        self.assertEqual({r for rule in rules for r in rule['resources']}, {'namespaces'})
        self.assertEqual({v for rule in rules for v in rule['verbs']}, {'get', 'list', 'watch'})
        for resource in roles:
            if resource['kind'] == 'Role':
                self.assertEqual(resource['metadata']['namespace'], 'factory-demo')
                self.assertEqual(resource['rules'][0]['resources'], ['configmaps'])
            for subject in resource.get('subjects', []):
                self.assertEqual(subject['namespace'], 'factory-argocd')

    def test_tampered_install_is_never_parsed(self):
        with self.assertRaisesRegex(ValueError, 'digest'):
            argo.templates(b'not a valid manifest')
