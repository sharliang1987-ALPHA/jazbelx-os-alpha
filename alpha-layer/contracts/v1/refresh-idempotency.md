# Refresh idempotency and replay policy

**Status:** design decision; not implemented.  
**Applies to:** `POST /v1/sessions/refresh` and the future HTTP adapter for `SessionRefreshService`.

## Problem

Refresh rotation is atomic. A second presentation of an already-consumed token is currently treated as token theft and revokes its family. That is a valid strict-reuse response, but a legitimate client retry after a lost response can present the same token again. The OpenAPI contract already requires `Idempotency-Key`, while the in-process prototype does not yet consume or persist it.

## Required behavior

1. The client generates a cryptographically random idempotency key (at least 128 bits) per logical refresh attempt and reuses that exact key only when retrying that attempt.
2. The server scopes the key to the authenticated refresh-token family and operation. It stores a keyed request fingerprint covering the presented refresh-token hash, device identity, route and relevant request fields.
3. Same key + same fingerprint within the retention window returns the exact original successful response; it must not rotate again and must not trigger reuse revocation.
4. Same key + different fingerprint returns `409 Conflict`, without disclosing which field differed and without changing session state.
5. A different key presenting a consumed refresh token remains a reuse event and revokes the token family.
6. A request that never committed has no successful result to replay. It may be retried with the same key; transaction rollback must leave the original refresh token usable.
7. Concurrent requests with the same key serialize to one rotation and one replayable result. Concurrent requests with different keys serialize; the losing distinct-key replay follows the reuse policy.
8. Expired idempotency records must not silently convert arbitrary old token replay into success. After retention expires, normal consumed-token reuse policy applies.
9. Responses containing access/refresh tokens must never be stored in plaintext. The production adapter must use authenticated encryption with a dedicated server-side key, strict access controls, key rotation and bounded retention. If secure response encryption/key custody is unavailable, the server must fail closed rather than cache plaintext secrets.
10. Idempotency keys, raw refresh tokens, access tokens and response bodies must never appear in logs, traces or audit payloads. Store only hashes/fingerprints and encrypted response material.

## Transaction boundary

The idempotency record, refresh-token consumption, replacement refresh-token hash, audit event and encrypted replay response must commit in one database transaction. Any failure before commit rolls back all of them. The encryption operation must be local and deterministic only for the stored ciphertext; no external network call belongs inside the SQLite transaction.

## Required tests before HTTP integration

- same key and same request: one rotation, byte-equivalent logical response replayed;
- same key with altered refresh token or device: conflict and no state mutation;
- distinct keys with same old token: one rotation; second request triggers family revocation;
- same-key concurrent requests: one rotation and identical result;
- distinct-key concurrent requests: strict reuse detection;
- issuer/encryption/database failure: full rollback and retry succeeds;
- replay after record expiry: strict reuse policy;
- ciphertext tampering, wrong encryption key and retired key: fail closed;
- device revocation racing with refresh/replay: no replay after revocation;
- no secrets in audit/log output.

## Current implementation boundary

The SQLite SessionStore and SessionRefreshService are isolated prototypes. They do not implement HTTP idempotency, response encryption, key custody, or durable replay storage. The OpenAPI header is a contract requirement, not evidence of implementation. Do not expose the refresh route until these controls and transport-level rate limits are implemented and tested.
