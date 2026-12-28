import os
import secrets
import subprocess
import time
import unittest
from unittest.mock import Mock, patch

import yaml

from deploy.config import ROOT
from deploy import memory


class AgentMemory(unittest.TestCase):
    def test_independent_of_mlflow_and_plane_databases(self):
        services = yaml.safe_load((ROOT / 'compose.yml').read_text())['services']
        db = services['agent-db']
        self.assertNotIn('profiles', db)
        self.assertNotIn('ports', db)
        self.assertEqual(db['environment']['POSTGRES_DB'], 'omega_agent')
        self.assertIn('AGENT_PG_ADMIN_PASSWORD', db['environment']['POSTGRES_PASSWORD'])
        self.assertNotIn('AGENT_DB_PASSWORD', str(services))
        self.assertNotIn('AGENT_PG_ADMIN_PASSWORD', str({k: v for k, v in services.items() if k != 'agent-db'}))

    @unittest.skipUnless(os.getenv('FACTORY_TEST_NATIVE') == '1', 'needs native Podman')
    def test_restore_requires_the_limited_role_and_correct_password(self):
        image = yaml.safe_load((ROOT / 'compose.yml').read_text())['services']['agent-db']['image']
        env = dict(os.environ, CONTAINERS_CONF_OVERRIDE=str(ROOT / 'deploy' / 'native.conf'),
                   POSTGRES_PASSWORD=secrets.token_hex(24))
        for key in ('CONTAINER_HOST', 'CONTAINER_CONNECTION', 'DOCKER_HOST'):
            env.pop(key, None)

        def podman(*args, data=None):
            return subprocess.run(['podman', '--remote=false', *args], env=env, input=data,
                                  text=True, capture_output=True, check=True, timeout=120).stdout.strip()

        network = 'factory-agent-test-' + secrets.token_hex(6)
        podman('network', 'create', network)
        self.addCleanup(podman, 'network', 'rm', network)
        cid = podman('run', '--rm', '-d', '--image-volume=tmpfs',
                     '--network', network, '--network-alias', 'agent-db',
                     '--env', 'POSTGRES_PASSWORD', '--env', 'POSTGRES_DB=omega_agent', image)
        self.addCleanup(podman, 'rm', '-f', '--volumes', cid)
        mounts = podman('inspect', '--format', '{{range .Mounts}}{{.Type}} {{end}}', cid)
        self.assertNotIn('volume', mounts.split(), 'Use ephemeral storage for the test database')
        for attempt in range(60):
            try:
                podman('exec', cid, 'pg_isready', '-h', '127.0.0.1', '-U', 'postgres')
                break
            except subprocess.CalledProcessError:
                if attempt == 59:
                    raise
                time.sleep(0.5)

        password = secrets.token_hex(24)
        runtime = Mock(values={'AGENT_DB_PASSWORD': password})
        runtime.exec.side_effect = lambda service, *args, data: podman('exec', '-i', cid, *args, data=data)
        memory.provision(runtime)
        memory.provision(runtime)
        runtime.values['AGENT_DB_PASSWORD'] = secrets.token_hex(24)
        with self.assertRaises(subprocess.CalledProcessError):
            memory.provision(runtime)
        runtime.values['AGENT_DB_PASSWORD'] = password
        for statement in ('GRANT pg_read_all_data TO omega_agent',
                          'REVOKE pg_read_all_data FROM omega_agent; ALTER ROLE omega_agent SUPERUSER'):
            podman('exec', cid, 'psql', '-U', 'postgres', '-c', statement)
            with self.assertRaises(subprocess.CalledProcessError) as rejected:
                memory.provision(runtime)
            self.assertNotIn(password, rejected.exception.stderr)

    def test_no_password_in_arguments_or_administrator_access_in_client(self):
        runtime = Mock(engine='podman', env={}, uri='http://factory-mlflow:5000',
                       values={'AGENT_DB_PASSWORD': 'a' * 48, 'AGENT_PG_ADMIN_PASSWORD': 'b' * 48})
        memory.provision(runtime)
        self.assertNotIn('a' * 48, str(runtime.exec.call_args.args))
        self.assertIn('NOSUPERUSER', runtime.exec.call_args.kwargs['data'])
        with patch('deploy.memory.subprocess.run') as run:
            memory.verify_agents(runtime)
        self.assertNotIn('a' * 48, str(run.call_args.args))
        env = run.call_args.kwargs['env']
        self.assertIn('omega_agent:' + 'a' * 48 + '@agent-db:', env['AGENT_DATABASE_URI'])
        self.assertNotIn('b' * 48, str(env))
        self.assertEqual(env['MLFLOW_TRACKING_URI'], runtime.uri)
