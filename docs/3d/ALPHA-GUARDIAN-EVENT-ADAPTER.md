# ALPHA Guardian event adapter

## Purpose

`tools/alpha-agent/guardian_event_adapter.py` is an in-process reducer for
lifecycle events that have already been authenticated by a trusted host IPC
receiver. It connects event ordering and revocation handling to the existing
`GuardianVoiceGate` and `AudioExpressionBridge`; it does not duplicate either
component.

## Accepted event contract

Each event carries:
- a fixed expected source identifier;
- a strictly increasing integer sequence number;
- a strictly increasing Guardian generation;
- a monotonic capture timestamp within the configured age window;
- a known event type;
- an optional audio session identifier for scoped interruption.

Replayed/out-of-order sequence numbers, generation rollback, malformed values,
wrong sources, stale events, and future timestamps are rejected before policy
state is mutated.

## Revocation behavior

The adapter invalidates the voice gate before interrupting audio sessions.
This prevents reuse of the previous Guardian snapshot. Events can target one
session by ID or all sessions when no ID is supplied. The existing bridge
routes session interruption into expression-plan cancellation and degraded
runtime behavior when the session fails.

## Security boundary — not yet an OS integration

The method name `handle_verified_event` is an explicit caller contract. It
does not prove authenticity by itself. Only a trusted IPC receiver may call it
after validating peer credentials and message integrity. A caller-controlled
source string is not cryptographic authentication.

This commit does not add:
- a Guardian daemon or IPC socket;
- peer-credential or signature verification;
- microphone/speaker permission observation;
- PipeWire/PulseAudio device monitoring or hotplug subscription;
- a fresh Guardian snapshot provider.

Therefore this is a tested policy adapter boundary, not an operational
Guardian-to-audio integration. The next platform block must locate or implement
the real Guardian service and authenticated transport, then wire this adapter
to its verified events. Do not expose the adapter directly to untrusted IPC.

## Verification

Unit tests cover event source validation, sequence replay, generation rollback,
stale/future timestamps, session-scoped interruption, and global interruption.
The repository workflow discovers tests under `tools/alpha-agent/tests`.
