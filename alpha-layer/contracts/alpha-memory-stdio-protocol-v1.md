# ALPHA MEMORY stdio protocol v1

Status: implemented in source on `maintenance/alpha-stabilization`; not yet compiled, runtime-tested, or installed in the ISO.

## Transport

- One JSON object per UTF-8 line (newline-delimited JSON).
- The process accepts multiple request frames until EOF.
- Maximum request frame: 1,048,576 bytes, enforced while reading.
- Maximum serialized response frame: 1,048,576 bytes, enforced by a bounded writer before bytes are emitted.
- The desktop client starts one process per operation and requires exactly one response frame.

## Request envelope

Every request MUST include:

```json
{
  "protocol_version": 1,
  "request_id": "unique-client-generated-id",
  "action": "search",
  "query": "approved memory query",
  "project_id": "personal",
  "limit": 8
}
```

Supported actions remain `init_project`, `save`, `search`, and `delete`. Their action-specific fields are unchanged from the existing ALPHA MEMORY CLI. Request IDs are 1–128 ASCII characters from letters, digits, dot, underscore, and hyphen. Unsupported protocol versions fail closed.

## Response envelope

Success:

```json
{
  "protocol_version": 1,
  "request_id": "same-id-as-request",
  "ok": true,
  "data": {},
  "error": null
}
```

Failure:

```json
{
  "protocol_version": 1,
  "request_id": "same-id-as-request",
  "ok": false,
  "data": null,
  "error": {
    "code": "UNSUPPORTED_PROTOCOL",
    "message": "protocol version is not supported"
  }
}
```

The client verifies protocol version, exact request ID, response JSON, and exactly one response line. It rejects missing, extra, malformed, or mismatched frames. The only permitted correlation exception is the fixed `startup` error envelope, emitted before the engine can read stdin; the client accepts it only when `ok=false` and an error object is present. Oversized-response errors preserve the original request ID.

## Error codes

The engine emits stable machine-readable codes for invalid frames/envelopes/IDs, unsupported protocol versions, storage unavailability, invalid projects, project write failures, rejected records, search failures, deletion failures, and oversized responses. Human-readable messages are deliberately generic and do not expose database paths or internal exception details.

## Security and compatibility notes

- No network listener, shell invocation, or new action was added.
- Existing SQLite schema and data are unchanged.
- Existing action semantics and explicit user-initiated desktop operations are unchanged.
- Old clients that omit `protocol_version` and `request_id` are intentionally incompatible; the bundled Python client was updated in the same branch.
- The Rust engine bounds output during serialization, not after constructing an unbounded JSON response.
- The Python subprocess wrapper still captures stdout before checking its size; the engine-side hard output cap is the primary bound.
- Startup/storage errors use a reserved request ID because a valid request may not yet have been read.
- No idempotency ledger or provenance expansion is included in this protocol patch; those remain subsequent work.

## Source-level tests added

The binary now includes unit tests for protocol-v1 envelope parsing, missing-version and unknown-action rejection, request-ID character/length validation, bounded serialization, and request-ID preservation for oversized-response errors. These tests are committed but have not yet been executed.

## Required validation before integration

1. `cargo test --manifest-path alpha-layer/alpha-memory/Cargo.toml`
2. Build the binary and test handshake/version mismatch.
3. Test malformed UTF-8, malformed JSON, oversized input and output.
4. Test multiple frames, exact request ID correlation, and client rejection of extra frames.
5. Test database lock/unavailable paths and all four actions against a temporary HOME.
6. Rebuild/package the ISO only after the binary installation path and client are wired into the image.
