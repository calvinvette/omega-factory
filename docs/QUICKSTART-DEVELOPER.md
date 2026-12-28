# Factory developer quickstart

Use a Linux development host with Git, GNU Make, Bash, Python 3.12, uv, rootless Podman, a Compose v2 provider, `htpasswd` and a user systemd session. Review [resources and prerequisites](../deploy/README.md#prepare-the-host). Factory owns its data and can run with Stack stopped.

## Test without live services

```sh
make install
make quality
make -s render IMAGE_TAG=review > /tmp/factory-review.yaml
```

The first render downloads a checksum-verified Argo CD manifest. Inspect the output and remove the temporary file afterward. The [test plan](TESTING_PLAN.md) describes optional browser, native and control-plane checks.

## Start an isolated development installation

```sh
make configure-setup
make configure-status
make config
make dev
make ps
make verify
make verify-agents
```

Keep the generated owner-only file private. Do not publish `compose config` output or full logs. `make dev` creates a synthetic GitLab project, installs a fixed Jenkins job and reconciles its integrations. Check the same commit in all six applications using the [candidate walkthrough](../deploy/README.md#follow-a-candidate). Leave Argo CD in manual mode.

For a container already provisioned with the correct images, `make stop` and `make up` preserve volumes and reuse credentials. Check the selected Podman engine before diagnosing a missing service. The native Factory engine can differ from the configured Stack machine.

See [deployment](DEPLOYMENT.md) for TLS and the optional SSO client, [endpoints](ENDPOINTS.md) for native and project routes, [Make commands](MAKEFILE.md) for targeted operations and the [code atlas](CODE_ATLAS.md) for source and diagrams.
