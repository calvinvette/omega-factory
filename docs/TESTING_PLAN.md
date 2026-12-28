# Factory verification plan

## Automated gates

Use Python 3.12. Run `make install` and `make quality`. The [hosted workflow](../.github/workflows/verify.yml) also checks simulated candidate transitions in Chromium, disposable Compose configuration and rendered cluster resources. These gates do not require production credentials or a running Stack.

```sh
uv pip install --python .venv/bin/python playwright==1.66.1
.venv/bin/python -m playwright install chromium
FACTORY_TEST_BROWSER=1 make quality
```

Install the browser system dependencies on the runner. To exercise Linux Podman, user systemd, PostgreSQL restore and a temporary Kubernetes API, build the local images and run `make test-native` and `make test-api`. With all prerequisites available, use the following combined check.

```sh
FACTORY_TEST_NATIVE=1 FACTORY_TEST_API=1 FACTORY_TEST_BROWSER=1 make quality
```

| Risk | Evidence and required result |
| --- | --- |
| Credential exposure or cross-environment writes | [Configuration](../tests/test_local.py), [memory](../tests/test_memory.py), [agent policy](../deploy/agents/test_omega_agent.py). Keep private values out of output and verify isolated, consented memory. |
| Candidate drift and retries | [Pipeline](../tests/test_pipeline.py), [recovery](../tests/test_recovery.py) and [browser regression](../tests/test_access_ui.py). Reuse matching evidence and flag a changed branch before reporting success. |
| Unapproved release | [Argo CD](../tests/test_argo.py), [manifests](../tests/test_k8s.py) and [API admission](../tests/test_cluster_api.py). Keep automatic sync disabled, scope controller permissions and restrict TLS ingress. |
| Role escalation | [Access](../tests/test_access.py), [HTTP](../tests/test_access_http.py) and [reader provisioning](../tests/test_factory_identity.py). Reject stale credentials, wrong audiences, incorrect origins and viewer writes. |
| Broken external URLs | [TLS tests](../tests/test_tls.py) and [native gateway](../tests/test_local.py). Check exact host, scheme, Plane redirect, rejected unknown hosts and authenticated MLflow. |

## Running installation

1. Record engine, image IDs, project revision and volumes. Run `make verify` to validate the existing six-service evidence and both webhook dry runs. Run `make verify-agents` for the independent Skills Registry, nested redacted tool calls and scoped memory deletion.
2. Check the [external ports](ENDPOINTS.md) with verifying clients. Confirm Keycloak access, a successful Plane login, a refused anonymous MLflow request, only loopback HTTP backends and correct generated links.
3. On a connected development installation run Identity browser acceptance. With `OMEGA_FACTORY_VERIFY=1` an authorized operator queues a real job. Verify viewer denial, exact revision, newer completed build, immutable artifact, matching run and work item, then repeat `make verify`. No step should initiate a sync or merge.
4. Restart while preserving volumes. Verify the original candidate and connections. If testing a cluster, exercise a real worker rollout, [client label enforcement](../deploy/k8s/README.md#optional-tls-listeners) and storage recovery separately from API admission.

Use synthetic project data and clean up only the dedicated test records. Keep signed links, browser state, API keys and full service logs private.
