# Changelog

## Unreleased · 2026-12-28 checkpoint

### Added

- Podman deployment and Kubernetes renderer for GitLab CE, Jenkins, Nexus Repository, Argo CD, Plane and Factory's independent MLflow and PostgreSQL. GitLab deliveries now record evidence across all six tools with a manual Argo CD sync decision.
- MLflow 3.19.0 Skill registration, tool-call tracing, opt-in agent memory and isolation checks. See the [code atlas](docs/CODE_ATLAS.md) for the ownership boundaries.
- Omega Identity sign-in for the Factory Access portal, separate viewer and operator permissions, read-only evidence credentials, bounded verification requests and status tracking for the queued revision.
- External TLS support through the Platform gateway, private backend listeners, Kubernetes ingress restrictions and an HTTPS path for Plane's native workspace.
- Hosted verification, browser tests and [deployment](docs/DEPLOYMENT.md), [development](docs/QUICKSTART-DEVELOPER.md) and [test](docs/TESTING_PLAN.md) guides.

### Changed

- The native agent-memory restore test uses ephemeral PostgreSQL storage and checks that the fixture cannot leave a persistent database volume behind.
- The Argo CD installer and Kubernetes renderer retry temporary HTTP server failures up to three times on a cache miss. A digest mismatch still stops the operation before parsing or caching the manifest.
- Factory keeps development credentials, metadata, traces and artifacts separate from Stack. Retain the private configuration when upgrading an existing installation.
- Bootstrap checks previously provisioned identities and repeat deliveries. Gateway and Jenkins images set explicit read permissions on packaged application files so builds from restrictive checkouts remain usable by the container user.
