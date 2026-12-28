"""External certificates belong to the edge and internal origins stay private."""
import unittest

from deploy.config import DEFAULTS, browser_env


class TLS(unittest.TestCase):
    def test_external_origins_use_https_and_keep_private_http(self):
        values = dict(DEFAULTS, PUBLIC_SCHEME='https', PUBLIC_HOST='factory.example.test',
                      PUBLIC_ALIASES='git.example.test', BIND_HOST='127.0.0.1')
        env = browser_env(values)
        for name in ('PLANE', 'MLFLOW'):
            port = values[name + '_PORT']
            self.assertEqual(set(env['FACTORY_' + name + '_ORIGINS'].split(',')), {
                f'https://factory.example.test:{port}', f'https://git.example.test:{port}',
                f'http://127.0.0.1:{port}', f'http://localhost:{port}',
            })

    def test_reject_ambiguous_or_unprotected_tls_configuration(self):
        for scheme, bind in [('https', '0.0.0.0'), ('http://bad', '127.0.0.1')]:
            with self.subTest(scheme=scheme, bind=bind), self.assertRaises(ValueError):
                browser_env(dict(DEFAULTS, PUBLIC_SCHEME=scheme, BIND_HOST=bind))
