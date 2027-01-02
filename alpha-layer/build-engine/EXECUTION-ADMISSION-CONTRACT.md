# Execution Admission Contract v1

**Status: contract only — no admission issuer, verifier, or build execution is enabled.**

## Purpose and trust boundary

An execution admission is a short-lived, signed authorization for exactly one immutable build request under one exact runtime, toolchain, resource profile, workspace, and artifact policy. It is distinct from Isolation Runtime preflight evidence.

- A preflight result is diagnostic evidence. Its `execution_permitted` field is never an authorization token.
- A component, build request, planner, worker, toolchain, or runtime process cannot issue or self-approve an admission.
- Only the Guardian-controlled policy authority may issue one, after verifying the request and independently established isolation evidence.
- BUILD ENGINE must fail closed if the admission is absent, malformed, expired, replayed, incorrectly signed, or mismatched in any bound field.
- Schema validation is not signature verification and never grants authority.

## Canonical signed envelope

The machine-readable structural contract is `execution-admission-v1.schema.json`.

The signature covers every envelope field except `signature_base64`. Canonical bytes are UTF-8 JSON with lexicographically sorted object keys, compact separators (`,` and `:`), no insignificant whitespace, and no trailing newline. The signature message is:

```text
JAZBELX-ALPHA-BUILD-EXECUTION-ADMISSION-V1\0
|| canonical_envelope_without_signature
```

The authority is pinned by Guardian's trusted root/key configuration. The algorithm is Ed25519 only. The verifier must reject duplicate JSON keys, unknown/missing fields, non-canonical encodings, invalid signatures, untrusted/revoked keys, and invalid key identity. Do not add a parallel trust store or cryptographic implementation: integrate with the existing ALPHA runtime trust-anchor and signature-verification infrastructure after its production verifier is explicitly activated and provisioned.

**Current implementation boundary discovered in the repository:** `isolation-runtime/src/signature.rs` has a publisher trust store and monotonic-anchor persistence contract, but `verify_component_signature` explicitly returns `CryptographicBackendUnavailable`; it does not perform Ed25519 verification. `component-sdk/alpha_component_approval.py` performs a separate component-install approval check through the system OpenSSL executable, uses a different signed domain/envelope, and explicitly reports `nonce_consumed: false`. Neither implementation is currently a production BUILD admission verifier. The admission verifier must therefore be a deliberate extension of the existing trust architecture, not a direct call to either current verifier and not an implicit reuse of component-install approval.

## Mandatory bindings

An admission binds all of the following:

1. Exact build request digest, including component identity, source digest, toolchain declaration, output destination policy, and requested capabilities.
2. Guardian policy revision and issuing authority/key identity.
3. Exact Isolation Runtime binary digest, protocol version, isolation profile, and digest of the independently collected isolation evidence.
4. Exact toolchain name/version/target and compiler, sysroot, and archive digests.
5. Bounded CPU, memory, PID, wall-clock, and workspace quotas.
6. Unique workspace identity and source digest.
7. Network disabled and egress profile `none` for v1.
8. Explicit capability set and strict artifact output policy.

Any mismatch between the live execution request and the signed envelope invalidates admission. The runtime must re-check the runtime and toolchain identities at the execution boundary; a prior preflight cannot substitute for enforcement.

## Freshness and replay prevention

- `issued_at` and `expires_at` are integer Unix seconds; the implementation must enforce a maximum validity window of five minutes and reject future-issued or expired records.
- `nonce` is 32 random bytes represented as 64 lowercase hexadecimal characters.
- Guardian's durable, rollback-resistant nonce ledger must atomically consume the nonce exactly once before execution begins.
- Duplicate admission IDs/nonces, stale policy revisions, clock uncertainty, unavailable durable state, or rollback detection all deny execution.
- Admission consumption must be transactionally recorded before a child process can be started. Recovery must never turn an uncertain transaction into permission to execute.

## Issuance prerequisites

Guardian may issue an admission only when all are true:

- The exact request is statically valid and its digest has been recomputed.
- The selected toolchain is independently trusted and its compiler/sysroot/archive digests have been reverified.
- The runtime executable identity is pinned and the runtime is the expected build.
- The requested isolation profile has been enforced, not merely detected: user, mount, PID and network namespaces; cgroups v2 CPU/memory/PID limits; seccomp; `no_new_privs`; capability dropping; private workspace; and bounded artifact collection.
- Kernel-level negative tests and failure/recovery tests for that profile have passed on the target Linux kernel.
- Guardian policy approves the exact capabilities, resource limits, workspace and artifact destinations.

If any prerequisite is unknown or unavailable, no admission is issued.

## Execution sequence

1. BUILD ENGINE prepares a deterministic request; it does not execute it.
2. Guardian validates the request, obtains runtime evidence, and evaluates policy.
3. Guardian signs a one-use admission envelope.
4. BUILD ENGINE validates the schema, canonical form, signature, trust chain, freshness, nonce and every binding.
5. The runtime atomically consumes/records the admission and creates the constrained execution boundary.
6. The build runs only inside that boundary. Artifact collection validates allowed relative paths, file types, count, total bytes and digests.
7. A durable receipt records admission ID, request digest, runtime/toolchain identities, policy revision, resource outcome, artifact digests and terminal status.

A crash, timeout, signal, partial setup, evidence gap, or ambiguous state denies execution and enters recovery. No host fallback is permitted.

## Explicitly out of scope for this contract-only milestone

This document and schema do not implement:
- Ed25519 signing or verification;
- nonce storage/consumption;
- policy evaluation or Guardian issuance;
- namespace/cgroup/seccomp enforcement;
- build execution, artifact publication, or recovery.

Until those mechanisms exist and pass adversarial tests, BUILD ENGINE remains non-executing.
