# Omega Factory Implementation Plan

> Use Superpowers executing-plans or subagent-driven-development. Preserve independent human review for release actions.

**Goal** · Let agents prepare changes and operators prove exactly what a human authorized.

**Architecture** · Development profiles and review workers share versioned configuration. A separate release identity checks artifact provenance and human approval. Tracker, memory and delivery adapters fail independently.

**Tech stack** · Devcontainers, AGENTS.md, skills, MCP, HLM, Gortex and the Core Notifications Hub. Evaluate GitHub or GitLab, Jenkins, Sonatype Nexus OSS and Argo CD for the release path.

**Spec** · [Factory requirements](../../../SPEC.md).

## Global constraints

Agents may submit proposals and open pull requests. Humans merge and deploy. No private case evidence in engineering memory, test artifacts or notifications. The steps below define planned artifacts and controls, not currently configured branch protections.

## Review focus

Test untrusted PRs, altered artifacts after approval, missing HLM project context, delivery retries and a failed promotion that leaves different environments on different versions.

## 1. Reproducible development · FAC-1, FAC-4

- [ ] Add `.devcontainer/devcontainer.json`, `profiles/tools.json` and `tests/profiles/`. Define versioned optional profiles for VS Code, Codex, Copilot, OpenCode, Pi and oh-my-pi. Test a clean launch with no personal credentials, then enable each profile and verify its advertised tools, model settings and repository guidance.
- [ ] Add `adapters/memory/` and `tests/memory/`. Stub HLM project, global and dual scopes. Verify an absent project, forbidden input or disabled redaction cannot cause a global write. Test a sanitized decision with source reference and revocation. Read Gortex context under its active project scope. Disable both adapters and prove ordinary review still works.
- [ ] Record approved audiences and expiry in `policies/knowledge.yaml` before sharing via a team, division or enterprise Lakebase. Exercise denial across teams and remove expired material from retrieval. Commit profiles and sanitized tests independently of any private project.

## 2. Review and release controls · FAC-2, FAC-3

- [ ] Create `policies/actors.yaml` and `tests/permissions/`. Give read-only workers reporting rights and proposing workers branch and PR rights. Simulate an automated merge, a release invocation from an untrusted PR and an agent attempting to approve its own digest. All must fail server-side.
- [ ] Implement `pipelines/review/` with lint, tests, dependency and secret checks, SAST, configuration review and DAST against a disposable authorized test fixture. A synthetic finding must block promotion and produce a redacted Hub event. Never expose publishing credentials in PR jobs.
- [ ] Add `contracts/release.schema.json` and `pipelines/promotion/`. Bind commit, digest, test evidence, reviewer, environment and expiry. Enforce human merge and a separate human deployment action, including rollback. Reject a different digest or target and replayed approvals. Validate that a GitOps controller cannot promote an unapproved revision.

## 3. Delivery and audit · FAC-3, FAC-5

- [ ] Compare Plane, OpenProject and Odoo in `adapters/tracker/decision.md` using issue linkage, access control, webhook replay, hosting and operating cost. Build one adapter against recorded events. Do not assume all three are required.
- [ ] Add `tests/delivery/` for a webhook outage after a successful release. Retry the notification by stable event ID and confirm no additional deploy. Display actual per-environment state after a partial rollout.
- [ ] Introduce `make test-policy` for the authorization matrix and `make test-delivery` for simulated provider outages. Attach results and an example sanitized release record. Have a human operator rehearse recovery with agent credentials revoked.
