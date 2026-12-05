# Refresh idempotency and replay policy

**Status:** isolated SQLite prototype implemented; HTTP integration, production key custody and deployment are not implemented.  
**Applies to:** `POST /v1/sessions/refresh` and the future HTTP adapter for `SessionRefreshService`.

## Problem

Refresh rotation is atomic. A second presentation of an already-consumed token is treated as token theft and revokes its family. A legitimate client retry after a lost response must be distinguished from a replay using a different idempotency key.

## Required behavior

1. The client generates a cryptographically random idempotency key (at least 128 bits) per logical refresh attempt and reuses that exact key only when retrying that attempt.
2. The prototype scopes the key to actor, session and operation using a SHA-256 key hash. Its request fingerprint binds the presented refresh-token hash, device identity and operation. The raw idempotency key is not persisted.
3. Same key + same fingerprint within the 45-second prototype retention window returns the original logical response without rotating again.
4. Same key + different fingerprint returns `IdempotencyConflict` at the service layer. The future HTTP adapter must map this to `409 Conflict` without disclosing which field differed.
5. A different key presenting a consumed refresh token remains a reuse event and revokes the token family.
6. A request that never committed has no successful result to replay; transaction rollback must leave the original refresh token usable.
7. Concurrent requests with the same key serialize to one rotation and one replayable result through SQLite `BEGIN IMMEDIATE`.
8. Expired idempotency records are removed on access; a consumed token then follows normal strict-reuse policy.
9. Responses containing access/refresh tokens are encrypted with AES-256-GCM before persistence. AAD binds the record, actor, session, device, family, operation, key hash and request fingerprint. If the protector is unavailable or authentication fails, the operation fails closed.
10. Idempotency keys, raw refresh tokens, access tokens and response bodies must never appear in logs, traces or audit payloads. Persist hashes/fingerprints and encrypted response material only.

## Transaction boundary

The idempotency record, refresh-token consumption, replacement refresh-token hash, audit event and encrypted replay response commit in one SQLite transaction. The operation uses a local injected AEAD protector; no external network call belongs inside the transaction.

## Implemented prototype tests

- same key and same request: one rotation and logical response replay;
- same key with a different valid refresh token in the same session: conflict and no session revocation;
- distinct keys with the same consumed token: family revocation;
- same-key concurrent requests: one rotation and identical tokens;
- replay after record expiry: strict reuse policy;
- ciphertext tampering: fail closed;
- device revocation before replay: reject;
- missing protector: fail closed.

## Still required before HTTP integration or production

- distinct-key concurrent race test;
- issuer, encryption and database failure rollback tests followed by successful retry;
- wrong/retired AEAD key and key-rotation overlap tests at the idempotency-store boundary;
- explicit audit/log secret-redaction tests;
- independent review of idempotency fingerprint construction and server-side key management;
- durable production database adapter, migrations, backup/recovery and cleanup policy;
- transport-level rate limiting, HTTP 409 mapping and request validation.

## Current implementation boundary

The SQLite SessionStore and SessionRefreshService are isolated prototypes, not a deployed identity service. The idempotent refresh method is callable only in-process and is not wired to an HTTP listener or desktop/mobile UI. AEAD key material is injected into the protector; this repository does not implement a secret manager, HSM, secure file custody or operational key rotation. CI tests use disposable test keys and do not prove production key custody.

Do not expose the refresh route or deploy this prototype. The OpenAPI header is a contract requirement, not evidence of HTTP implementation.
