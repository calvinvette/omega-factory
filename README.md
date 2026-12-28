# Omega Factory

Development environments, review automation and release controls for [Omega Platform](https://github.com/calvinvette/omega-platform). Agents can propose changes and open pull requests. Humans own merges and deployments.

Run a private CI/CD environment for platform development. GitLab hosts a synthetic project. A push to `main` triggers a trusted Jenkins job that verifies the revision, writes immutable evidence to Nexus, records a run in Factory MLflow and opens a review item in Plane. Argo CD compares the same revision and waits for a human to sync it.

**Factory owns its data.** Its MLflow 3.19.0 server, artifact volume, PostgreSQL databases and agent memory work independently of `omega-stack`. Stack can be running or stopped. Reserve its tracking service for production-side analysis. Use synthetic examples and keep case evidence out of engineering memory.

## Review with Omega Identity

When connected, open `https://<certificate-host>:8445/` and sign in through Omega Identity. A Factory viewer can inspect six checks for the demo project. An operator can request verification of the current main revision. The [access guide](docs/DEPLOYMENT.md) explains the roles, provisioning and native maintenance boundary. Factory also works independently without Identity.

## Start with Podman

From the repository root on Linux with rootless Podman, Docker Compose v2, Git, GNU Make, Python 3.12, `uv`, `htpasswd` and a user systemd session, run the following commands. The [Podman guide](deploy/README.md) covers first boot, other engines, resources and recovery.

```sh
make install
make dev
make ps
make verify
make verify-agents
```

On first boot `make dev` creates `.env` with private, unique passwords and tokens, builds the four local images, initializes the services and verifies a real GitLab push event through the demo. Allow several minutes for the images, migrations and service startup. Use `make up` after `make stop` and `make dev` after changing an image. `make down` preserves the named volumes.

| Local service | Operator login | Credential key in `.env` |
|---|---|---|
| [GitLab CE](http://127.0.0.1:8929/root/factory-demo) | `root` | `GITLAB_ROOT_PASSWORD` |
| [Jenkins](http://127.0.0.1:8180/job/factory-verify/) | `admin` | `JENKINS_ADMIN_PASSWORD` |
| [Nexus Repository OSS Core](http://127.0.0.1:8181/) | `admin` | `NEXUS_ADMIN_PASSWORD` |
| [Argo CD](http://127.0.0.1:8182/) | `admin` | `ARGOCD_ADMIN_PASSWORD` |
| [Plane Community](http://127.0.0.1:8183/omega/) | `PLANE_ADMIN_EMAIL` | `PLANE_ADMIN_PASSWORD` |
| [Factory MLflow](http://127.0.0.1:15000/) | `admin` | `MLFLOW_UI_PASSWORD` |

The links above are loopback endpoints for a local installation. For [LAN and VPN access](deploy/README.md#lan-and-vpn-access) keep the HTTP gateway on `127.0.0.1`, configure `PUBLIC_SCHEME=https` and publish the six [native maintenance endpoints](docs/ENDPOINTS.md) through Platform TLS. Use the DNS name on the certificate for browser access. Keep the local credential file private and back it up with the service data. Initial Argo state `OutOfSync` and `Missing` is expected for the pending demo ConfigMap. A green build grants no deployment rights.

**Development scope** · This installation is intended for trusted operators. [Sonatype ended updates to OSS Core](https://github.com/sonatype/nexus-public/blob/main/README.md). Keep Nexus private. The [roadmap](docs/superpowers/plans/2026-12-20-omega-factory.md) identifies outstanding release controls and untrusted code isolation.

## Guides

- [Code atlas and diagrams](docs/CODE_ATLAS.md)
- [Developer quickstart](docs/QUICKSTART-DEVELOPER.md) and [test plan](docs/TESTING_PLAN.md)
- [Current progress](PROGRESS.md) and [changelog](CHANGELOG.md)

- [Podman operations, connections, replay and recovery](deploy/README.md)
- [Kubernetes deployment, validation and cluster-specific credentials](deploy/k8s/README.md)
- [Skills, tool-call traces, memory, Gortex sync and Hindsight Local Memory TODOs](deploy/agents/README.md)
- [Make command reference](docs/MAKEFILE.md)

- [Permission model and acceptance criteria](SPEC.md)
- [Build plan for environments, review and release evidence](docs/superpowers/plans/2026-12-20-omega-factory.md)

[MIT license](LICENSE)
