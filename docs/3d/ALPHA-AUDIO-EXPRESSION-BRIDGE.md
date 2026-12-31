# ALPHA Audio-to-Expression Bridge

Status: implemented in-process adapter with deterministic unit-test coverage added;
not connected to operating-system audio devices.

## Data flow

1. A host audio adapter creates a unique session through
   `AudioExpressionBridge.create_session(session_id)`.
2. A validated speaking expression plan carries the same
   `speech.audio_session_id`.
3. The bridge owns the session clock and receives lifecycle callbacks from it.
4. On normal stop or completion, the bridge asks the expression runtime to
   cancel only speech plans bound to that session.
5. On a failed session (device loss, permission or Guardian revocation,
   renderer failure, stale/out-of-order clock sample, or excessive drift), the
   bridge cancels the matching speech plans and transitions the runtime to
   `degraded`.

## Isolation guarantees

- Cancelling one audio session does not cancel another session's speech plans.
- Session cancellation callback is invoked at most once.
- A failed session is terminal; a new session ID is required.
- The bridge does not grant permissions or infer that a device is available.
- The runtime and clock do not access audio devices or renderers.

## Integration boundary

The bridge is the in-process seam for a future platform audio adapter. That
adapter must independently authenticate Guardian events, own microphone and
speaker permission handling, and supply monotonic timestamps from a trusted
clock. This component alone does not prove actual audio playback, microphone
capture, lip-sync quality, wake-word operation, or device hot-plug behavior.
