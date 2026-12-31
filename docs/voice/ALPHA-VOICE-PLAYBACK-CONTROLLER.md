# ALPHA Voice Playback Controller — V0.1

## Purpose
AlphaVoicePlaybackController owns one already-authorized VoiceSynthesisSession and one AudioOutputPump. It runs blocking PCM playback on a dedicated daemon thread so the desktop UI is not blocked.

## Lifecycle
- start(session, pump): accepts one session and one configured pump; rejects concurrent playback.
- stop(): marks cancellation, calls pump.stop(session) to abort the sink, and closes the session.
- close(): stops active playback and prevents future starts.
- State callbacks are delivered on the playback/initiating thread. A GUI integration must marshal callbacks to its UI event loop (for Tk, root.after) and must tolerate callbacks arriving after a window begins closing.
- UI callbacks are isolated; exceptions do not prevent cancellation or cleanup.

## Security boundary
The controller does not create Guardian snapshots, authorize speech, or connect the Guardian IPC socket. The caller must obtain the session from AlphaVoiceResponseBridge using a fresh trusted Guardian snapshot. AudioOutputPump continues to recheck its authorization callback for each chunk and before drain. The callback must query the trusted Guardian state; a cached or UI-controlled boolean is not acceptable.

## Limitations
The controller is a host lifecycle primitive, not yet instantiated by assistant_app.py. It does not wire GuardianUnixIPCServer to the desktop, choose a TTS provider/model, discover output devices, or prove physical playback. Unit tests use fake sessions and sinks.
