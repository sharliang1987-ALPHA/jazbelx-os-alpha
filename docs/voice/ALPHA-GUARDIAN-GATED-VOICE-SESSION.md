# ALPHA Guardian-gated voice session coordinator — V0.1

## Lifecycle
VoiceSessionCoordinator first validates a fresh GuardianVoiceSnapshot for SPEAK. Only then does it allocate a new worker from the trusted worker factory, create an AudioSessionClock, register the session with GuardianTTSRevocationRegistry, and expose a lazy AudioChunk iterator.

The session rechecks a fresh snapshot before every chunk. A denied, stale, or unavailable snapshot fails closed, cancels the worker and unregisters the session. The final chunk is not returned until the worker iterator has advanced to completion, forcing the supervisor to verify worker exit status.

## Guardian revocation
The registry stores the VoiceSynthesisSession, not merely its process supervisor. A verified Guardian event calls session.revoke(), which permanently revokes that session's worker and moves the session to REVOKED. The supervisor's revoke latch is permanent, including when revocation races with the first lazy iterator advancement; a revoked worker cannot start later.

Each session must receive a fresh worker instance. The coordinator intentionally does not pool workers across sessions. Manual close uses cancel_current and transitions to STOPPED. Completion, stop, revocation and failure unregister the session.

## Trust and concurrency
The coordinator receives snapshots only from a trusted platform callback. The snapshot supplier must obtain a current authenticated Guardian snapshot; it must not return cached conversational data. The registry callback must remain wired only to GuardianUnixIPCServer's post-adapter on_verified_event hook. Worker factories and provider paths are trusted system configuration.

## Limitations
This coordinator controls synthesis and worker lifecycle only. It does not capture microphone audio, play audio through a speaker, prove device permissions, or create a Guardian daemon. AudioSessionClock is started and finalized here; media-clock drift checks still belong to the real playback adapter. The implementation has not yet been tested with actual Piper or VoxCPM2 models or physical audio hardware.
