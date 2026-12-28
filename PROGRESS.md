# Factory progress · 2026-12-28

## Completed

- The Podman installation runs GitLab CE, Jenkins, Sonatype Nexus Repository, Argo CD, Plane and an independent MLflow 3.19.0 with its own PostgreSQL storage. Factory does not need Stack to start or retain development evidence.
- A GitLab change starts Jenkins. The verifier compares the exact revision across all six systems, including a Nexus artifact, a Plane issue, an MLflow run and the Argo CD comparison. Deployment stays manual.
- Factory Access uses Omega Identity for sign-in and role checks. Viewers can inspect evidence and operators can queue a verification. Native administration remains separate. The Platform TLS gateway supports external certificates on published endpoints.
- Verified all six services again against Jenkins build 8 after a full container restart. Verified sign-in, role separation, Plane's native workspace login, MLflow Skills, nested tool traces and isolated memory deletion. Local quality checks ran with native, API and browser coverage enabled.
- Validated Kubernetes manifests against a test API server. Added continuous checks, a [code atlas](docs/CODE_ATLAS.md) and [operator instructions](docs/DEPLOYMENT.md).

## In progress

Review the checkpoint together with the Platform's pinned Identity, Stack and HostUI revisions. Keep native administration on a trusted network. Review membership before admitting guests to the Plane FACT project because its guest visibility also applies to the evidence reader's peers.

## Blockers

Production federation and outbound mail require operator credentials. A Kubernetes workload rollout still needs a target cluster with storage, network policy enforcement, trusted certificates and approved images. Local Podman testing can continue independently.

## Next

1. Rehearse recovery of the Factory databases, artifact stores and private configuration together. Repeat [verification](docs/TESTING_PLAN.md) against a new commit.
2. Exercise the Kubernetes rollout and external TLS routes with real clients before publishing any listener.
3. Design opt-in Gortex synchronization and Hindsight Local Memory adapters with retention and deletion checks. Preserve the boundary between development and production data.
