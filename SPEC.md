---
id: SPEC-omega-factory
companions: []
sources: []
---

# Omega Factory specification

## Why

Development teams need repeatable environments and traceable changes across independently released repositories. Engineering agents may investigate a problem, propose a fix and open a pull request. Humans retain control over merging and deploying.

## Capabilities

| ID | Intent | Success |
|---|---|---|
| FAC-1 | Reproduce a contributor environment. | A clean devcontainer loads versioned AGENTS.md guidance, skills, MCP configuration and model profiles for the selected editor and agent. No personal token or machine-specific credential appears in the image or logs. |
| FAC-2 | Review changes with bounded authority. | Read-only agents report findings through the Hub. A proposing agent can create a branch and PR. Neither identity can merge, approve its own work, alter deployment policy or trigger a release using a privileged workflow. |
| FAC-3 | Verify artifacts before installation. | A PR links test results, SAST, DAST in a disposable test environment, secret checks and configuration review to the exact revision. A changed digest invalidates approval. An operator can trace the deployed artifact to the human release decision and previous digest. |
| FAC-4 | Recall engineering knowledge safely. | A permitted contributor can retrieve a sanitized project decision with its source. A missing project, denied target, disabled redaction or unavailable memory service cannot silently send data to global memory. Development remains possible without HLM. |
| FAC-5 | Follow work across the lifecycle. | The selected work tracker links issue, proposed change, review evidence, human approval, deployment and rollback. A delivery failure is retried without repeating the release. |

## Constraints

Use the parent [release and access rules](https://github.com/calvinvette/omega-platform/blob/main/docs/specs/spec-omega-platform/SPEC.md). Human merge and deployment approvals are separate checks. Reauthorize the exact target environment and artifact. Use scoped, short-lived identities and separate untrusted pull request builds from privileged jobs.

Hindsight Local Memory and Gortex remain independent integrations. Keep case content, private prompts, data exports and credentials outside shared engineering memory. Team, division and enterprise sharing require explicit audience, provenance, retention and revocation rules. Local global scope cannot stand in for those controls.

## Non-goals

No autonomous merge, deployment or rollback, no dependency on private legal repositories and no requirement that HLM users adopt Omega.

## Success signal

Demonstrate a synthetic failed build through a proposed PR, independent checks, human merge and separate human-authorized deployment. Reject a replayed approval against a new digest. Revoke the agent token and show that a human can still recover the last approved release.

## Development installation

The [Podman](deploy/README.md) and [Kubernetes](deploy/k8s/README.md) deployments implement a development subset of FAC-2 through FAC-5. A private GitLab CE project has separate repository readers for Jenkins and Argo CD. A push to `main` identifies one commit. Jenkins reads a ConfigMap as data, compares the branch head, records the digest in Nexus Repository OSS Core and Factory MLflow, and creates a review item in Plane Community. Replaying the same event reuses matching evidence. A mismatch must fail. Argo CD can sync ConfigMaps into the demo namespace only, under manual control. No workflow promotes a candidate or grants a merge approval.

Factory and `omega-stack` have independent MLflow 3.19 installations, PostgreSQL credentials, artifacts, Skill registries, traces and agent memory. Factory never discovers or falls back to the production-side tracking service. Each environment supports the [same application adapter](deploy/agents/README.md) for redacted tool spans, scoped thread checkpoints and consent-based facts with expiry and deletion. A missing database is an error. Integration with Gortex synchronization and Hindsight Local Memory remains open.

## Open details

Implement the untrusted change checks, human approval binding, notification delivery and rollback rehearsal in the [plan](docs/superpowers/plans/2026-12-20-omega-factory.md). Decide enterprise engineering-memory retention before enabling broader sharing. Review the maintenance risk of Nexus OSS Core before widening access.
