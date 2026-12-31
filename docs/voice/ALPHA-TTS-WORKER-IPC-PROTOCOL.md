# ALPHA TTS Worker IPC Framing — V0.1

## Purpose
Strict framing for a future isolated TTS worker. The protocol is independent of sockets and process lifecycle so byte-level behavior can be validated before enabling a worker.

## Frame format
A 4-byte unsigned big-endian header length, UTF-8 JSON header (maximum 4096 bytes), and exactly the declared raw payload. Audio is binary PCM, not base64.

Supported messages:
- `synthesize`: request ID, provider ID and text (maximum 4000 characters).
- `audio`: request ID, sequence, final marker, payload length and raw audio (maximum 256 KiB).
- `cancel`: request ID.

Duplicate JSON keys, unknown fields, malformed lengths, trailing control payload, invalid types and contract-invalid chunks are rejected.

## Required process-supervisor behavior
A future host must launch a fixed worker entry point with a fixed provider allowlist, use a private socketpair or Unix socket, enforce bounded reads/writes and deadlines, bind all frames to one request ID, apply OS CPU/address-space/process/file limits, and terminate the worker process group on timeout, protocol violation or Guardian revocation.

The existing Guardian Unix IPC is a separate revocation ingress and is not replaced by this protocol.

## Validation boundary
Tests cover request/audio/cancel round trips, payload limits, length mismatch, duplicate keys, unknown fields and trailing data. This framing module does not create processes, open sockets, load models, play audio, or prove OS isolation.

## Stream transport helpers
`read_frame()` and `write_frame()` implement bounded socket-stream framing. Reads tolerate arbitrary fragmentation and reject EOF mid-frame; writes validate the encoded frame before sending. The helpers do not own sockets, set socket deadlines, or authenticate peers. Those remain responsibilities of the process supervisor.
