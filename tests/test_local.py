"""Factory setup, endpoint selection and service boundaries."""
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]


class Configuration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'factory.env'

    def invoke(self, *args, ok=True):
        result = subprocess.run([sys.executable, '-B', 'scripts/config-manager', *args],
                                env=dict(os.environ, FACTORY_ENV_FILE=str(self.path)), cwd=ROOT,
                                text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return result.stdout + result.stderr

    def test_setup_keeps_distinct_private_values_and_hides_them_from_status(self):
        output = self.invoke('setup')
        original = self.path.read_text()
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        output += self.invoke('setup') + self.invoke('status')
        self.assertEqual(self.path.read_text(), original)
        env = dict(line.split('=', 1) for line in original.splitlines() if line and not line.startswith('#'))
        values = [env[key] for key in ('GITLAB_ROOT_PASSWORD', 'JENKINS_ADMIN_PASSWORD',
                  'NEXUS_ADMIN_PASSWORD', 'ARGOCD_ADMIN_PASSWORD', 'PLANE_ADMIN_PASSWORD',
                  'MLFLOW_DB_PASSWORD', 'MLFLOW_UI_PASSWORD', 'PLANE_DB_PASSWORD', 'GITLAB_WEBHOOK_TOKEN')]
        self.assertEqual(len(set(values)), len(values))
        output += self.invoke('status')
        for value in values:
            self.assertGreaterEqual(len(value), 32)
            self.assertNotIn(value, output)

    def test_bind_address_is_distinct_from_browser_hosts(self):
        self.invoke('setup')
        self.invoke('update', '-k', 'PUBLIC_HOST', '-v', 'factory.example.test')
        self.invoke('update', '-k', 'PUBLIC_ALIASES', '-v', '192.168.1.55,100.65.43.21,factory.local')
        self.invoke('update', '-k', 'BIND_HOST', '-v', '0.0.0.0')
        original = self.path.read_bytes()
        for value in ('0.0.0.0', '*', 'name:1234', '.invalid', 'bad..host', 'foo,', 'x y', 'x/{env.SECRET}'):
            self.invoke('update', '-k', 'PUBLIC_ALIASES', '-v', value, ok=False)
        self.invoke('update', '-k', 'PUBLIC_HOST', '-v', '0.0.0.0', ok=False)
        self.assertEqual(self.path.read_bytes(), original)

    def test_invalid_update_is_atomic_and_duplicates_are_refused(self):
        self.invoke('setup')
        self.invoke('update', '-k', 'MLFLOW_PORT', '-v', '15100')
        original = self.path.read_bytes()
        self.assertIn(b'MLFLOW_PORT=15100', original)
        self.invoke('update', '-k', 'MLFLOW_MODE', '-v', 'stack', ok=False)
        self.invoke('update', '-k', 'GITLAB_PORT', '-v', '0', ok=False)
        self.assertEqual(self.path.read_bytes(), original)
        self.path.write_bytes(original + b'\nMLFLOW_PORT=15000\n')
        self.invoke('setup', ok=False)

    def test_setup_refuses_symlink(self):
        innocent = self.path.with_name('other')
        innocent.write_text('do not overwrite')
        self.path.symlink_to(innocent)
        self.invoke('setup', ok=False)
        self.assertEqual(innocent.read_text(), 'do not overwrite')


class Deployment(unittest.TestCase):
    def test_factory_ignores_external_tracking_configuration(self):
        from unittest.mock import patch
        from deploy.local import Local
        from deploy.config import DEFAULTS
        with patch.dict(os.environ, MLFLOW_TRACKING_URI='http://production:5000', MLFLOW_TRACKING_TOKEN='secret'):
            runtime = Local(DEFAULTS)
            self.assertEqual(runtime.uri, 'http://factory-mlflow:5000')
            self.assertNotIn('MLFLOW_TRACKING_URI', runtime.env)
            self.assertNotIn('MLFLOW_TRACKING_TOKEN', runtime.env)
        self.assertFalse(any(k in DEFAULTS for k in ('MLFLOW_MODE', 'STACK_MLFLOW_URI', 'KUBE_MLFLOW_URI')))

    @unittest.skipUnless(os.environ.get('FACTORY_TEST_NATIVE') == '1', 'requires Linux user systemd and Podman')
    def test_native_systemd_probe_uses_the_same_storage_as_compose(self):
        from deploy.local import engine_env, provider
        engine, env = engine_env()
        with provider(engine, env) as (_, api_env):
            info = ['podman', 'info', '--format', '{{.Store.GraphRoot}}']
            native = subprocess.check_output(info, env=env)
            checked = subprocess.check_output(['systemd-run', '--user', '--pipe', '--wait', '--quiet', *info], env=api_env)
            self.assertEqual(checked, native)

    @unittest.skipUnless(os.environ.get('FACTORY_TEST_NATIVE') == '1', 'requires native Podman')
    def test_gateway_keeps_plane_login_on_alias_and_protects_mlflow(self):
        from deploy.config import DEFAULTS, browser_env
        from deploy.local import engine_env
        _, env = engine_env()
        settings = browser_env(dict(DEFAULTS, PUBLIC_HOST='vpn.example.test', PUBLIC_ALIASES='192.0.2.25'))
        cmd = ['podman', '--remote=false']
        # A private checkout may have been unpacked with umask 077.
        with tempfile.TemporaryDirectory() as context:
            for name in ('Containerfile', 'Caddyfile'):
                target = Path(context, name)
                target.write_bytes((ROOT / 'deploy/gateway' / name).read_bytes())
                target.chmod(0o600)
            image = subprocess.check_output([*cmd, 'build', '-q', context],
                                            text=True, env=env, timeout=180).strip()
        # Simulate Plane's bare-authority login redirect. No published ports, site credentials or external network.
        script = '''
            export MLFLOW_PASSWORD_HASH="$(printf %s disposable | caddy hash-password)"
            caddy respond --listen :80 --status 302 --header 'Location: http://vpn.example.test:8183' >/dev/null 2>&1 &
            caddy run --config /etc/caddy/Caddyfile >/dev/null 2>&1 &
            for retry in $(seq 1 100); do
                if wget -q -O /dev/null http://127.0.0.1:2019/health 2>/dev/null; then break; fi
                sleep 0.1
            done
            probe() {
                wget -S -T 2 -O /dev/null --header "Host: $2" http://127.0.0.1:$1/ 2>&1 || true
            }
            probe 8183 192.0.2.25:8183
            probe 8183 unknown.invalid:8183
            probe 15000 192.0.2.25:15000
        '''
        output = subprocess.check_output([
            *cmd, 'run', '--rm', '--network', 'none', '--add-host', 'plane:127.0.0.1', '--entrypoint', 'sh',
            '--env', 'FACTORY_GATEWAY_HOSTS=' + settings['FACTORY_GATEWAY_HOSTS'],
            '--env', 'PLANE_AUTHORITY_RE=' + settings['FACTORY_PLANE_AUTHORITY_RE'], image, '-ec', script,
        ], text=True, env=env, timeout=35)
        self.assertIn('Location: http://192.0.2.25:8183', output)
        self.assertIn('HTTP/1.1 421', output)
        self.assertIn('HTTP/1.1 401', output)

    def test_version_is_compared_numerically_and_preview_servers_are_excluded(self):
        from deploy.local import compatible
        for version in ('3.18.0', '3.19.0', '3.100.1', '4.0.0'):
            self.assertTrue(compatible(version), version)
        for version in ('3.10.0', '3.9.2', '3.17.9', '3.18.0rc0', 'OK', '3.19'):
            self.assertFalse(compatible(version), version)

    def test_private_ports_persistent_state_and_dedicated_tracking_tier(self):
        data = yaml.safe_load((ROOT / 'compose.yml').read_text())
        services = data['services']
        published = {name for name, spec in services.items() if spec.get('ports')}
        self.assertEqual(published, {'gateway'})
        gateway = services['gateway']
        ports = gateway['ports']
        self.assertEqual(len(ports), 6)
        self.assertEqual({p.split('}:')[1] for p in ports}, {
            '${GITLAB_PORT', '${JENKINS_PORT', '${ARGOCD_PORT', '${PLANE_PORT', '${MLFLOW_PORT', '${NEXUS_PORT',
        })
        self.assertTrue(gateway['read_only'])
        self.assertEqual(gateway['cap_drop'], ['ALL'])
        self.assertEqual({k for k in gateway['environment'] if 'PASSWORD' in k}, {'MLFLOW_UI_PASSWORD'})
        self.assertFalse(any('MLFLOW_UI_PASSWORD' in str(spec) for name, spec in services.items() if name != 'gateway'))
        for name, spec in services.items():
            self.assertFalse(spec.get('privileged'), name)
            self.assertNotIn(':latest', spec['image'])
            self.assertNotIn('sock', str(spec.get('volumes', [])))
            for port in spec.get('ports', []):
                self.assertTrue(str(port).startswith('${BIND_HOST:-127.0.0.1}:'), name)
        for name in ['gitlab', 'jenkins', 'nexus', 'plane-db', 'plane-minio', 'factory-mlflow', 'mlflow-db', 'kube']:
            self.assertTrue(services[name]['volumes'], name)
        self.assertFalse(any('profiles' in spec for spec in services.values()))
        self.assertEqual(services['jenkins']['environment']['MLFLOW_TRACKING_URI'], 'http://factory-mlflow:5000')
        self.assertIn('@mlflow-db:5432/', services['factory-mlflow']['environment']['MLFLOW_BACKEND_STORE_URI'])
        self.assertFalse(any(k.endswith('ADMIN_PASSWORD') or k == 'GITLAB_ROOT_PASSWORD'
                             for k in services['jenkins']['environment'] if k != 'JENKINS_ADMIN_PASSWORD'))
        self.assertNotIn('MLFLOW_DB_PASSWORD', str(services['jenkins']))
