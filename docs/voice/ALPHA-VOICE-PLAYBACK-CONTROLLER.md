# ALPHA Voice Playback Controller — V0.3

## Purpose
AlphaVoicePlaybackController owns one already-authorized VoiceSynthesisSession and one AudioOutputPump. It runs blocking PCM playback on a dedicated daemon thread so the desktop UI is not blocked.

## Lifecycle
- start(session, pump): accepts one session and one configured pump; rejects concurrent playback.
- stop(): marks cancellation, calls pump.stop(session) to abort the sink, and closes the synthesis session.
- revoke(): implements GuardianTTSRevocationRegistry's worker contract and delegates to stop().
- close(): stops active playback and prevents future starts.
- State callbacks are delivered on the playback/initiating thread. A GUI integration must marshal callbacks to its UI event loop and tolerate callbacks after a window begins closing.
- UI callbacks are isolated; exceptions do not prevent cancellation or cleanup.

## Multiple revocable components per session
A synthesis session is already registered with GuardianTTSRevocationRegistry by VoiceSessionCoordinator. The playback controller registers itself under the same session ID so Guardian can revoke both the TTS worker/session and the PCM output sink. The registry therefore supports multiple distinct revocable components per session. Unregistering one component does not remove its sibling. A verified session event revokes all registered components for that session; a verified global event revokes all components for all sessions.

Registration happens before the playback thread starts. If registration fails, playback does not start. During revocation, the registry removes the selected components from its index before calling their revoke methods, preventing stale registrations from surviving the event.

## Security boundary
The registry must be called only by GuardianUnixIPCServer's post-authentication on_verified_event hook. The controller does not authenticate Guardian messages, create snapshots, authorize speech, or connect the Guardian IPC socket. The caller must obtain the session through AlphaVoiceResponseBridge with a fresh trusted Guardian snapshot. AudioOutputPump continues to recheck authorization before each chunk and before drain.

## Limitations
The controller is a lifecycle primitive and is not instantiated by assistant_app.py. The optional registry must be supplied by a trusted service bootstrap already wired to authenticated Guardian IPC. Tests use fake sessions and sinks; no physical playback or live Guardian daemon is claimed.
