# ALPHA Isolation Runtime — protocol v1

**Status: bounded framing, strict JSON envelopes, and a one-request stream adapter implemented. Real IPC, caller authentication, stronger authorization, deadlines, and process isolation remain pending.**

## Wire frame

Every message is one frame:

| Offset | Size | Meaning |
|---|---:|---|
| 0 | 4 bytes | Unsigned payload length, network byte order (big-endian) |
| 4 | N bytes | UTF-8 JSON payload |

Payload length is 1–65,536 bytes. Zero-length, oversized, truncated, and trailing-data frames are rejected. Stream callers must impose monotonic deadlines and cancellation.

## Request schema

Protocol v1 accepts exactly this request shape:

```json
{"protocol_version":1,"request_id":"alpha-01","operation":"preflight"}
```

- `protocol_version` must equal integer `1`.
- `request_id` is 1–64 ASCII bytes; only letters, digits, dot, underscore, and hyphen are accepted.
- `operation` is an enum. The only v1 value is `preflight`.
- Unknown fields, duplicate fields, incorrect types, malformed JSON, invalid UTF-8, unsupported versions, and unknown operations are rejected.
- No `run`, shell, executable, argv, filesystem path, environment, or caller-selected profile field exists in this schema.

## Response schema

A response echoes `protocol_version`, `request_id`, and `operation`, then returns a preflight result with status, `execution_permitted`, and checks. The response is structured separately from the legacy one-shot CLI JSON report.

## Stream adapter

Rust module: `alpha_isolation_runtime::transport`

- `serve_one(reader, writer)` consumes exactly one framed request and emits exactly one framed response.
- Only the `preflight` operation is representable and dispatched.
- Invalid frames or requests fail closed; invalid requests produce no response.
- The adapter accepts caller-provided streams only. It does not open sockets, spawn helper processes, or execute workloads.
- The caller must impose a monotonic deadline and cancellation policy around blocking I/O.
- It deliberately does not consume a second queued request.

## Safety boundaries

- Framing and parsing do not authenticate a caller.
- Parsing is not authorization. The operation enum currently allows only read-only preflight.
- A valid preflight request does not launch a process or prove that isolation is available.
- The existing preflight CLI remains unchanged and is not yet switched to framed request/response mode.
- stdout remains reserved for protocol frames when a future stdio transport is implemented; stderr is for bounded diagnostics only.
