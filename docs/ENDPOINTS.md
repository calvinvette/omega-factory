# Factory endpoints

Use the configured certificate DNS name and the published HTTPS ports. For example, `https://factory.example.org:8445/` opens Factory Access. Use the [Podman guide](../deploy/README.md) for private port mappings and the [cluster guide](../deploy/k8s/README.md) for private Kubernetes forwards.

## Factory Access

The [same-origin service](../deploy/identity/server.py) runs on the application network behind the Identity edge. The browser uses a separate Keycloak client and the Factory API audience. Use the [role matrix](DEPLOYMENT.md#connect-identity-on-podman) to grant access. Never send operator or service secrets in a browser request.

| Method and path | Result |
| --- | --- |
| `GET /` | Review interface and sign-in controls. |
| `GET /health` | Application readiness. Each tool has a separate evidence check. |
| `GET /api/config` | Public issuer, client ID, canonical origin, HostUI and maintenance links. |
| `GET /api/me` | Verified subject, username, role and permissions for the current bearer token. |
| `GET /api/evidence` | Authorized readers receive the main revision, latest build, timestamps and six sanitized checks. The service can cache project state for five seconds. |
| `POST /api/verify` | Operator only. Send JSON containing exactly `revision` with the current full 40-character commit ID and the registered Origin. HTTP 202 returns `queued` with that revision. |

A verification request is limited to 256 bytes. An invalid request returns 400, authentication or grant failures return 401 or 403, a changed branch returns 409 and an early repeat returns 429. A tool failure can produce pending checks or 503. Compare the queued SHA to a newer completed build before accepting evidence. A successful request never performs a deployment.

## Native maintenance

| Tool | HTTPS port and path | Relationship to verification |
| --- | --- | --- |
| GitLab CE | `8929/root/factory-demo` | Source of the trusted `main` revision and push hook. |
| Jenkins | `8180/job/factory-verify/` | Trusted job and archived `report.json`. |
| Nexus OSS | `8181/` | Private `factory-evidence` repository. One immutable object per commit. |
| Argo CD | `8182/` | Manual application comparison for `factory-demo`. |
| Plane | `8183/omega/` | FACT project and review item linked by the candidate commit. |
| Factory MLflow | `15000/` | Development tracking runs, Skills and traces. The Podman HTTP gateway enforces Basic authentication behind TLS. |

These links use native application credentials. Factory Access grants neither direct administrative sessions nor universal single sign-on to vendor consoles. The API uses a fixed project and job. It never accepts an arbitrary tool URL, command, job name or deployment target. Private PostgreSQL, queues, Kubernetes API and object storage have no published Podman ports.
