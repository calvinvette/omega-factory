# Omega Factory code atlas

Factory verifies an engineering revision and records reproducible evidence for human review. It operates independently of Stack. Start in [Makefile](../Makefile) for commands, [candidate verification](../deploy/jenkins/build.py) for evidence and [Factory Access](../deploy/identity/server.py) for the SSO boundary.

## Podman architecture

![Operator and reviewer paths, project services and independent storage](diagrams/architecture.png)

[Architecture source](diagrams/architecture.mmd)

The private Factory gateway serves the six native tools. Platform TLS terminates external connections to it. The optional Identity edge serves a separate client and API for scoped project work. Operators use the [endpoint table](ENDPOINTS.md) to choose the right entry point. Application credentials remain in containers or private operator settings.

## Source map

![Deployment paths, configuration, evidence and access code](diagrams/modules.png)

[Module source](diagrams/modules.mmd)

| Change | Sources | Check |
| --- | --- | --- |
| Project settings | [config.py](../deploy/config.py), [manager](../scripts/config-manager), [template](../.env.example) | Protect ownership, avoid secret output and preserve values on repeated setup. |
| Podman lifecycle | [local.py](../deploy/local.py), [Compose](../compose.yml), [gateway](../deploy/gateway/) | Match engine, published addresses, image contents and health timers. |
| Bootstrap | [bootstrap.py](../deploy/bootstrap.py), [GitLab](../deploy/gitlab.rb), [Plane](../deploy/plane.py), [Argo CD](../deploy/argo.py) | Check ownership and existing privileges before reconciliation. |
| CI and storage | [Jenkins](../deploy/jenkins/), [Nexus](../deploy/nexus/) | Validate project, revision, immutable digest and safe repeat deliveries. |
| SSO and roles | [Security](../deploy/identity/security.py), [server](../deploy/identity/server.py), [UI](../deploy/identity/ui/) | Reject foreign audiences, stale sessions, disallowed origins and unauthorized actions. |
| Restricted integrations | [Provisioning](../deploy/identity/provision.py), [Plane reader](../deploy/identity/plane_reader.py), [evidence](../deploy/identity/evidence.py) | Keep evidence readers distinct from publishers. Never return service credentials. |
| Agent clients | [Adapter](../deploy/agents/omega_agent.py), [database setup](../deploy/memory.py) | Keep Factory memory and tracking isolated. |
| Cluster installation | [Renderer](../deploy/k8s/render.py), [installer](../deploy/k8s/cluster.py), [settings](../deploy/k8s/settings.yaml) | Verify namespace ownership, RBAC, storage and network policies. |

## First boot and reconciliation

![Local launch, provisioning and optional Access startup](diagrams/bootstrap.png)

[Bootstrap source](diagrams/bootstrap.mmd)

The operator runs startup steps in dependency order. An existing install reuses managed credentials and persisted objects. Stop on a foreign identity or a conflicting record. Follow [recovery and upgrades](../deploy/README.md#recovery-and-upgrades) before modifying stored state.

## Candidate verification

![A main push produces matching evidence and a manual deployment comparison](diagrams/verification.png)

[Verification source](diagrams/verification.mmd)

Use the exact commit to correlate the [six systems](../deploy/README.md#follow-a-candidate). The trusted Jenkins job reads a small marker. The example grants no right to run arbitrary branch scripts. Argo CD compares independently. A human decides whether to sync.

## Browser access

![SSO session, evidence review and registration of a verification request](diagrams/access.png)

[Access source](diagrams/access.mmd)

Views and execution use distinct permissions. The server reads the current branch before submitting a verification. The browser compares the queued commit to the refreshed evidence. If main moves, the operator reviews the new candidate separately.

## Agent state

![Factory trace and memory paths](diagrams/agents.png)

[Agent source](diagrams/agents.mmd)

The [agent guide](../deploy/agents/README.md) covers the Skills Registry, tool traces, consent, retention and the pending Gortex and Hindsight integrations. Tracking storage, agent memory and Plane each have separate databases.

## Kubernetes boundary

![Namespaces, optional restricted TLS gateway and Argo CD control path](diagrams/cluster.png)

[Cluster source](diagrams/cluster.mmd)

The [cluster deployment](../deploy/k8s/README.md) uses the selected Kubernetes API. The local Podman installation instead runs an isolated control plane without a worker. Factory Access runs with the Podman integration. The cluster renderer keeps native services private.

Use the [quickstart](QUICKSTART-DEVELOPER.md), [Make targets](MAKEFILE.md), [deployment guide](DEPLOYMENT.md) and [test plan](TESTING_PLAN.md). Update diagrams and their PNGs together when a flow changes.
