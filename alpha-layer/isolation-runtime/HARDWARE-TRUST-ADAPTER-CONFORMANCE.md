# ALPHA Hardware Trust Adapter Conformance Matrix v1

Status: TEST PLAN / NO HARDWARE PROVIDER IMPLEMENTED

This matrix is normative for any future implementation of `MonotonicTrustAnchor`, `OwnerApprovalClock`, and production Ed25519/root-bootstrap adapters. It is not a declaration that any current machine supports these capabilities.

## 1. Adapter boundary

| Adapter | Existing contract | Minimum behavior | Failure result |
|---|---|---|---|
| Monotonic trust anchor | `MonotonicTrustAnchor` | Authenticated sequence + 32-byte state digest; atomic compare-and-advance; durable monotonic state external to rollbackable storage | `Unavailable`, `Corrupt`, or `HardwareFailure`; deny |
| Trusted clock | `OwnerApprovalClock` | Authenticated time, rollback detection, documented drift and reset behavior | `ProviderUnavailable` / `Expired`; deny |
| Installation-root verifier | `InstallationManifestVerifier` (currently test-only) | Strict verification against image-authenticated installation public key | `InvalidSignature` / `ProviderUnavailable`; deny |
| Owner approval verifier | `OwnerApprovalSignatureVerifier` | Strict Ed25519 verification against the immutable `PlatformOwnerRootKey` | `InvalidSignature`; deny |
| Production composition root | Not implemented | Construct only a complete, internally consistent provider set | Initialization error; no authority returned |

## 2. Monotonic anchor test matrix

Each test must run against the actual hardware/firmware adapter, not only a mock.

| ID | Scenario | Required result |
|---|---|---|
| ANCHOR-001 | Read provisioned state | Exact authenticated sequence and digest returned |
| ANCHOR-002 | Advance from matching expected state | Exactly one durable advance |
| ANCHOR-003 | Advance with stale expected state | No state change; conflict returned |
| ANCHOR-004 | Concurrent advances with same expected state | At most one succeeds |
| ANCHOR-005 | Replay an older sequence | Rejected; sequence never decreases |
| ANCHOR-006 | Replace/truncate ordinary storage snapshot | Digest mismatch; trust load denied |
| ANCHOR-007 | Restore an older disk/VM snapshot | Detected by hardware anchor; trust load denied |
| ANCHOR-008 | Power loss before hardware advance | Old state remains authoritative |
| ANCHOR-009 | Power loss during/after hardware advance | Recovery accepts only the authenticated old/new transition defined by the implementation; no ambiguous state accepted |
| ANCHOR-010 | Hardware reset, clear, reprovision or ownership change | Detected; no silent reinitialization |
| ANCHOR-011 | Anchor unavailable or reports malformed state | Fail closed |
| ANCHOR-012 | Sequence at maximum value | Deny advance; never wrap |
| ANCHOR-013 | Digest format, size or provider identity mismatch | Reject provider/state |
| ANCHOR-014 | Repeated nonce after process restart and device reboot | Replay rejected |
| ANCHOR-015 | Storage commit failure at each transaction boundary | Recovery follows documented crash state machine; no rollback accepted |

Evidence must include power-cut/crash injection, concurrent stress, snapshot/restore tests and firmware-specific results. A software emulator may validate adapter logic but cannot establish hardware anti-rollback guarantees.

## 3. Trusted clock test matrix

| ID | Scenario | Required result |
|---|---|---|
| CLOCK-001 | Valid authenticated time | Return trusted Unix seconds |
| CLOCK-002 | Time source unavailable | Deny |
| CLOCK-003 | Time moves backwards | Deny and record integrity fault |
| CLOCK-004 | RTC battery loss / firmware reset | Deny until authenticated recovery |
| CLOCK-005 | Network unavailable at boot | Follow documented trusted holdover policy or deny |
| CLOCK-006 | Sources disagree beyond policy | Deny |
| CLOCK-007 | Drift exceeds allowed bound | Deny or require authenticated resynchronization |
| CLOCK-008 | Expiry boundary | Reject when `now >= expires_at` |
| CLOCK-009 | Zero or invalid time | Deny |
| CLOCK-010 | Caller supplies timestamp | Ignore/reject; caller data is never trusted time |

The adapter must state its trust source, holdover bound, synchronization method, rollback detection, reset behavior and threat model. An ordinary OS wall-clock read is not sufficient by itself.

## 4. Cryptographic and root-bootstrap test matrix

| ID | Scenario | Required result |
|---|---|---|
| CRYPTO-001 | RFC 8032 known-answer vector | Pass |
| CRYPTO-002 | Modified message | Reject |
| CRYPTO-003 | Modified signature | Reject |
| CRYPTO-004 | Wrong public key | Reject |
| CRYPTO-005 | Malformed/truncated key or signature | Reject without panic |
| CRYPTO-006 | Non-canonical or invalid point/scalar inputs | Reject according to reviewed strict implementation |
| CRYPTO-007 | Wrong domain separator | Reject |
| CRYPTO-008 | Manifest carries a substituted owner key | Reject unless signed by image-pinned installation root |
| CRYPTO-009 | Installation key absent or digest mismatch | Production composition fails |
| CRYPTO-010 | Test-only bootstrap path in production build | Compile-time/static guard fails |
| CRYPTO-011 | Publisher key revoked | Artifact verification rejects |
| CRYPTO-012 | Backend unavailable | Return unavailable; never mint verification evidence |

## 5. Composition and lifecycle tests

| ID | Scenario | Required result |
|---|---|---|
| COMPOSE-001 | All providers valid and mutually bound | Private authority may be constructed |
| COMPOSE-002 | Any provider missing | No authority returned |
| COMPOSE-003 | Provider identity/profile mismatch | No authority returned |
| COMPOSE-004 | Development/test provider in production profile | Build or startup rejected |
| COMPOSE-005 | Provider changes after initialization | No implicit hot-swap or fallback |
| COMPOSE-006 | Partial provisioning or interrupted migration | No mixed trust domain; deny until authenticated recovery |
| COMPOSE-007 | Component attempts to access provider handles | Access denied by module/API boundary |
| COMPOSE-008 | Build admission claim differs from live binding | Reject before signature or nonce provider is called |
| COMPOSE-009 | Valid admission but isolation evidence absent | Build remains blocked |
| COMPOSE-010 | Runtime trust subsystem restarts | Revalidate anchored state before operations |

## 6. Hardware profile evidence record

Before selecting a hardware adapter, record:

- exact system board/device model and revision;
- CPU, firmware/UEFI version, TPM/secure-element model and firmware revision where applicable;
- ownership, provisioning, authorization and physical-presence requirements;
- available monotonic NV/counter primitives, write endurance, capacity and reset semantics;
- authenticated storage/digest binding and concurrency semantics;
- firmware update, clear, recovery and replacement behavior;
- clock source, authentication, drift, holdover and rollback properties;
- supported OS interfaces and kernel/driver requirements;
- vendor documentation plus reproducible target-hardware test results;
- known limitations and residual risks.

Do not infer TPM 2.0 availability from CPU generation or motherboard age. Detect and validate the actual device and firmware.

## 7. Release gate

The adapter is not production-ready until every applicable test has evidence, the unsafe-trait safety obligations have been independently reviewed, and the production composition root is tested on the target platform.

Until then:
- no production provider is registered;
- no root key is fabricated;
- no build execution is authorized;
- the ProcessSupervisor remains fail-closed;
- CI mock tests are reported only as contract tests, never as hardware security evidence.
