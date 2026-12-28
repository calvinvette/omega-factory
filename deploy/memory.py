"""Factory uses a dedicated agent store and its own MLflow tracking endpoint."""
import re
import subprocess

from .config import ROOT
from .local import MLFLOW_IMAGE, NETWORK

ADAPTER = ROOT / 'deploy' / 'agents' / 'omega_agent.py'


def database_uri(values):
    return f"postgresql://omega_agent:{values['AGENT_DB_PASSWORD']}@agent-db:5432/omega_agent"


def provision(runtime):
    password = runtime.values['AGENT_DB_PASSWORD']
    if not re.fullmatch('[A-Za-z0-9_-]{32,96}', password):
        raise ValueError('invalid agent password')
    runtime.exec('agent-db', 'psql', '-Xq', '-v', 'ON_ERROR_STOP=1', '-U', 'postgres', '-d', 'omega_agent',
                 data=f"""BEGIN;
SELECT pg_advisory_xact_lock(hashtext('omega_agent_provision'));
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'omega_agent') THEN
        CREATE ROLE omega_agent LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION
            PASSWORD '{password}';
    END IF;
END $$;
REVOKE ALL ON DATABASE omega_agent FROM PUBLIC;
REVOKE CONNECT ON DATABASE postgres, template1 FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE omega_agent TO omega_agent;
GRANT CREATE, USAGE ON SCHEMA public TO omega_agent;
COMMIT;
""")


def verify_agents(runtime):
    env = dict(runtime.env, AGENT_DATABASE_URI=database_uri(runtime.values), MLFLOW_TRACKING_URI=runtime.uri)
    subprocess.run([runtime.engine, 'run', '--rm', '-i', '--network', NETWORK, '--entrypoint', 'python',
                    '--env', 'AGENT_DATABASE_URI', '--env', 'MLFLOW_TRACKING_URI',
                    '--env', 'MLFLOW_DISABLE_TELEMETRY=true', MLFLOW_IMAGE, '-u', '-', 'verify'],
                   input=ADAPTER.read_text(), text=True, check=True, env=env, timeout=240)
