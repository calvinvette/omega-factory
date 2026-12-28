import json
import unittest
from unittest.mock import Mock, patch

from deploy import bootstrap
from deploy.config import PRIVATE


class Bootstrap(unittest.TestCase):
    def test_plane_sees_only_its_secrets_on_stdin(self):
        runtime = Mock(values={k: k.lower() + '_private' for k in PRIVATE})
        runtime.values['PLANE_ADMIN_EMAIL'] = 'operator@factory.example.org'
        bootstrap.plane(runtime)
        self.assertEqual(runtime.exec.call_args.args[0], 'api')
        data = json.loads(runtime.exec.call_args.kwargs['data'])
        self.assertEqual(set(data), {'PLANE_ADMIN_EMAIL', 'PLANE_ADMIN_PASSWORD', 'PLANE_API_TOKEN', 'PLANE_BOT_PASSWORD'})
        self.assertFalse(any(secret in str(runtime.exec.call_args.args) for secret in runtime.values.values()))

    def test_argo_requires_exact_revision_manual_mode_and_no_errors(self):
        sha = 'c' * 40
        app = {'spec': {'project': 'factory'}, 'status': {'sync': {'status': 'OutOfSync', 'revision': sha}}}
        self.assertTrue(bootstrap.candidate(app, sha))
        self.assertFalse(bootstrap.candidate(app, 'd' * 40))
        app['status']['conditions'] = [{'type': 'ComparisonError'}]
        self.assertFalse(bootstrap.candidate(app, sha))
        del app['status']['conditions']
        app['spec']['syncPolicy'] = {'automated': {}}
        self.assertFalse(bootstrap.candidate(app, sha))

    def test_reject_existing_wrong_nexus_storage_policy(self):
        runtime = Mock(values={'NEXUS_ADMIN_PASSWORD': 'secret'})
        runtime.url.return_value = 'http://localhost'
        def reply(method, url, **kwargs):
            self.assertEqual(method, 'GET')
            if '/repositories/raw/hosted/' in url:
                return b'{"storage":{"writePolicy":"ALLOW"}}'
            return b'[]'
        with patch('deploy.bootstrap.request', side_effect=reply):
            with self.assertRaisesRegex(ValueError, 'ALLOW_ONCE'):
                bootstrap.nexus(runtime)
