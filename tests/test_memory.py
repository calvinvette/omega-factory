import unittest
from unittest.mock import Mock, patch

import yaml

from deploy.config import ROOT
from deploy import memory


class AgentMemory(unittest.TestCase):
    def test_independent_of_optional_mlflow_and_plane_databases(self):
        services = yaml.safe_load((ROOT / 'compose.yml').read_text())['services']
        db = services['agent-db']
        self.assertNotIn('profiles', db)
        self.assertNotIn('ports', db)
        self.assertEqual(db['environment']['POSTGRES_DB'], 'omega_agent')
        self.assertIn('AGENT_PG_ADMIN_PASSWORD', db['environment']['POSTGRES_PASSWORD'])
        self.assertNotIn('AGENT_DB_PASSWORD', str(services))
        self.assertNotIn('AGENT_PG_ADMIN_PASSWORD', str({k: v for k, v in services.items() if k != 'agent-db'}))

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
