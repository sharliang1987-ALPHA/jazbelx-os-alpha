# ALPHA Isolation Runtime — protocol framing v1

**Status: framing codec implemented; request/response schema and transport remain pending.**

## Wire frame

Every message is one frame:

| Offset | Size | Meaning |
|---|---:|---|
| 0 | 4 bytes | Unsigned payload length, network byte order (big-endian) |
| 4 | N bytes | Opaque payload |

Rules:

- Payload length must be between 1 and 65,536 bytes inclusive.
- A zero-length or oversized frame is invalid and must be rejected before allocating its payload buffer.
- A frame decoder accepts exactly one frame; truncated headers, truncated payloads and trailing bytes are errors.
- Stream readers consume exactly one frame. The caller is responsible for a monotonic deadline and cancellation policy around blocking I/O.
- The framing layer treats payload bytes as opaque. It does not parse JSON, authenticate callers, authorize operations, or execute commands.
- Future protocol payloads are UTF-8 JSON with an explicit `protocol_version`, but their schema and validation are a separate implementation stage.

## Process channel policy

When the runtime later uses stdio as its local transport:

- stdout is reserved exclusively for framed protocol messages.
- stderr is reserved for bounded diagnostics; never include secrets or environment dumps.
- No shell command, arbitrary executable path, arbitrary environment, or caller-defined isolation profile may be accepted.
- No runtime process is started by this framing library.
- The current preflight CLI remains a one-shot read-only JSON report and is not yet switched to framed request/response mode.

## Implemented API

Rust module: `alpha_isolation_runtime::frame`

- `encode_frame` and `decode_frame`: pure bounded codec functions.
- `read_frame` and `write_frame`: stream helpers over caller-supplied I/O handles.
- `MAX_FRAME_BYTES`: 64 KiB.

## Validation

Unit tests cover exact encoding, round-trip behavior, empty and oversized payloads, invalid lengths, truncated header/body, and trailing data. These tests validate framing logic only. They do not establish transport security, caller identity, authorization, deadlines, or process isolation.
