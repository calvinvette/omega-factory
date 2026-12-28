# Kubernetes installation

Factory runs the same development workflow on Kubernetes using native Deployments, a migration Job, ClusterIP Services, PVCs, RBAC and NetworkPolicies. [The renderer](render.py) uses the pinned images, commands and environment from [Compose](../../compose.yml) and the rollout stages, ports, storage and resource requests in [settings.yaml](settings.yaml). The cluster API replaces the Podman K3s service. Factory has its own PostgreSQL databases, MLflow server, artifacts, Plane data and agent memory. No Stack address, credentials or running Stack services are required.

This is a single-replica integration environment. GitLab uses its Omnibus image and embedded data services. Keep untrusted workloads and production credentials out of these namespaces. The [Podman guide](../README.md) covers product versions, trust boundaries, the GitLab event path and the Nexus OSS maintenance limitation.

## Prerequisites

- A dedicated Kubernetes context and access to create namespaces, manage the listed resources, bind the Argo permissions, port-forward and execute the bootstrap commands. Keep normal users and build jobs away from administrator credentials.
- Cluster DNS under `cluster.local`, CoreDNS pods labeled `k8s-app=kube-dns` in `kube-system`, a CNI enforcing NetworkPolicy and a default storage class supporting `ReadWriteOnce`. For a different DNS setup adapt the DNS egress policy and service origin before applying. Set `STORAGE_CLASS` to select a named provisioner.
- Capacity for the [requests and claims](settings.yaml), startup migrations and GitLab Rails. Jenkins and Nexus volumes must support `fsGroup`. Allow GitLab's normal image permissions. Check admission policy before choosing a target cluster.
- The host tools in the [Podman guide](../README.md) plus `kubectl` for installation. Make the release registry accessible to cluster nodes. Use your registry's normal node credentials or preconfigured pull access. Build for the target CPU architecture.
- Compatible [Argo CD CRDs](https://argo-cd.readthedocs.io/en/stable/operator-manual/installation/). The installer can create them from the pinned manifest with `INSTALL_CRDS=1` only if all three are absent. It refuses a partial set and never upgrades or deletes shared CRDs. Review compatibility before sharing a cluster with another Argo installation.

## Render and check

Run at the repository root. Substitute a registry you control and an immutable release tag. No credentials or Kubernetes context are needed to render. The first use downloads the Argo manifest into the operator's cache and verifies its SHA-256 digest. These commands leave the target cluster untouched.

```sh
make install
make quality
export IMAGE_REGISTRY=registry.example.com/engineering
export IMAGE_TAG=factory-r1
export NAMESPACE=omega-factory
export PORT_OFFSET=10000
make render > /tmp/omega-factory.yaml
kubeconform -strict -summary -kubernetes-version 1.34.0 /tmp/omega-factory.yaml
make docker-build
make test-api
```

`make test-api` starts a disposable API in the selected container engine, creates the CRDs and support resources there with random test credentials, tests server admission of the workloads and verifies allowed and denied controller actions. It removes the container afterward. This check has no worker node. Exercise the actual rollout on a worker cluster before adopting a new release.

## Install with operator approval

`make deploy-image` publishes Jenkins and Nexus images to the supplied registry. The remaining workloads use pinned upstream images. `make deploy` requires a specific context and a release tag. It refuses unmanaged existing namespaces. The default namespaces are `omega-factory`, `omega-factory-argocd` and `omega-factory-demo`.

```sh
export KUBE_CONTEXT=your-factory-cluster
make deploy-image
make deploy
make verify-cluster
make verify-cluster-agents
make forward
```

On a new cluster where the operator has authorized installing the CRDs, use `make deploy INSTALL_CRDS=1` for the first deployment. Raw `kubectl apply` of the rendered file alone is incomplete. The installer also provisions credentials, waits for dependencies, runs the migration and initializes the service connections.

The installer creates a mode `0600` file under `${XDG_CONFIG_HOME:-$HOME/.config}/omega-factory/<context-hash>/<namespace>.env`, independent of the Podman credentials. It prints the path. Retain it securely. Use the same context name during updates. The installer refuses to invent replacement credentials if managed namespaces already exist. Service-specific Secrets are supplied through stdin. Only the workloads that need an individual key receive a reference. The `agent-client` Secret contains a database URI for trusted application runtimes. Keep Secret read access restricted and enable [encryption at rest](https://kubernetes.io/docs/concepts/configuration/secret/).

The API server and controller use projected [service account tokens](https://kubernetes.io/docs/concepts/security/service-accounts/). Other Factory workloads disable automatic token mounting. The Argo controller can discover namespaces and change only demo ConfigMaps outside its own namespace. A [NetworkPolicy](https://kubernetes.io/docs/concepts/services-networking/network-policies/) limits Factory traffic to its own namespace, DNS and the Argo repo server's GitLab connection. Argo CD needs access to the Kubernetes API. There is no public Ingress or LoadBalancer.

## Optional TLS listeners

The parent `deploy/tls/kubernetes.py` renderer accepts private services and a TLS Secret in one namespace. Render Argo CD separately in its own namespace. Select only the necessary ports. The Factory and Argo namespaces deny ingress by default and permit same-namespace traffic to pods labeled `app.kubernetes.io/part-of=omega-factory`. Keep that label off the optional TLS gateway. Its ingress policy grants access to local pods labeled `omega-tls-client=factory`. Review other matching policies because their grants combine. Test trusted and untrusted clients with the actual CNI.

The gateway terminates TLS. It does not supply Factory Access or native authentication. Protect direct MLflow and administrative endpoints separately. See [deployment](../../docs/DEPLOYMENT.md) for the Podman SSO integration and scope.

## Access and maintenance

The installer opens temporary forwards for provisioning. `make forward` holds the six operator ports open until interrupted. The default offset avoids the local Podman ports. With the defaults, open GitLab at `127.0.0.1:18929`, Jenkins at `18180`, Nexus at `18181`, Argo CD at `18182`, Plane at `18183` and MLflow at `25000`, all over loopback HTTP. The application accounts match the [quick start](../../README.md) with one exception. The MLflow forward goes straight to the internal service and has no HTTP login. Keep forwards on loopback. The Podman gateway, `MLFLOW_UI_PASSWORD` and LAN settings apply only to the Podman installation. Stop existing forwards before deploying or running `make verify-cluster`.

`make verify-cluster` compares the actual candidate across all six services. `make verify-cluster-agents` creates a temporary Job for the Skill, tool trace and agent memory checks. `OutOfSync` is expected until a human authorizes a demo sync. A green CI run does not perform that sync.

Check progress using `kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get pods,jobs,pvc` and inspect the matching Argo namespace for controller errors. Review private service logs locally. Back up the credential file, databases, volumes, GitLab keys and Argo configuration before changing versions. Preserve the namespace and storage settings for updates. Use a fresh image tag, review `make render`, run `make deploy` and verify again. Restore data and matching images together if a migration must be reversed. Namespace deletion can destroy volumes.
