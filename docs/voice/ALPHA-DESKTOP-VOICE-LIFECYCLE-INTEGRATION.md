# ALPHA desktop voice lifecycle integration

`assistant_app.py` accepts an optional `voice_runtime_factory` dependency. When supplied, it constructs `AlphaVoiceUiController`, starts the runtime off the Tk event thread, and only enables the explicit **Leer respuestas en voz alta** control after Guardian-backed runtime startup succeeds. Completed Agent responses remain text-first; the runtime is called only when the user enables the control.

The UI controller marshals completion callbacks through `root.after`, performs startup, speech requests and shutdown on daemon worker threads, and refuses new speech after shutdown. A runtime startup or playback error returns the UI to text-only mode. Window close asks the runtime to close asynchronously before destroying the Tk root.

## Existing implementation — verified branch snapshot

The repository already contains the following implementation. Do not create parallel replacements:

- `AlphaVoiceRuntime`: shared Guardian session lifecycle, optional input-host and conversation-coordinator composition, separate microphone and speaker consent operations, TTS response bridge and playback lifecycle.
- `AlphaVoiceInputServiceHost`: Guardian-gated PCM broker, isolated ASR worker launch, transcript protocol validation and revocation.
- `AlphaVoiceConversationCoordinator`: final transcript dispatch to the existing `AgentRuntime.chat()`, session-generation checks, stale callback suppression and optional UI-thread callback dispatcher.
- `AlphaSystemdASRWorkerLauncher`: fixed-command, dedicated `alpha-voice` transient worker with private network, Unix-only sockets and systemd sandbox restrictions.
- Guardian authority service, authenticated session-request IPC, logind peer-session resolver, durable generation lifecycle, snapshot publication service and snapshot IPC store.
- `PipeWireCapabilityProbe`: read-only device-node discovery. It reports availability, not user permission or consent.
- `GuardianLifecycleSnapshotAdapter` and `GuardianVoiceCapabilityAggregator`: combine lifecycle, trusted OS permission evidence and device availability into the existing snapshot contract.
- `AlphaVoiceUiController`: asynchronous Tk-safe lifecycle controller.

The installed copies of the voice bootstrap, runtime, conversation coordinator and input host have matching Git blob SHAs with their `tools/alpha-agent` source counterparts in this branch. The UI controller and Guardian authority files are currently maintained in their installed/source locations as shown by the repository tree; do not assume an additional source copy exists.

## Remaining production blockers

The authority service and snapshot publisher do exist. The missing part is not another publisher: the current `GuardianAuthorityService.start()` composes `GuardianLifecycleSnapshotAdapter` with an evidence provider that always returns `GuardianOSPermissionEvidence(False, False, False)` and an `_UnavailablePipeWireProbe`. Consequently, its published snapshots deliberately cannot authorize microphone, speaker or renderer access. The existing `PipeWireCapabilityProbe` is not a substitute for trusted permission evidence and must not be used to infer consent.

The installed `create_voice_runtime()` currently composes TTS output and a shared Guardian session authority only. It does not instantiate the already-existing ASR input host, systemd worker launcher, or conversation coordinator. The desktop app does not pass an input-enabled runtime factory, and its current UI exposes only the separate TTS consent toggle. Therefore the packaged desktop remains text-only; microphone conversation is not yet connected.

The ASR profile at `/etc/alpha/alpha-asr-profile.json` identifies its Spanish model as an optional download and marks it `candidate-not-production-approved`. Model weights are not bundled in the ISO and require separate installation, licensing review and es-MX accuracy benchmarking.

## Next implementation boundary — no duplication

1. Implement a trusted, authenticated path for desktop OS permission evidence and PipeWire session observations to reach the existing Guardian authority. Keep consent, OS permission and device availability as separate facts. Do not turn a PipeWire node into a permission grant.
2. Extend the existing `create_voice_runtime()` composition to instantiate and inject the existing input host, ASR launcher and conversation coordinator, using the existing shared Guardian authority and existing ASR profile/model contract.
3. Add microphone consent/listening controls to the existing `assistant_app.py` and `AlphaVoiceUiController`; preserve the independent speaker consent control. Dispatch UI callbacks via Tk's `root.after`.
4. Add focused integration tests for startup, explicit microphone consent, ASR transcript delivery to `AgentRuntime.chat()`, UI-thread response delivery, independent revocation, shutdown and fail-closed behavior.
5. Keep microphone input disabled in packaged builds until trusted permission evidence, the ASR model installation and the complete integration tests are available.

## Validation boundary

Unit tests exist for the Guardian authority service, lifecycle snapshot adapter, PipeWire probe, ASR worker launcher, input host, voice runtime, conversation coordinator, bootstrap and UI controller. Their presence is not proof that the current branch's full desktop voice path passes. The latest branch commit has no recorded workflow run, and no end-to-end desktop voice test is claimed here.
