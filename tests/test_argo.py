import base64
import hashlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch
from urllib.error import HTTPError

from deploy import argo


class ManifestDownload(unittest.TestCase):
    def setUp(self):
        cache = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, XDG_CACHE_HOME=cache))
        self.path = Path(cache) / 'omega-factory' / f'argo-{argo.RELEASE}.yaml'
        self.fetch = self.enterContext(patch.object(argo, 'urlopen'))
        self.sleep = self.enterContext(patch.object(argo.time, 'sleep'))

    def test_transient_error_then_verified_cache_hit(self):
        content = b'kind: Service\n'
        self.fetch.side_effect = [HTTPError(argo.URL, 503, 'busy', {}, None), io.BytesIO(content)]
        with patch.object(argo, 'SHA', hashlib.sha256(content).hexdigest()):
            self.assertEqual(argo.upstream(), [{'kind': 'Service'}])
            self.assertEqual(argo.upstream(), [{'kind': 'Service'}])
        self.assertEqual(self.fetch.call_args_list, [call(argo.URL, timeout=60)] * 2)
        self.sleep.assert_called_once_with(1)
        self.assertEqual(self.path.read_bytes(), content)

    def test_retry_budget_and_permanent_error(self):
        for code, attempts in ((404, 1), (503, 4)):
            with self.subTest(code=code):
                self.fetch.reset_mock()
                self.fetch.side_effect = HTTPError(argo.URL, code, 'unavailable', {}, None)
                with self.assertRaises(HTTPError):
                    argo.upstream()
                self.assertEqual(self.fetch.call_count, attempts)
                self.assertFalse(self.path.exists())
        self.assertEqual(self.sleep.call_args_list, [call(1), call(2), call(4)])

    def test_digest_error_is_never_retried_or_cached(self):
        self.fetch.return_value = io.BytesIO(b'untrusted')
        with self.assertRaisesRegex(ValueError, 'digest'):
            argo.upstream()
        self.fetch.assert_called_once()
        self.sleep.assert_not_called()
        self.assertFalse(self.path.exists())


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
