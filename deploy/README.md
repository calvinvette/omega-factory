# Podman installation and operations

The [quick start](../README.md) lists ports and account names. This is a private development environment. It needs no `omega-stack` checkout, service, network, database or credentials. Factory always starts its own MLflow server, PostgreSQL backend, artifact store and agent memory database.

## Prepare the host

Use Git, GNU Make, Bash, `uv`, Python 3.12, `htpasswd` (Apache utilities), rootless Podman and the Docker Compose v2 CLI. The native Linux path needs a working user systemd session for Podman health timers. The tested host runs Linux ARM64 and Podman 5.6. Allow multiple CPU cores, several gigabytes of images and enough memory for GitLab, the Java services and Plane concurrently. The GitLab development limit alone is 4608 MiB. Check free disk and memory before the first pull.

The native launcher starts a private, temporary Podman API socket for each Compose command. It selects local storage using [native.conf](native.conf), including for transient health checks. It leaves other Podman connections and machines untouched. `make ps` and `python3 -B -m deploy.local engine ps` use the same engine as Factory. Plain `podman ps` may show a different machine. `PODMAN_NATIVE=0` selects the configured Podman connection. `CONTAINER_ENGINE=docker` selects Docker Compose. Keep the same engine and user for subsequent operations.

First boot requires access to the pinned OCI images, the Nexus distribution, Jenkins plugin downloads and the [Argo CD installation manifest](https://github.com/argoproj/argo-cd/blob/v3.6.7/manifests/install.yaml). The custom images use scoped build contexts. Jenkins verifies its [plugin checksums](jenkins/plugins.lock), and the installer verifies the Argo manifest before caching it under `$XDG_CACHE_HOME/omega-factory` or `~/.cache/omega-factory`.

```sh
make install
make configure-setup
make config
make dev
make verify-agents
```

`make configure-setup` fills missing settings from [the template](../.env.example) and writes an owner-only `.env` with mode `0600`. `FACTORY_ENV_FILE` selects an alternative private path. The file contains passwords and service tokens. Read it locally in a trusted editor. Keep it out of Git, screenshots and tickets. A repeated setup preserves credentials and removes the preliminary shared MLflow settings. `make configure-status` validates it without showing credentials.

## LAN and VPN access

The [gateway](gateway/Caddyfile) is the only Podman container that publishes ports. It forwards GitLab, Jenkins, Nexus, Argo CD, Plane and MLflow on the six configured ports. Databases, queues, object storage and the Kubernetes API have no host port. Kubernetes deployments use the separate private [port-forwarding workflow](k8s/README.md).

Use the following sequence for an existing installation. Replace the example names and IP addresses with those of your host. On a new installation omit `make stop`. The setup command preserves existing passwords and adds the MLflow browser password on upgrade.

```sh
make configure-setup
make stop
make configure-update KEY=PUBLIC_HOST VALUE=factory.example.ts.net
make configure-update KEY=PUBLIC_ALIASES VALUE=192.168.1.20,factory.local,100.64.0.20
make configure-update KEY=BIND_HOST VALUE=0.0.0.0
make dev
make verify
make verify-agents
```

`0.0.0.0` publishes on every IPv4 interface. Choose a `PUBLIC_HOST` reachable by the intended users for generated links. `PUBLIC_ALIASES` is a comma-separated list of other DNS names or IPv4 addresses with no ports, schemes, wildcards or spaces. The operator derives Plane and MLflow browser origins from these values and the configured ports. Loopback and `localhost` remain accepted. Run `make up` after changing addresses. Old reports retain their original URLs. On a client, for example, use `http://192.168.1.20:8183/omega/` or `http://factory.example.ts.net:8183/omega/`. To return to local access set both `BIND_HOST` and `PUBLIC_HOST` to `127.0.0.1`, set `PUBLIC_ALIASES` to `localhost`, then run `make up`.

Restrict inbound traffic to trusted clients using your LAN firewall and VPN policy. The hostname checks reject unexpected hosts but do not restrict client IPs. These HTTP endpoints rely on a trusted transport. Prefer an encrypted VPN or SSH tunnel for credentials. Avoid exposing them to the Internet. This deployment does not modify firewall rules.

The gateway requires HTTP Basic authentication on the published MLflow port, including on loopback. Use `admin` with `MLFLOW_UI_PASSWORD`. For an external SDK use `MLFLOW_TRACKING_USERNAME` and `MLFLOW_TRACKING_PASSWORD` from a secret manager. Jenkins and agent checks use `http://factory-mlflow:5000` on the private container network. Keep those credentials out of URLs, command arguments and logs.

For a loopback-only installation an SSH tunnel also works. From your workstation run the following with the SSH destination for your server.

```sh
ssh -N -L 8929:127.0.0.1:8929 -L 8180:127.0.0.1:8180 -L 8181:127.0.0.1:8181 \
  -L 8182:127.0.0.1:8182 -L 8183:127.0.0.1:8183 -L 15000:127.0.0.1:15000 user@factory-host
```

## What runs

| Service | Persistent state and purpose |
|---|---|
| Caddy 2.11.9 | Unprivileged gateway with a read-only filesystem. It checks allowed hostnames, forwards each application and protects the published MLflow API and UI. |
| GitLab CE 19.7.0 | Omnibus with internal PostgreSQL, Redis, HTTP Git and separate `gitlab-config`, `gitlab-data`, `gitlab-logs` volumes. SSH and a registry are unnecessary for the demo. |
| Jenkins 2.580.3 | `jenkins-home` holds credentials, job history and archived `report.json` files. A trusted image supplies the `factory-verify` job. |
| Nexus Repository OSS Core 3.98.1-01 | `nexus-data` contains the private raw `factory-evidence` repository and local identities. [The OSS release line is no longer updated](https://github.com/sonatype/nexus-public/blob/main/README.md). Keep it isolated and review support before expanding use. |
| Argo CD 3.6.7 | API server, repo server, application controller and private Redis. `kube-data` holds the dedicated control plane. Server and controller use distinct, refreshed Kubernetes service account tokens. |
| [Plane Community](https://plane.so/open-source) 1.5.3 | Proxy, frontend, spaces, instance admin, live collaboration, API, worker, scheduler and migration job. `plane-db`, `plane-redis`, `plane-mq` and `plane-uploads` hold PostgreSQL, Valkey, RabbitMQ and S3-compatible uploads. |
| MLflow 3.19.0 | Dedicated PostgreSQL 17 (`mlflow-db`) and served files (`mlflow-artifacts`) for development runs, model versions, [Skills](https://www.mlflow.org/docs/latest/genai/skill-registry/) and traces. One HTTP worker, telemetry and background job execution disabled. |
| Agent memory | `agent-db` is a separate PostgreSQL 17 volume. The `omega_agent` login can initialize the memory table. It has no database creation or superuser rights. |

The private Podman control plane uses [agentless K3s](https://docs.k3s.io/advanced#running-agentless-servers-experimental). It stores and compares GitOps resources and can apply the demo ConfigMap. It has no worker node, cluster ingress or published Kubernetes API. Use the [Kubernetes installation](k8s/README.md) for a cluster with workers.

## Follow a candidate

1. Open `root/factory-demo` in GitLab. The seed commit contains `gitops/marker.json`. The operator can change its message through a reviewed change to `main`. Keep `gitops/` limited to this one small JSON ConfigMap.
2. GitLab sends a push webhook to Jenkins over the private network. The initial installation uses GitLab's push-event test with the real default branch. Only the Jenkins listener is added to GitLab's local webhook allowlist. Jenkins checks the token, project, event, ref and full commit ID.
3. Jenkins fetches the main branch with a read-only project token. It refuses stale revisions and inspects the blob without checking it out or executing repository content. The job writes the commit and SHA-256 digest to `factory-evidence/builds/<commit>/evidence.json` in Nexus. The publisher can read and upload. Anonymous access is disabled. `ALLOW_ONCE` prevents overwrites.
4. Open `Omega Factory CI` in Factory MLflow. Each candidate run records the commit, digest and links to Jenkins, GitLab and Nexus. In Plane open the `Omega` workspace and `Factory` project. The CI account creates a `FACT` review item using the commit as its external ID. Jenkins archives the identifiers and links in `report.json`. Re-delivery reuses matching evidence, the run and the work item.
5. In Argo CD inspect `factory-demo`, its source revision and diff. The project permits only the private demo repository and ConfigMaps in the demo namespace. The controller cannot edit Deployments or read target Secrets. A second project token gives Argo CD read access to Git. Before any manual sync, compare the exact commit and digest against the report. A new revision requires a fresh decision. There is no automatic sync, promotion, merge, deployment approval or rollback.

`make verify` checks the latest successful report against Git, Nexus, MLflow, Plane and Argo CD. It sends a [Jenkins dry run](https://plugins.jenkins.io/generic-webhook-trigger/) for the same push with both a correct and an incorrect webhook token. Only the correct token should match the expected job and revision. Neither check schedules a build. `make verify-agents` uses the internal MLflow endpoint and the limited agent login. It verifies draft Skill upload and retrieval, nested redacted `TOOL` spans and memory persistence, isolation and deletion. See [application integration](agents/README.md) for retention, provenance and consent. Host environment variables cannot select Stack as the tracking server.

## Recovery and upgrades

- `make ps` should show running services and one completed `migrator` with exit code 0. GitLab and Plane can take several minutes on first creation. `make logs SERVICE=api` and `make logs SERVICE=gitlab` help diagnose delays. Inspect logs privately before sharing. Never publish full Compose configuration or container inspection output.
- After an interrupted boot, fix the underlying issue and run `make up`. Use `make bootstrap` to retry provisioning on already running services. The scripts use GitLab Rails and Plane Django APIs from the pinned releases. Retest both integrations before upgrading. Preserve the managed project description, initial account names, storage policy and credential file. Investigate a mismatch before retrying.
- If a build fails, check `factory-verify` in Jenkins. When a dependency recovers use the GitLab project webhook's **Test → Push events** action. Verify that the `main` revision still matches. Jenkins can resume a single matching `RUNNING` MLflow run or reuse a `FINISHED` one. It stops on failed, cancelled, deleted, conflicting or duplicate records. Investigate the history and create a corrected commit if needed. Never delete an old artifact to force a pass.
- Provisioning checks the agent login over TCP and rejects unexpected database privileges. It also checks the Plane operator and Jenkins account memberships. The operator needs admin role 20 and Jenkins needs member role 15 in the workspace and project. Keep Jenkins out of the instance administrators. Resolve any differences with the original administrator and the matching credential backup before retrying.
- Treat this Jenkins controller as trusted. The administrator controls all jobs. Never run untrusted PR code here or mount the container socket. The embedded services use private HTTP. MLflow relies on the gateway for external authentication and trusts the internal container network. Separate untrusted builds, enforce TLS and identity policy, and replace unsupported components before extending this environment beyond trusted development.
- Before updates stop Factory with `make stop`, take consistent snapshots of the `omega-factory_` named data volumes and back up `.env` separately in encrypted storage. Preserve the GitLab keys, Jenkins home, Nexus DB and blobs, PostgreSQL databases, MLflow artifacts, uploads and K3s data together. Restore into the same engine, volume names and image versions, then run `make up`, `make verify` and `make verify-agents`. Use `make dev` when rebuilding images. `make down` retains named volumes. Replacing `.env` alone does not rotate stored database or application credentials.

See [Make commands](../docs/MAKEFILE.md) for build, test and installation details.
