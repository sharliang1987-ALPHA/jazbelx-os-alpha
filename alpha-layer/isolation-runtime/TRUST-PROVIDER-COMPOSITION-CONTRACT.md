# ALPHA Runtime Trust Provider Composition Contract v1

Status: DESIGN / NOT IMPLEMENTED / EXECUTION REMAINS DISABLED

This contract defines the production composition boundary for runtime trust providers. It is hardware-neutral: it does not select TPM 2.0, a secure element, a firmware service, or a platform-specific trusted clock. A platform profile may implement the contracts only after its properties are demonstrated on the target hardware and firmware.

This document does not provision keys, enable cryptographic verification, authorize component builds, or change any fail-closed gate.

## 1. Security boundary

The production composition root is platform-owned runtime code. It must not be callable or configurable by components, build requests, environment variables, user workspaces, or untrusted IPC clients.

The composition root must construct and retain, as one coherent trust domain:

- an installation-root verifier bound to the public key authenticated by the platform image;
- a platform-owner-root pin derived only after installation-root verification;
- an Ed25519 verifier that accepts only that pinned owner-root value for owner approvals;
- a trusted clock satisfying the monotonicity and failure requirements in section 4;
- a nonce ledger backed by a rollback-resistant monotonic trust anchor;
- the persistent publisher trust store using the same authenticated state domain and anchor;
- the build-admission verifier and live-binding source, with no caller-supplied substitutions.

No provider may be selected by a component, request envelope, command-line option, environment variable, or mutable trust-store entry. Provider unavailability, identity mismatch, state corruption, timeout, rollback suspicion, or ambiguous recovery must deny the operation.

## 2. Existing Rust contracts and required semantics

The existing crate already defines the following internal boundaries in `runtime_trust.rs` and `signature.rs`:

- `InstallationManifestVerifier`: currently test-only; production implementation must verify against the installation key authenticated by the image, never a key supplied by the manifest.
- `OwnerApprovalSignatureVerifier`: unsafe contract; verification must be strict Ed25519 over the exact domain-separated bytes and the exact `PlatformOwnerRootKey`.
- `OwnerApprovalClock`: must provide authenticated Unix time and fail closed on unavailable or unacceptable backward time.
- `OwnerApprovalNonceLedger`: unsafe contract; consume-once must be atomic, durable and rollback-resistant across concurrent calls, crashes, reboot and restore.
- `MonotonicTrustAnchor`: unsafe contract in `signature.rs`; compare-and-advance must be atomic, durable and monotonic outside ordinary mutable storage.
- `PlatformOwnerApprovalVerifier` / `VerifiedOwnerApprovalVerifier`: preserve the current order: verify signature, check trusted expiry, then consume nonce. A nonce must not be consumed for an unauthenticated or expired approval.

These traits are contracts, not proof that a provider exists. Implementing an unsafe trait without evidence for every stated property is prohibited.

## 3. Monotonic trust anchor

The anchor must protect at least a monotonically increasing sequence and an authenticated digest of the complete trust state. It must provide an atomic compare-and-advance operation:

1. Read the current sequence and digest from the anchor.
2. Verify the ordinary storage snapshot against both values.
3. Prepare the next complete state and its digest.
4. Atomically advance the anchor from the exact prior pair to the next pair.
5. Commit/publish the corresponding storage transaction using a crash-recovery protocol that cannot accept an older state after a crash.

The implementation must explicitly define crash points before and after anchor advancement and storage publication. Recovery may accept only the old or new authenticated state according to a documented state machine; it must never silently roll back or guess.

A TPM NV counter alone is not automatically sufficient: the design also needs authenticated digest binding, concurrency control, capacity/endurance analysis, authorization policy, provisioning, reset/clear handling and recovery behavior. A secure element or another hardware-backed mechanism is acceptable only if it proves equivalent semantics. A file, ordinary database, software counter, in-memory state, or CI secret is not a valid anchor.

## 4. Trusted clock

A production clock provider must document:

- its root of trust and how time is authenticated;
- behavior on first boot, absent network, battery loss, firmware reset and clock rollback;
- persistence of the last accepted time or equivalent anti-rollback evidence;
- maximum tolerated drift and synchronization policy;
- behavior when sources disagree or time cannot be established.

A wall clock read from the operating system without authenticated anti-rollback properties is not sufficient for owner approvals with expiry. If trustworthy time cannot be established, verification must fail closed. The provider must not silently substitute build time, host time, or caller-supplied timestamps.

## 5. Ed25519 and installation-root provisioning

Production crypto integration must use a reviewed, pinned Ed25519 implementation with strict verification and a Cargo.lock entry. The installation public key must be supplied by the separately reviewed offline key ceremony and bound to signed release provenance. No test vector, development key, generated placeholder, environment-selected key, or private key may enter the production image or CI.

Required checks include RFC 8032 known-answer tests, malformed key/signature tests, invalid and non-canonical signature rejection as required by the chosen implementation, domain-separation tests, wrong-root tests, altered-message tests, and proof that a missing or substituted installation key prevents production composition.

## 6. Composition and lifecycle

A future platform composition root should expose a narrow constructor that either returns a fully validated trust authority or an error. It must not expose partially initialized providers. The constructor must validate provider identity, platform profile, key digest, storage namespace, anchor identity, clock policy and supported recovery mode before returning.

The returned authority remains private to the runtime trust subsystem. It must not expose raw signing keys, nonce state, anchor operations, or provider handles to components. Publisher registration and revocation remain owner-approved operations. Build admission remains a separate operation-bound contract and must compare all signed claims with independently obtained live execution bindings before signature verification or nonce consumption.

Provider replacement or firmware updates require an explicit migration protocol. No automatic fallback to a weaker provider is permitted. Failure during migration leaves the old verified state intact or denies trust operations; it must not produce a mixed trust domain.

## 7. Required evidence before production activation

For each supported hardware/firmware profile, retain reproducible evidence for:

- provider model, firmware version, configuration and threat assumptions;
- key provisioning, custody, rotation and recovery procedures;
- anchor atomicity, monotonicity, durability and rollback resistance;
- crash/power-loss injection at every state transition;
- concurrent nonce-consumption and replay tests;
- storage snapshot substitution, truncation, corruption and restore tests;
- clock rollback, reset, drift, outage and disagreement tests;
- crypto known-answer and negative tests;
- complete runtime build/test results with the production feature enabled;
- evidence that the production binary embeds the expected root digest and contains no development key;
- independent review of the provider implementation and platform integration.

Passing unit tests with in-memory mocks or a software-only anchor is necessary for contract testing but is not production evidence.

## 8. Required failure behavior

Every failure returns an error and denies the operation. No fallback to an in-memory nonce set, ordinary file counter, unauthenticated wall clock, alternate key, unsigned envelope, host execution, or permissive test implementation is allowed.

Until all providers and the composition root are implemented and validated, the existing state remains unchanged:

- cryptographic publisher verification returns `CryptographicBackendUnavailable`;
- owner-root administration is unavailable;
- ProcessSupervisor public launch APIs return `AdmissionRequired`;
- BUILD ENGINE does not execute compilers or component build code.

## 9. Implementation sequence

1. Define and review a platform profile only after target hardware and firmware capabilities are known.
2. Implement provider adapters behind the existing contracts without changing public execution gates.
3. Add isolated contract tests and hardware-backed integration tests for each provider.
4. Implement one private production composition root; reject partial or mixed provider sets.
5. Integrate the real installation root only after the offline ceremony and release provenance are complete.
6. Validate crash recovery, anti-rollback, trusted time and cryptography on the target platform.
7. Only then propose a separately reviewed change to execution admission. This document itself grants no such permission.
