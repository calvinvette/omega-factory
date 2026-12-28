"""Model-independent, opt-in agent memory and metadata-only tool tracing."""

import os
import re
import sys
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import astuple, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

DAY = 86400
_SCOPE = 'project_id = %s AND user_id = %s AND agent_id = %s'
_active_agent = ContextVar('omega_agent', default=None)


def _identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', value):
        raise ValueError('expected an opaque identifier')
    return value


@dataclass(frozen=True)
class Scope:
    project: str
    user: str
    agent: str

    def __post_init__(self):
        for value in astuple(self):
            _identifier(value)


@contextmanager
def _cursor():
    import psycopg2
    from psycopg2.extras import RealDictCursor

    uri = os.environ['AGENT_DATABASE_URI']
    if not uri.startswith(('postgresql://', 'postgres://')):
        raise ValueError('expected a PostgreSQL agent database URI')
    with closing(psycopg2.connect(uri, connect_timeout=5)) as db, db, db.cursor(cursor_factory=RealDictCursor) as cursor:
        yield cursor


def initialize():
    """Call once at application startup, including on concurrent cold starts."""
    with _cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext('omega_agent_memory'))")
        cur.execute('''CREATE TABLE IF NOT EXISTS public.omega_agent_memory (
            project_id text NOT NULL, user_id text NOT NULL, agent_id text NOT NULL,
            kind text NOT NULL CHECK (kind IN ('thread', 'fact')), item_id text NOT NULL,
            summary text NOT NULL, source text NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now(), expires_at timestamptz NOT NULL,
            PRIMARY KEY (project_id, user_id, agent_id, kind, item_id))''')


class Memory:
    """Store only caller-selected, sanitized summaries. Scope comes from trusted auth."""

    def __init__(self, scope: Scope, *, long_term=False, redact=None):
        self._key = astuple(scope)
        self._enabled = long_term is True
        self._redact = redact

    def _require_consent(self):
        if not self._enabled:
            raise PermissionError('long-term memory requires explicit consent')

    def _save(self, kind, item, summary, source, ttl):
        maximum = DAY if kind == 'thread' else 90 * DAY
        if type(ttl) is not int or not 1 <= ttl <= maximum:
            raise ValueError('invalid retention period in seconds')
        if self._redact is not None:
            summary = self._redact(summary)
        if not isinstance(summary, str) or not summary.strip() or len(summary) > 4096:
            raise ValueError('expected a short redacted summary')
        with _cursor() as cur:
            cur.execute('''INSERT INTO public.omega_agent_memory
                (project_id, user_id, agent_id, kind, item_id, summary, source, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, now() + %s * interval '1 second')
                ON CONFLICT (project_id, user_id, agent_id, kind, item_id) DO UPDATE SET
                summary = excluded.summary, source = excluded.source,
                updated_at = now(), expires_at = excluded.expires_at''',
                        self._key + (kind, item, summary, source, ttl))

    def checkpoint(self, thread, summary, *, ttl=DAY):
        self._save('thread', _identifier(thread), summary, 'agent', ttl)

    def resume(self, thread):
        key = self._key + (_identifier(thread),)
        with _cursor() as cur:
            cur.execute(f'''SELECT summary FROM public.omega_agent_memory WHERE {_SCOPE}
                AND kind = 'thread' AND item_id = %s AND expires_at > now()''', key)
            row = cur.fetchone()
            return row['summary'] if row else None

    def remember(self, summary, *, source, ttl=30 * DAY):
        self._require_consent()
        if source not in ('user', 'operator', 'tool'):
            raise ValueError('invalid memory provenance')
        item = uuid4().hex
        self._save('fact', item, summary, source, ttl)
        return item

    def recall(self, query='', *, limit=5):
        self._require_consent()
        if type(limit) is not int or not 1 <= limit <= 50 or not isinstance(query, str) or len(query) > 256:
            raise ValueError('invalid query or result limit')
        with _cursor() as cur:
            cur.execute(f'''SELECT item_id, summary, source, updated_at, expires_at
                FROM public.omega_agent_memory WHERE {_SCOPE} AND kind = 'fact'
                AND expires_at > now() AND strpos(lower(summary), lower(%s)) > 0
                ORDER BY updated_at DESC, item_id LIMIT %s''', self._key + (query, limit))
            return cur.fetchall()

    def _delete(self, kind, item):
        with _cursor() as cur:
            cur.execute(f'''DELETE FROM public.omega_agent_memory WHERE {_SCOPE}
                AND kind = %s AND (%s IS NULL OR item_id = %s)''', self._key + (kind, item, item))
            return cur.rowcount

    def clear_thread(self, thread):
        return self._delete('thread', _identifier(thread))

    def forget(self, item):
        return self._delete('fact', _identifier(item))

    def revoke(self):
        self._enabled = False
        return self._delete('fact', None)


@contextmanager
def _span(name, kind, parent=None):
    import mlflow

    # The default span context manager records exception text and stack traces.
    span = mlflow.start_span_no_context(name, span_type=kind, parent_span=parent)
    try:
        yield span
    except BaseException:
        span.end(status='ERROR')
        raise
    else:
        span.end(status='OK')


@contextmanager
def agent_turn():
    with _span('agent', 'AGENT') as root:
        token = _active_agent.set(root)
        try:
            yield root.trace_id
        finally:
            _active_agent.reset(token)


@contextmanager
def tool_call(name):
    parent = _active_agent.get()
    if parent is None:
        raise RuntimeError('tool calls require an agent turn')
    with _span(_identifier(name), 'TOOL', parent):
        yield


def call_tool(name, function, /, *args, **kwargs):
    with tool_call(name):
        return function(*args, **kwargs)


def _check(condition):
    if not condition:
        raise RuntimeError('verification failed')


def _verify_memory():
    initialize()
    scope = Scope(uuid4().hex, 'test-user', 'test-agent')
    memory = Memory(scope, long_term=True)
    try:
        memory.checkpoint('one', 'first')
        memory.checkpoint('one', 'second')
        item = memory.remember('prefer metric units', source='user')
        fresh = Memory(scope, long_term=True)
        _check(fresh.resume('one') == 'second' and fresh.resume('two') is None)
        facts = fresh.recall('METRIC')
        _check(len(facts) == 1 and facts[0]['item_id'] == item and facts[0]['source'] == 'user')
        _check(not fresh.recall('%'))
        for field in ('project', 'user', 'agent'):
            other = Memory(Scope(**{**vars(scope), field: uuid4().hex}), long_term=True)
            _check(other.resume('one') is None and not other.recall() and not other.forget(item))
        _check(fresh.forget(item) == 1 and not fresh.recall())
        _check(fresh.clear_thread('one') == 1 and fresh.resume('one') is None)
        memory.remember('test deletion', source='operator')
        _check(memory.revoke() == 1 and not fresh.recall())
    finally:
        memory.clear_thread('one')
        memory.revoke()


def _verify_trace(client):
    secret = uuid4().hex
    with agent_turn() as trace_id:
        _check(call_tool('echo', str.strip, secret) == secret)
        try:
            with tool_call('failure'):
                raise ValueError(secret)
        except ValueError:
            pass
    trace = client.get_trace(trace_id, display=False, flush=True)
    _check(secret not in trace.to_json() and len(trace.data.spans) == 3)
    spans = {span.name: span for span in trace.data.spans}
    root = spans['agent']
    _check(root.span_type == 'AGENT' and root.parent_id is None)
    for name, status in [('echo', 'OK'), ('failure', 'ERROR')]:
        span = spans[name]
        _check(span.span_type == 'TOOL' and span.parent_id == root.span_id)
        _check(span.status.status_code.value == status)


def _verify_skill(client):
    import mlflow

    name = 'omega-agent-probe'
    manifest = f'---\nname: {name}\ndescription: Synthetic registry check\n---\n\nReturn one.\n'
    try:
        version = client.get_skill(name=name).latest_version
    except mlflow.exceptions.MlflowException as exc:
        if exc.error_code != 'RESOURCE_DOES_NOT_EXIST':
            raise
        with TemporaryDirectory() as directory:
            path = Path(directory) / name
            path.mkdir()
            (path / 'SKILL.md').write_text(manifest, encoding='utf-8')
            version = mlflow.genai.register_skill(source=str(path), status='draft').version
    skill = client.get_skill_version(name=name, version=version)
    uri = skill.source.artifact_path
    _check(skill.status.value == 'draft' and uri.startswith(f'mlflow-artifacts:/skills/{name}/'))
    _check(mlflow.artifacts.load_text(artifact_uri=uri + '/SKILL.md') == manifest)


def verify():
    import mlflow

    _check(os.environ['MLFLOW_TRACKING_URI'].startswith(('http://', 'https://')))
    client = mlflow.MlflowClient()
    _verify_memory()
    print('Agent memory persistence, isolation and deletion verified')
    _verify_trace(client)
    print('Nested MLflow tool traces and redaction verified')
    _verify_skill(client)
    print('MLflow Skill registry draft and artifact verified')


if __name__ == '__main__':
    if sys.argv[1:] != ['verify']:
        raise SystemExit('usage: python omega_agent.py verify')
    try:
        verify()
    except Exception as error:
        # Never echo connection strings, payloads or server error responses.
        raise SystemExit(f'Agent verification failed ({type(error).__name__})') from None
