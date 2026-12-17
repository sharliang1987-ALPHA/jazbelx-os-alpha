# ALPHA Isolation Runtime — protocol v1

**Status: bounded framing and strict JSON envelopes implemented; transport, caller authentication, authorization beyond the read-only operation allowlist, and process isolation remain pending.**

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

A response echoes `protocol_version`, `request_id`, and `operation`, then returns a bounded preflight result with status, `execution_permitted`, and checks. The response is structured separately from the legacy one-shot CLI JSON report.

## Safety boundaries

- Framing is byte transport only; it does not authenticate a caller.
- Parsing is not authorization. The operation enum currently allows only read-only preflight.
- A valid preflight request does not launch a process or prove that isolation is available.
- The existing CLI remains unchanged and is not yet switched to framed request/response mode.
- stdout remains reserved for protocol frames when a future stdio transport is implemented; stderr is for bounded diagnostics only.

## Implemented API

- `alpha_isolation_runtime::frame`: bounded length-prefixed framing.
- `alpha_isolation_runtime::request`: strict request and response envelope parsing.
