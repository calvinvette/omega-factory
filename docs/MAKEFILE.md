# Make commands

Run these commands from `omega-factory`. Use `make help` for a short list, [Podman operations](../deploy/README.md) for local setup and [Kubernetes operations](../deploy/k8s/README.md) for a cluster. Native rootless Podman is the Linux default. Set `CONTAINER_ENGINE=docker` or `PODMAN_NATIVE=0` consistently to select another backend.

| Command | Effect |
|---|---|
| `make install` | Create or reuse `.venv` with `uv` and install the pinned Python tools. |
| `make configure-setup` | Fill missing values and generate independent credentials in `.env` or `FACTORY_ENV_FILE`. `configure-init` and `configure-setup-ci` are aliases. |
| `make configure-status` | Validate ownership, mode, settings and credentials without showing their values. |
| `make configure-update KEY=MLFLOW_PORT VALUE=15001` | Change one public setting atomically. Run `make up` to reconcile changes. |
| `make config` | Validate Compose with the current private configuration and generated host and origin lists. |
| `make configure-update KEY=BIND_HOST VALUE=127.0.0.1` | Keep HTTP on loopback. Configure `PUBLIC_HOST`, `PUBLIC_ALIASES` and `PUBLIC_SCHEME` for [external TLS](../deploy/README.md#lan-and-vpn-access). |
| `make access-up` | Build and start the optional [Factory Access](DEPLOYMENT.md) container after connecting Identity. Reconcile its limited service accounts. |
| `make access-stop` | Stop and remove the access container and its runtime secret. The private connection file remains. |
| `make dev` | Configure, build, start, provision and verify the development installation. |
| `make docker-build` | Build the Jenkins, Nexus, Podman K3s and Caddy gateway images. |
| `make up` or `make docker-run` | Start using local images, run migrations, reconcile the demo and verify it. |
| `make bootstrap` | Retry provisioning and verification against the running services. |
| `make verify` | Check the main revision against the Jenkins report, Nexus evidence, MLflow run, Plane item and Argo CD comparison. Dry-run the same push with valid and invalid webhook credentials without queuing a build. |
| `make verify-agents` | Exercise Skill artifacts, tool traces and private PostgreSQL memory. Leaves a draft Skill and synthetic traces. |
| `make ps` and `make logs SERVICE=jenkins` | Inspect container status or recent service logs. Handle logs as private. |
| `make stop` and `make down` | Stop the containers or remove containers and project network. Both retain named volumes. |
| `make lint`, `make type-check`, `make test` | Run syntax and lint checks, mypy, or the offline test suites. `make quality` runs all three. |
| `FACTORY_TEST_BROWSER=1 make test` | Include the isolated [browser regression](TESTING_PLAN.md) after installing Playwright and Chromium. |
| `make test-native` | Test the gateway login redirect, unknown host and anonymous MLflow rejection, health timer routing and restored agent credentials on Linux with Podman and user systemd. Runs a gateway with networking disabled and a disposable PostgreSQL container on a private test network. |
| `make test-api` | Use a disposable K3s control plane for admission, Secret and permissions tests. Build the kube image first. |
| `make render` | Print non-secret Kubernetes resources. The first render fetches a checksum-verified Argo CD manifest. |
| `make docker-tag`, `make docker-push` | Tag the two custom Kubernetes images or tag and publish them. Set a real `IMAGE_REGISTRY` and a release `IMAGE_TAG`. |
| `make deploy-image` or `make docker-build-push` | Build images, tag Jenkins and Nexus, then publish both to the selected registry. |
| `make deploy` | Install with `KUBE_CONTEXT`, `IMAGE_REGISTRY` and `IMAGE_TAG`. Set `INSTALL_CRDS=1` only for a fresh Argo CRD installation. |
| `make forward` | Hold the six loopback port forwards until interrupted. |
| `make verify-cluster` | Establish temporary port forwards and check a deployed candidate. Stop any existing forwards on those ports first. |
| `make verify-cluster-agents` | Run the live agent checks in a limited Kubernetes Job. |

The cluster commands require `KUBE_CONTEXT`. Use the same `NAMESPACE`, `PORT_OFFSET` and optional `STORAGE_CLASS` as the deployment. `make render` works without a context or `.env`. It uses placeholder image coordinates until `IMAGE_REGISTRY` and `IMAGE_TAG` are supplied.
