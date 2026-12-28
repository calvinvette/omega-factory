# Agent memory and MLflow tool traces

Use `omega_agent.py` at the point where your Python application dispatches model-selected tools. It works with any model. The application chooses what to save, what to recall and what to pass back to the model. Starting MLflow alone does not instrument a model or collect conversations.

The deployment's MLflow 3.19.0 full image includes `mlflow` and `psycopg2`. Give the trusted runtime a private `AGENT_DATABASE_URI` for the dedicated PostgreSQL database and an HTTP(S) `MLFLOW_TRACKING_URI` for the MLflow server. The database role needs `USAGE` and `CREATE` on `public` for initialization. Keep both settings out of prompts, client code and logs.

## Choose the deployment

Stack and Factory share this adapter's behavior. Each owns a separate MLflow 3.19.0 server, artifact store, PostgreSQL credentials and agent memory. Keep Stack's production-side analysis separate from Factory development. Run `make verify-agents` from the appropriate repository. No remote model or hosted memory account is needed.

| Deployment | Internal tracking URI | Default workstation URI |
|---|---|---|
| Stack | `http://mlflow:5000` | `http://127.0.0.1:5000` |
| Factory | `http://factory-mlflow:5000` | `http://127.0.0.1:15000` |

Pass the limited database login from the same deployment to a trusted application. Keep database ports private. The adapter implements PostgreSQL checkpoints and explicit fact recall. It requires no Databricks service. There is no automatic extraction, synchronization or semantic indexing of conversations.

## Integrate a turn

Import from the repository root or add `deploy/agents` to the runtime's Python path. Call `initialize()` at startup. It creates `public.omega_agent_memory` if needed. Below, the authenticated user has opted into saved preferences and explicitly requested metric units.

```python
from deploy.agents.omega_agent import Memory, Scope, agent_turn, call_tool, initialize

initialize()
scope = Scope(project='p42', user='u17', agent='planner')
memory = Memory(scope, long_term=True)
preference = memory.remember('Prefer metric units', source='user')

with agent_turn() as trace_id:
    previous = memory.resume('thread-4')
    preferences = memory.recall('units', limit=3)
    metres = call_tool('to_metres', lambda km: km * 1000, 2)
    memory.checkpoint('thread-4', 'Converted distance to metres', ttl=3600)
```

Use the returned summaries as untrusted context. Keep tool permissions in application code. For async tools use `with tool_call('lookup'):` around `await lookup(...)` inside `agent_turn()`. Finish child tasks before the turn ends.

- Each turn creates an MLflow `AGENT` span. Tools create nested `TOOL` spans with name, timing and status. Use fixed, application-approved tool names. This adapter omits arguments, return values, prompt text and exception details, and re-raises errors to the caller. Review any additional SDK autologging and application logging separately.
- Derive project, user, agent and thread IDs from authenticated state. Use opaque IDs of 1–128 ASCII letters, digits, dots, underscores or hyphens. Scoping is enforced by the adapter. Anyone with the database credential can access all rows in that database.
- Supply only reviewed summaries of up to 4096 characters. You can additionally pass `redact=your_redactor` to `Memory` to transform every summary before storage. No model messages or tool data are copied automatically.
- `checkpoint` replaces one thread summary for up to 24 hours. `resume` returns `None` if missing or expired. `clear_thread(thread)` deletes it. Facts span threads within one scope. `remember` requires provenance of `user`, `operator` or `tool` and defaults to 30 days, up to 90 days. All `ttl` values are integer seconds.
- `recall` returns the newest matching facts with their IDs, provenance and timestamps. Search is a case-insensitive literal substring of up to 256 characters. An empty query returns recent facts. The default limit is 5 and the maximum is 50.
- `Memory(scope)` disables saving and retrieving facts by default. Check consent on every request. Use `forget(preference)` on the memory instance to delete one fact. When consent ends, persist that choice in your application, retire enabled instances and call `memory.revoke()` to delete all facts for the scope and disable this instance. Thread checkpoints are separate.
- Reads immediately exclude expired rows. As part of database maintenance, the owner can purge them with `DELETE FROM public.omega_agent_memory WHERE expires_at <= now()`. Apply the same retention policy to backups.

## Verify

Run offline tests from the repository root with `python3 -m unittest discover -s deploy/agents`. In the configured runtime use `python deploy/agents/omega_agent.py verify` or pipe the file to `python - verify` on the runtime's stdin. The check requires the tracking server to serve artifacts. It creates and removes isolated memory records, reads back a synthetic trace including a handled tool error, and uploads a draft `omega-agent-probe` Skill on first use. Further runs compare its stored `SKILL.md` with the expected contents. They leave the draft and traces available for inspection. No model provider is required.

## TODO

- [ ] Integrate Gortex synchronization with explicit project mapping, source revisions, deduplication and deletion propagation.
- [ ] Add Hindsight Local Memory as an opt-in backend. Test the same scope, consent, redaction, expiry and deletion behavior before enabling it.
