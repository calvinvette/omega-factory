"""Boundary tests independent of a running Keycloak or a privileged controller."""
import json
import unittest
from unittest.mock import patch

from deploy.identity.evidence import Evidence, selected_secrets
from deploy.identity.security import AccessError, actor, authorize

ISSUER = 'https://test.example.org:8443/realms/omega'
SUB = 'dc4743ee-5968-4ce1-bb3d-c26b064dd916'
SHA = 'a' * 40


def claims(*roles):
    return {'active': True, 'iss': ISSUER, 'sub': SUB, 'exp': 150, 'azp': 'omega-factory-ui',
            'aud': 'omega-factory', 'typ': 'Bearer', 'email_verified': True,
            'preferred_username': 'someone', 'realm_access': {'roles': list(roles)}}


class Access(unittest.TestCase):
    def test_identity_network_is_scoped_to_its_project(self):
        from deploy.identity.manage import identity_network
        self.assertEqual(identity_network({}), 'omega-identity_apps')
        for project in ('omega-identity', 'omega-identity-production'):
            connection = {'identityProject': project, 'origin': 'https://factory.example.test'}
            self.assertEqual(identity_network(connection), project + '_apps')
            self.assertEqual(connection, {'origin': 'https://factory.example.test'})
        with self.assertRaises(ValueError):
            identity_network({'identityProject': 'unrelated'})

    def test_active_factory_token_with_verified_email_and_uuid_only(self):
        valid = claims('factory-operator')
        self.assertEqual(actor(valid, ISSUER, 140)['subject'], SUB)
        for key, wrong in [('active', False), ('active', 1), ('exp', 140), ('sub', 'someone'),
                           ('iss', ISSUER + '/'), ('azp', 'omega-hostui'), ('aud', 'omega-stack'),
                           ('aud', ['omega-factory', 'omega-stack']), ('typ', 'ID'), ('typ', 'Refresh'),
                           ('email_verified', False), ('realm_access', {'roles': 'factory-operator'})]:
            with self.subTest(key=key), self.assertRaises(AccessError) as caught:
                actor(dict(valid, **{key: wrong}), ISSUER, 140)
            self.assertEqual(caught.exception.status, 401)

    def test_server_permissions(self):
        for roles, allowed in [(('stack-operator',), set()), ((), set()),
                               (('factory-viewer',), {'read'}), (('factory-operator',), {'read', 'verify'})]:
            principal = actor(claims(*roles), ISSUER, 140)
            for action in ('read', 'verify', 'deploy', 'unknown'):
                if action in allowed:
                    authorize(principal, action)
                else:
                    with self.assertRaises(AccessError) as caught:
                        authorize(principal, action)
                    self.assertEqual(caught.exception.status, 403)

    def test_no_administrator_or_publication_credentials_in_service(self):
        from deploy.config import DEFAULTS
        keys = set(selected_secrets(DEFAULTS))
        self.assertEqual(keys, {'GITLAB_READ_TOKEN', 'GITLAB_WEBHOOK_TOKEN', 'JENKINS_READER_PASSWORD',
                                'NEXUS_READER_PASSWORD', 'PLANE_READER_TOKEN'})

    @patch('deploy.identity.evidence.call')
    def test_build_only_uses_current_main_no_release(self, call):
        service = Evidence({'GITLAB_WEBHOOK_TOKEN': 'hook'})
        with patch.object(service, 'head', return_value=SHA):
            with self.assertRaises(AccessError):
                service.verify('b' * 40)
            call.assert_not_called()
            call.return_value = json.dumps({'jobs': {'factory-verify': {'triggered': True}}}).encode()
            service.verify(SHA)
            self.assertEqual(call.call_count, 1)
            self.assertEqual(call.call_args.args[0], 'http://jenkins:8080/generic-webhook-trigger/invoke')
            self.assertEqual(call.call_args.kwargs['data']['ref'], 'refs/heads/main')
            self.assertEqual(call.call_args.kwargs['data']['after'], SHA)
            with self.assertRaises(AccessError) as caught:
                service.verify(SHA)
            self.assertEqual(caught.exception.status, 429)

    @patch('deploy.identity.evidence.call', side_effect=OSError('sensitive upstream message'))
    def test_failed_dependency_cannot_leak_credentials_or_claim_verification(self, _call):
        from deploy.config import DEFAULTS
        result = Evidence(selected_secrets(DEFAULTS)).snapshot()
        self.assertEqual(len(result['checks']), 6)
        self.assertFalse(any(c['ok'] for c in result['checks']))
        self.assertNotIn('sensitive', json.dumps(result))
        self.assertNotIn('GENERATE', json.dumps(result))
