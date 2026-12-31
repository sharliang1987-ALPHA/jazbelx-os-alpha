# ALPHA Voice Playback Controller — V0.2

## Purpose
AlphaVoicePlaybackController owns one already-authorized VoiceSynthesisSession and one AudioOutputPump. It runs blocking PCM playback on a dedicated daemon thread so the desktop UI is not blocked.

## Lifecycle
- start(session, pump): accepts one session and one configured pump; rejects concurrent playback.
- stop(): marks cancellation, calls pump.stop(session) to abort the sink, and closes the session.
- revoke(): implements GuardianTTSRevocationRegistry's worker contract and delegates to stop().
- close(): stops active playback and prevents future starts.
- State callbacks are delivered on the playback/initiating thread. A GUI integration must marshal callbacks to its UI event loop (for Tk, root.after) and tolerate callbacks after a window begins closing.
- UI callbacks are isolated; exceptions do not prevent cancellation or cleanup.

## Guardian revocation binding
When constructed with an existing GuardianTTSRevocationRegistry, start() registers the controller under the synthesis session ID before starting the playback thread. Registration failure prevents playback from starting. The registry must be called only by GuardianUnixIPCServer's post-authentication on_verified_event hook. A verified session-scoped revocation calls controller.revoke(), which aborts the PCM sink and closes the synthesis session. Playback cleanup unregisters the controller. Global verified revocation is handled by the registry's existing all-session behavior.

The controller does not authenticate Guardian messages. It does not create snapshots, authorize speech, or connect the Guardian IPC socket. The caller must obtain the session through AlphaVoiceResponseBridge with a fresh trusted Guardian snapshot. AudioOutputPump continues to recheck authorization before each chunk and before drain.

## Limitations
The controller is a lifecycle primitive and is not instantiated by assistant_app.py. The optional registry must be supplied by a trusted service bootstrap already wired to authenticated Guardian IPC. It does not create the Guardian daemon, device monitor, OS permission provider, systemd unit, or production service bootstrap. Tests use fake sessions and sinks; no physical playback or live Guardian daemon is claimed.
