# ALPHA Agent voice response bridge — V0.1

## Purpose
AlphaVoiceResponseBridge is the narrow adapter between a completed ALPHA Agent text response and the Guardian-gated VoiceSessionCoordinator. It is intended to be called by a desktop/audio host after a response has been displayed.

## Explicit output policy
The host must pass speak_requested=True as the result of an explicit user action or an already-authorized user preference. False is the default at the call site and returns without reading a Guardian snapshot, creating a worker, or opening an audio session. The bridge never infers permission from speaker availability.

For an explicit request, the bridge validates text and the configured provider/profile, obtains a fresh snapshot from the trusted platform callback, constructs an es-MX SynthesisRequest, and delegates authorization and session lifecycle to VoiceSessionCoordinator. The coordinator rechecks Guardian before each audio chunk.

## Host integration
The desktop host may call on_agent_response(answer, speak_requested=...) after AgentRuntime.chat() succeeds. It receives a lazy VoiceSynthesisSession. The host must pass that stream to a separately authorized audio playback adapter; this bridge does not play audio, open speakers, or access devices. stop() closes only a session created by this bridge; close() closes only sessions owned by this bridge, not unrelated coordinator sessions.

## Constraints
- Provider IDs are restricted to piper-tts and voxcpm2.
- Response text is bounded to 4,000 characters by default, matching the worker supervisor.
- The profile defaults to alpha-warm-mx-v1 and locale is es-MX.
- Guardian snapshots must come from a trusted live platform provider, never a cached chat object.
- A fresh worker must be returned by the coordinator's worker factory for each session.

## Limitations
This module is an integration adapter and is not yet installed into the ALPHA OS desktop package. It has not been wired to an actual user-facing speak control, a Guardian service snapshot source, a playback backend, or a physical speaker. Tests use a fake worker and do not establish audible output.
