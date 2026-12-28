SHELL := /bin/bash
.DEFAULT_GOAL := help
PY = $(if $(wildcard .venv/bin/python),.venv/bin/python,python3) -B
CONFIG = $(PY) scripts/config-manager
LOCAL = $(PY) -m deploy.local
CONTAINER_ENGINE ?= podman
IMAGE_REGISTRY ?= registry.example.org/omega
IMAGE_TAG ?= dev
NAMESPACE ?= omega-factory
PORT_OFFSET ?= 10000
export CONTAINER_ENGINE IMAGE_REGISTRY IMAGE_TAG NAMESPACE PORT_OFFSET KUBE_CONTEXT STORAGE_CLASS INSTALL_CRDS
KUBE_ARGS = --namespace "$$NAMESPACE" --registry "$$IMAGE_REGISTRY" --tag "$$IMAGE_TAG" --offset "$$PORT_OFFSET" $${STORAGE_CLASS:+--storage-class="$$STORAGE_CLASS"}
CLUSTER = $(PY) -m deploy.k8s.cluster --context "$$KUBE_CONTEXT" $(KUBE_ARGS)

.PHONY: help install configure-init configure-setup configure-setup-ci configure-status configure-update config \
        dev up down ps logs stop docker-build docker-run docker-tag docker-push docker-build-push deploy-image \
        bootstrap verify verify-agents test test-native test-api lint type-check quality render deploy forward \
        verify-cluster verify-cluster-agents

help: ## List the operator commands
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "%-24s %s\n", $$1, $$2}' $(MAKEFILE_LIST)
install: ## Prepare the Python 3.12 tooling in .venv with uv
	uv venv --allow-existing --python 3.12 .venv
	uv pip install --python .venv/bin/python -r requirements-dev.txt
configure-init configure-setup-ci: configure-setup
configure-setup: ## Create missing private settings without replacing existing credentials
	@$(CONFIG) setup
configure-status: ## Validate the private configuration without printing credentials
	@$(CONFIG) status
configure-update: ## Set one public setting with KEY and VALUE
	@$(CONFIG) update --key "$$KEY" --value "$$VALUE"
config: configure-status ## Check Compose interpolation without printing secrets
	@$(LOCAL) config
dev: ## Configure, build, start, provision and verify the Podman installation
	@$(LOCAL) dev
up: configure-status ## Start and reconcile using already built images
	@$(LOCAL) up
docker-run: up
docker-build: configure-setup ## Build the gateway, Nexus, Jenkins and private Kubernetes API images
	@$(LOCAL) build
bootstrap: ## Reconcile credentials and demo connections on running services
	@$(LOCAL) bootstrap
verify: ## Compare the main revision, report, artifact, MLflow run, Plane item and Argo application
	@$(LOCAL) verify
.PHONY: access-up access-stop
access-up: ## Build and connect the Factory verification UI to Omega Identity
	$(PY) -B -m deploy.identity.manage up
access-stop: ## Stop the optional verification UI and remove its runtime secret
	$(PY) -B -m deploy.identity.manage stop

verify-agents: ## Verify the Skill registry, nested redacted traces and scoped memory
	@$(LOCAL) verify-agents
ps: ## Inspect services, including the completed migration
	@$(LOCAL) ps -a
logs: ## Show the last 80 lines for SERVICE
	@test -n "$$SERVICE" && $(LOCAL) logs --tail 80 "$$SERVICE"
stop: ## Stop Factory while keeping the containers and data
	@$(LOCAL) stop -t 90
down: ## Remove Factory containers and network, preserving volumes
	@$(LOCAL) down -t 90

test: ## Run offline tests and the shared agent adapter suite
	$(PY) -m unittest discover -s tests -v
	$(PY) -m unittest discover -s deploy/agents -v
test-native: ## Test Podman gateway access, health timers and a disposable PostgreSQL restore
	FACTORY_TEST_NATIVE=1 $(PY) -m unittest discover -s tests -p test_local.py -v
	FACTORY_TEST_NATIVE=1 $(PY) -m unittest discover -s tests -p test_memory.py -v
test-api: ## Check manifests, secrets and RBAC in a temporary K3s API after docker-build
	FACTORY_TEST_API=1 $(PY) -m unittest discover -s tests -p test_cluster_api.py -v
lint: ## Check Python and shell syntax and names
	.venv/bin/ruff check --isolated --select E9,F deploy tests scripts/config-manager
	bash -n deploy/kube/start.sh
type-check: ## Check the Python operator, rendering, agent and evidence code
	$(PY) -m mypy --cache-dir .venv/.mypy_cache --explicit-package-bases --ignore-missing-imports --check-untyped-defs \
		deploy/{local,config,bootstrap,memory,argo}.py deploy/jenkins/build.py deploy/k8s/*.py deploy/agents/omega_agent.py deploy/identity/*.py
quality: lint type-check test ## Run the offline quality checks

render: ## Emit native Kubernetes YAML with Secret references only
	@$(PY) -m deploy.k8s.render $(KUBE_ARGS)
docker-tag: configure-status ## Tag the two custom Kubernetes images
	@set -e; test -n "$$IMAGE_REGISTRY" && test "$$IMAGE_REGISTRY" != registry.example.org/omega && test "$$IMAGE_TAG" != dev && test "$$IMAGE_TAG" != latest || { echo 'Supply IMAGE_REGISTRY and a release IMAGE_TAG'; exit 1; }; \
	for name in jenkins nexus; do $(LOCAL) engine tag "localhost/omega-factory-$$name:local" "$$IMAGE_REGISTRY/omega-factory-$$name:$$IMAGE_TAG"; done
docker-push: docker-tag ## Push tagged images to the specified registry
	@set -e; for name in jenkins nexus; do $(LOCAL) engine push "$$IMAGE_REGISTRY/omega-factory-$$name:$$IMAGE_TAG"; done
docker-build-push deploy-image: docker-build ## Build, tag and publish release images
	@$(MAKE) docker-push
deploy: ## Install in an explicit KUBE_CONTEXT using published images
	@$(CLUSTER) deploy $$(test "$$INSTALL_CRDS" != 1 || echo --install-crds)
forward: ## Keep cluster UIs on loopback until interrupted
	@$(CLUSTER) forward
verify-cluster: ## Check the installed cluster workflow over temporary forwards
	@$(CLUSTER) verify
verify-cluster-agents: ## Run the Skill, trace and memory probe as a cluster Job
	@$(CLUSTER) verify-agents
