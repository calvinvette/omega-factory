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
    # Keep the password out of argv and out of any failing privilege check's SQL text.
    runtime.exec('agent-db', 'psql', '-Xqw', '-v', 'ON_ERROR_STOP=1', '-U', 'postgres', '-d', 'omega_agent',
                 data=rf"""BEGIN;
SELECT pg_advisory_xact_lock(hashtext('omega_agent_provision'));
SELECT NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'omega_agent') AS missing \gset
\if :missing
CREATE ROLE omega_agent LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION
    PASSWORD '{password}';
\endif
DO $$ BEGIN
    IF EXISTS (SELECT FROM pg_roles AS r WHERE r.rolname = 'omega_agent' AND (
        NOT r.rolcanlogin OR r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolinherit OR
        r.rolreplication OR r.rolbypassrls OR EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid)
        OR EXISTS (SELECT FROM pg_database WHERE datdba = r.oid))) THEN
        RAISE EXCEPTION 'Unsafe omega_agent role. Restore the limited login before continuing.';
    END IF;
END $$;
REVOKE ALL ON DATABASE omega_agent FROM PUBLIC;
REVOKE CONNECT ON DATABASE postgres, template1 FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE omega_agent TO omega_agent;
GRANT CREATE, USAGE ON SCHEMA public TO omega_agent;
COMMIT;
-- Test the same password and TCP endpoint as clients. Local socket trust can mask drift.
\setenv PGCONNECT_TIMEOUT 10
\setenv PGPASSWORD {password}
\connect -reuse-previous=off omega_agent omega_agent agent-db 5432
SELECT 1;
""")


def verify_agents(runtime):
    env = dict(runtime.env, AGENT_DATABASE_URI=database_uri(runtime.values), MLFLOW_TRACKING_URI=runtime.uri)
    subprocess.run([runtime.engine, 'run', '--rm', '-i', '--network', NETWORK, '--entrypoint', 'python',
                    '--env', 'AGENT_DATABASE_URI', '--env', 'MLFLOW_TRACKING_URI',
                    '--env', 'MLFLOW_DISABLE_TELEMETRY=true', MLFLOW_IMAGE, '-u', '-', 'verify'],
                   input=ADAPTER.read_text(), text=True, check=True, env=env, timeout=240)
