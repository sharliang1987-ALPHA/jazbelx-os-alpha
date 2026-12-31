# ALPHA Voice Runtime Composition — V0.1

## Purpose
AlphaVoiceRuntime is the orchestration boundary for an explicitly requested spoken Agent response. It composes the existing AlphaVoiceServiceHost, VoiceSessionCoordinator, AlphaVoiceResponseBridge and AudioOutputPump factory. It does not replace their individual policies or device abstractions.

## Construction invariants
- The host must be configured with Guardian snapshot IPC.
- The coordinator and host must reference the exact same GuardianVoiceSnapshotStore callable. A different provider is rejected at construction.
- The output pump is created per playback request and must be an AudioOutputPump.
- Speech requires an explicit boolean speak_requested=True. Text-only responses do not read Guardian state, create workers or open output.
- The runtime never creates or fabricates Guardian snapshots.

## Lifecycle
1. start() starts the host's authenticated Guardian event and snapshot ingress servers.
2. speak() asks AlphaVoiceResponseBridge to create a session. The bridge obtains the current trusted snapshot and VoiceSessionCoordinator authorizes SPEAK before creating the worker.
3. The output pump factory creates a fresh single-use pump, and the host starts background playback.
4. VoiceSessionCoordinator rechecks Guardian before each audio chunk. AudioOutputPump checks output authorization before each write and before drain.
5. stop(session_id) stops host playback and closes the bridge-owned session.
6. close() closes the bridge, host, active playback and remaining sessions. Repeated close is safe.

The host exposes stop_playback() so the runtime does not access its internal controller registry.

## Failure behavior
Missing or expired snapshots, denied consent/capabilities, provider construction errors, invalid output pumps and host startup failures are fail-closed. If playback setup fails after a session is created, the runtime closes that session.

## Validation
Tests use a local Unix socket, synthetic Guardian snapshots, fake TTS workers and a fake PCM sink. They verify shared-provider identity, explicit speech opt-in, full text-to-audio orchestration, missing-snapshot denial, stop/close behavior and invalid output factory handling.

## Limitations
This composition is not wired into assistant_app.py yet. The repository does not currently provide a production Guardian daemon publishing real permission/device snapshots, nor a guaranteed live audio device backend. Tests do not prove physical microphone, speaker or renderer behavior. Production integration must construct the Guardian adapter and actual device sink from trusted OS services.
