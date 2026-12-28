import json
import threading
import unittest
from http.client import HTTPConnection
from unittest.mock import Mock, patch

from deploy.identity.server import Server

ORIGIN = 'https://dev.example.test:8445'
CONFIG = {'issuer': 'https://dev.example.test:8443/realms/omega', 'hostui': 'https://dev.example.test:3000',
          'origin': ORIGIN, 'tools': [], 'secret': 'private-test'}


class Interface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Server(('127.0.0.1', 0), {'identity': CONFIG, 'services': {}})
        cls.server.evidence = Mock()
        cls.worker = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.worker.join(2)

    def call(self, method, path, body=None, **headers):
        client = HTTPConnection(*self.server.server_address, timeout=3)
        try:
            client.request(method, path, json.dumps(body) if body else None, {'Content-Type': 'application/json', **headers})
            response = client.getresponse()
            self.assertEqual(response.getheader('Cache-Control'), 'private, no-store')
            return response.status, response.read()
        finally:
            client.close()

    def test_browser_entry_and_no_secret_in_discovery(self):
        status, data = self.call('GET', '/api/config')
        self.assertEqual(status, 200)
        self.assertNotIn(b'private-test', data)
        self.assertEqual(json.loads(data)['clientId'], 'omega-factory-ui')
        for path in ('/', '/app.css', '/app.js'):
            self.assertEqual(self.call('GET', path)[0], 200)
        self.assertEqual(self.call('GET', '/../security.py')[0], 404)
        self.assertEqual(self.call('GET', '/api/evidence', **{'X-Forwarded-User': 'admin'})[0], 401)

    @patch('deploy.identity.server.authenticate')
    def test_action_rechecks_role_and_origin(self, login):
        def verify(data, origin=ORIGIN):
            return self.call('POST', '/api/verify', data, Origin=origin, Authorization='Bearer a.b.c')[0]

        body = {'revision': 'a' * 40}
        login.return_value = {'role': 'factory-viewer'}
        self.assertEqual(verify(body), 403)
        login.return_value = {'role': 'factory-operator', 'subject': 'test'}
        self.assertEqual(verify(body, 'https://other.test'), 403)
        self.assertEqual(verify(dict(body, job='release')), 400)
        self.server.evidence.verify.assert_not_called()
        self.server.evidence.verify.return_value = {'queued': body['revision']}
        self.assertEqual(verify(body), 202)
        self.server.evidence.verify.assert_called_once_with(body['revision'])
