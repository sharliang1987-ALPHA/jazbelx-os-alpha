# ALPHA OS — Integration Verification Contract

## Mandatory rule

No new component, model, skill, agent, service, driver, memory provider, or system capability may be integrated into the trusted ALPHA OS runtime until it has passed the ALPHA Verification Pipeline. A valid signature, a successful upstream CI run, or a successful build is necessary evidence, but none is sufficient for integration approval.

The pipeline is owned by ALPHA. External CI results are inputs to the decision, never substitutes for ALPHA's own verification engines.

## Component lifecycle

Every candidate must move through these states, with an auditable record for each transition:

1. `received`: immutable candidate artifact and source identity recorded.
2. `provenance_verified`: repository allowlist, immutable commit/tag, publisher identity, signature, manifest and all artifact hashes verified.
3. `static_verified`: file inventory, path policy, dependency declarations, permissions, secrets scan, SBOM and policy checks completed.
4. `isolated_tested`: candidate executed only inside a disposable, resource-limited sandbox with no access to production user data, credentials, Agent identity stores or host control sockets.
5. `compatibility_verified`: API/protocol compatibility, OS version, hardware/runtime requirements and dependency constraints verified against the target ALPHA release.
6. `integration_tested`: component tested against the exact ALPHA Agent, ALPHA Memory, OS services and tool/permission contracts it will interact with.
7. `recovery_verified`: failed installation, failed health check, process crash, interrupted transaction and reboot recovery exercised; previous known-good component remains recoverable.
8. `approved_for_integration`: all required gates passed and a signed ALPHA verification report is produced.
9. `integrated`: component activated by the transactional update engine and post-activation health checks pass.
10. `rejected` or `quarantined`: any mandatory gate fails, evidence is missing, or the candidate violates policy. No activation is allowed.

A candidate cannot skip a state. Re-testing a changed artifact creates a new candidate identity and invalidates prior test evidence.

## ALPHA-owned verification engines

The verification orchestrator must call explicit, versioned engine interfaces. Engines may be implemented by ALPHA Agent, but the Agent's planning/autonomy does not grant it authority to bypass a failed gate or approve its own privilege escalation.

Required engine capabilities:

- **Provenance and trust engine:** repository allowlist, release signature, immutable source commit, manifest and artifact digest validation, trusted-key rotation.
- **Static security engine:** path traversal and link checks, file type/mode limits, dependency and secret inspection, SBOM and policy evaluation.
- **Sandbox execution engine:** disposable isolated runtime, resource/time limits, restricted network and filesystem, captured logs and deterministic cleanup.
- **Compatibility engine:** OS/API/protocol versions, dependency graph, hardware profile, resource requirements and backward-compatibility checks.
- **Agent integration engine:** tests Agent APIs, tool contracts, permission broker boundaries, identity continuity, memory interfaces and service interactions.
- **Memory integrity engine:** validates schema compatibility, migrations, backup/restore and preservation of memory records, project scopes, provenance and revocation state.
- **Recovery engine:** simulates failed activation, interrupted writes, power-loss/reboot recovery, rollback and service readiness.
- **Evidence/report engine:** immutable test report containing candidate digest, source commit, engine versions, test suite IDs, results, timestamps and approval policy version.

Engines must expose machine-readable results and stable versioned contracts. A missing, crashed, timed-out or inconclusive engine is a failed gate, not a pass.

## Isolation and protection boundaries

- Candidate code is never executed in the live Agent process or with production credentials during pre-integration testing.
- Sandboxes receive only explicitly declared test fixtures and temporary credentials scoped to the test.
- Candidate bundles cannot write to user home directories, Agent data stores, conversation/task/approval databases, workspace, memory stores, credentials, trust anchors or system policy.
- No candidate may modify the verification orchestrator, trusted keys, permission broker or its own verification policy as part of the same approval transaction.
- Network access is denied by default in the sandbox and enabled only through an explicit per-test allowlist.
- Test artifacts and logs are retained separately from user data and are subject to size and retention limits.

## Approval policy

A candidate is eligible only when every mandatory engine reports `pass`, all required tests have completed, the exact artifact digest tested matches the digest proposed for integration, and the ALPHA verification report is valid.

`fail`, `blocked`, `timeout`, `error`, missing evidence or digest mismatch means rejection/quarantine. There is no best-effort integration and no automatic waiver.

Changes affecting Agent identity, permission scope, trust roots, update policy, memory security or recovery authority require a separate policy review and cannot be self-approved by the candidate or by the Agent instance being updated.

## Update engine integration

The update engine must not activate a downloaded release directly after signature and upstream CI verification. Its sequence is:

1. Discover and authenticate the release.
2. Download to quarantine/staging and verify exact bytes.
3. Submit the immutable candidate to the ALPHA Verification Pipeline.
4. Require a signed `approved_for_integration` report bound to the candidate digest.
5. Prepare a versioned installation transaction and durable recovery journal.
6. Activate atomically at an approved safe point.
7. Run post-activation health checks for Agent readiness, Memory protocol, critical services and identity/data continuity.
8. Commit the transaction only after all checks pass; otherwise roll back before exposing the candidate as active.

The verifier must run before activation. Post-activation checks are an additional safety layer, not a replacement for pre-integration testing.

## Identity and continuity invariants

Updates replace versioned component payloads only. They must preserve the existing Agent identity and autonomy contract, including:

- local Agent API identity token and conversation continuity;
- conversations, tasks, approvals and permission records;
- workspace and user projects;
- ALPHA MEMORY records, scopes, provenance and revocation state;
- user preferences and configuration;
- credentials and trusted keys, except through a separate reviewed rotation procedure.

Tests must compare protected data before and after successful update, failed update, rollback and reboot recovery. The test must prove both byte/data continuity where applicable and that the updated Agent can still access the same authorized identity and memory context. Test fixtures must be isolated from real user data.

## Current implementation status

This document defines the required contract; it does not claim that all engines or gates are implemented. The existing update engine currently verifies and stages signed component bundles only. Transactional activation, rollback, ALPHA-owned verification orchestration, complete credential/key provisioning and end-to-end identity continuity tests remain prerequisites to enabling automatic installation.

The ISO build workflow must never be triggered merely by adding or changing this contract. Any future ISO build requires a separate, explicit approval after its exact contents and tests have been presented.
