# ALPHA desktop voice lifecycle integration

`assistant_app.py` now accepts an optional `voice_runtime_factory` dependency. When supplied, it constructs `AlphaVoiceUiController`, starts the runtime off the Tk event thread, and only enables the explicit **Leer respuestas en voz alta** control after Guardian-backed runtime startup succeeds. Completed Agent responses remain text-first; the runtime is called only when the user enables the control.

The UI controller marshals completion callbacks through `root.after`, performs startup, speech requests and shutdown on daemon worker threads, and refuses new speech after shutdown. A runtime startup or playback error returns the UI to text-only mode. Window close asks the runtime to close asynchronously before destroying the Tk root.

## Deployment boundary

The desktop entry point currently does not provide a `voice_runtime_factory`. The checkbox therefore remains disabled in the stock image. This is intentional: the repository still lacks a production Guardian snapshot publisher and a packaged, configured TTS worker/output factory. Tests inject a fake runtime only to verify thread and UI lifecycle behavior. No simulated Guardian permission is treated as real authorization.

## Validation

`ci/test-alpha-voice-ui-controller.py` covers successful startup, speech dispatch, asynchronous close, and fail-closed startup errors. The normal assistant client and AgentRuntime text path remain unchanged when no runtime factory is supplied.
