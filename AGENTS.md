# Factory deployment conventions

Keep the six tool services on the private container network. Use the Factory gateway for native maintenance and API access. In an external TLS deployment bind that gateway on `127.0.0.1` and publish HTTPS through the Platform TLS container. Use the public FQDN for redirects, callbacks, browser origins and links. Preserve internal job URLs and independent Factory MLflow, database and registry volumes.

Mount the host-specific external `TLS_CERT_FILE` and `TLS_KEY_FILE` read-only at the TLS proxy, or use a mounted TLS Secret in Kubernetes. Never include them in application images, job inputs, browser bundles or reports. Extend the shared TLS catalog and Kubernetes service mapping for any new protocol. Validate both encrypted browser access and private machine access after renewal and restart.

Do not promote every SSO user to a tool administrator. Scope integrations to the required operations, authorize them on the server and retain the Keycloak UUID for attribution. Verify that a viewer cannot start a build, change evidence or release. Run `make verify` and `make verify-agents` against the intended engine after changes to a live installation.

Confirm that a completed build matches the requested commit. Keep broad namespace grants off optional TLS gateway pods. Build public image inputs with explicit permissions so a restrictive checkout still works for non-root users. Keep secret files private. Check the [atlas](docs/CODE_ATLAS.md) and [test plan](docs/TESTING_PLAN.md) when changing a workflow.
