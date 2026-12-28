# Factory deployment and access

Start with [Podman](../deploy/README.md) or [Kubernetes](../deploy/k8s/README.md). Both use private Factory tracking, databases, artifacts, job history and work items. A standalone installation needs neither Stack nor a running Identity realm. Connecting Identity adds a separate project interface for viewers and verification operators.

## External tool URLs

Follow the [LAN and VPN steps](../deploy/README.md#lan-and-vpn-access). Use the common DNS name from the host's certificate for `PUBLIC_HOST`, the HTTPS scheme for links, and `127.0.0.1` for the private `BIND_HOST`. Back up `.env` privately before changing an installation. Limit all six native [maintenance endpoints](ENDPOINTS.md) to trusted clients.

From a recursive Platform checkout, run the following at the parent root after Factory starts. The Linux Podman helper defaults to `/etc/ssl/certs/<fqdn>.crt` and `.key`. Use `TLS_CERT_FILE` and `TLS_KEY_FILE` for alternate absolute paths. The certificate chain and matching key stay outside images and mount read-only into the TLS container.

```sh
export TLS_HOST=factory.example.org
python3 -B deploy/tls/manage.py build
python3 -B deploy/tls/manage.py preview --project factory --host "$TLS_HOST"
python3 -B deploy/tls/manage.py up --project factory --host "$TLS_HOST"
python3 -B deploy/tls/manage.py verify --project factory --host "$TLS_HOST"
```

Preview tests temporary loopback listeners. The gateway publishes on each active global IPv4 address by default. Pass `--bind` for each selected LAN or VPN address if a narrower scope is required. After renewal use `preview`, `reload` and `verify` with matching settings. Check the actual Plane login redirect, GitLab links and authenticated MLflow client. The Identity edge has its own `make tls-reload`.

## Connect Identity on Podman

Use the default Linux Podman deployment and its private `.env`. Start the sibling `omega-identity` deployment first, with the same public DNS name. Run the following from `omega-factory` after `make dev` or `make up` succeeds.

```sh
(cd ../omega-identity && python3 -B -m deploy.connect factory)
make access-up
make verify
```

The installer writes `~/.config/omega-factory/identity.json` privately and refuses an unexpected issuer. It selects `omega-identity_apps` in development and `omega-identity-production_apps` in production. Regenerate old connection files for the intended profile. Do not reuse the test database or issuer settings for production. `make up` recognizes the connection on subsequent starts.

[Factory Access](../deploy/identity/) joins the Factory and Identity application networks. Its restricted service credentials and introspection secret arrive through a runtime Podman secret. It has no host port. Open `https://<certificate-host>:8445/` through the Identity edge. Sign in, verify email and enroll an authenticator. Grant the minimum role to the user's realm UUID from the Identity project. Stack grants do not confer Factory access.

| Grant | Allowed work |
| --- | --- |
| No Factory role | View account information and request access through an operator. |
| `factory-viewer` | Read the six candidate checks for the managed demo project. |
| `factory-operator` | Read the checks and request `factory-verify` for the current main revision. |

The interface uses read-only evidence access and a scoped Jenkins trigger. The Plane reader is a guest. **Guest visibility applies to all guests added to the FACT project.** Review membership and keep the project synthetic. Each native administration UI retains its own login. Neither Factory role authorizes release approval, merging, automatic Argo CD sync or tool administration.

## Stop, restore and validate

Stop the parent Factory TLS gateway, then use `make stop` without deleting volumes. `make access-stop` removes only the optional access container and runtime secret. Keep the connection file and service credentials private. To run permanently without Identity, secure the file outside the active path before restarting the project. Review existing service accounts and guest access when retiring the integration.

Restore the [matched state and credential set](../deploy/README.md#recovery-and-upgrades) on the original engine, run `make up`, bring back TLS and follow the [test plan](TESTING_PLAN.md). For clusters the [Kubernetes guide](../deploy/k8s/README.md#optional-tls-listeners) explains client labels and the separate gateway and authentication requirements.
