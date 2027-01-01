# ALPHA Local ASR Adapter — V0.1

## Candidate selection

The first Spanish streaming candidate is `csukuangfj/sherpa-onnx-streaming-zipformer-es-kroko-2025-08-06`, consumed through the Apache-2.0 sherpa-onnx runtime. The model repository contains the four online-transducer assets: `encoder.onnx`, `decoder.onnx`, `joiner.onnx`, and `tokens.txt` (approximately 156 MB in the Hugging Face repository view).

The model's upstream Kroko project identifies community models as CC-BY-SA and commercial/OEM models as separately licensed. The sherpa-onnx engine is Apache-2.0; model weights have independent terms. Before redistribution, preserve attribution and evaluate the CC-BY-SA share-alike conditions. The model is not bundled in the ALPHA image and must be installed as an optional external asset.

## Adapter

`alpha_sherpa_streaming_asr.py` provides a lazy Python adapter around `OnlineRecognizer.from_transducer`. It:
- loads only the four configured model files and the optional sherpa-onnx runtime;
- defaults to CPU inference with a bounded thread count;
- accepts only authenticated mono PCM16LE frames at 16 kHz;
- rejects oversized frames, sequence rollback, and Guardian session/generation changes;
- emits changed partial transcript updates and explicit final utterance updates;
- resets its stream at utterance boundaries and on explicit reset/revocation;
- keeps no transcript persistence or audio-file recording.

The adapter uses a 30-second maximum utterance and 200 ms maximum individual frame by default. These are protective engineering limits, not a claim of measured performance.

## Locale and model caveats

The profile requests `es-MX` for ALPHA's interaction locale while the candidate model is a general Spanish (`es`) model. There is no verified claim of Mexican-accent specialization. Real-world evaluation must include Mexican Spanish, local names, numbers, colloquialisms, background noise, microphone distance, and conversational turn-taking. Compare word error rate (WER), real-time factor (RTF), partial-result latency, CPU, and peak RSS on target hardware.

## Integration status

This is an adapter and test contract, not an operational ASR service. It is not yet connected to `GuardianPCMWorker`, the energy VAD, the desktop app, or a systemd unit. The CI tests use a fake sherpa recognizer and validate lifecycle and input contracts; they do not load model weights or prove transcription quality. Do not claim live microphone transcription until the full Guardian-authorized pipeline and a physical microphone test pass.

## VAD-gated input pipeline

`alpha_voice_input_pipeline.py` composes the energy VAD and the sherpa adapter. It withholds pre-roll from ASR until speech activation, then feeds buffered pre-roll and subsequent authenticated frames to the streaming recognizer. Partial results are withheld until the VAD minimum speech duration is met and are not emitted for silence frames. On VAD endpoint, the pipeline finalizes the utterance. A Guardian session/generation change resets the recognizer and does not combine frames across authority contexts. Explicit reset/close discards pending audio and partial transcript state.

The VAD minimum duration is now based on actual frames above the stop-energy threshold, excluding silence hangover. This prevents a single impulse followed by a long silence from qualifying as a valid speech segment.

The input pipeline is staged in the image overlay and covered by tests. It remains a library component: no production microphone listener, desktop application callback, ASR model download, or systemd activation has been enabled.

## Authenticated PCM input runtime

`alpha_guardian_pcm_input_runtime.py` now composes the existing AF_UNIX receiver, Guardian voice gate, PCM worker, and VAD-gated ASR pipeline. It authenticates the desktop broker with kernel `SO_PEERCRED`, validates the configured session and generation, and re-evaluates fresh Guardian LISTEN authorization before and after each received frame. A changed generation, stale snapshot, revoked consent, invalid peer, malformed frame, or pipeline exception closes the stream and resets pending ASR state.

The runtime is intentionally dependency-injected: its snapshot provider must be backed by an authenticated Guardian snapshot transport in the alpha-voice process, and its ASR adapter must be configured with a separately installed model. This commit does not create that cross-process snapshot subscription, start a systemd service, connect a physical microphone, or enable ASR by default. The runtime is therefore an integration component with socket-level tests, not a claim of end-to-end desktop operation.

## Read-only Guardian snapshot query for the isolated worker

The desktop voice host now exposes a second, read-only AF_UNIX endpoint for the dedicated `alpha-voice` account. Guardian continues publishing authenticated lifecycle snapshots only to the desktop-owned ingress. The host then serves the latest trusted snapshot to `alpha-voice` through a separate socket under `/run/alpha-voice-worker/<desktop-uid>/guardian-snapshot.sock`.

The query socket is owned by the desktop account, group-owned by `alpha-voice`, and mode `0660`; its UID-scoped parent is mode `0710`. The server authenticates the connecting worker's kernel UID and primary GID with `SO_PEERCRED`. The worker authenticates the desktop server UID with `SO_PEERCRED`, then validates the typed snapshot, monotonic freshness, sequence monotonicity, and generation through its local `GuardianVoiceSnapshotStore`. Repeated reads of an unchanged sequence are allowed only when the snapshot bytes are unchanged and remain fresh.

The desktop bootstrap provisions the query endpoint only after resolving the dedicated `alpha-voice` UID/GID. The runtime root is provisioned by tmpfiles as root-owned sticky `01777`; no group-wide access to the Guardian publisher socket is granted.

This closes the cross-process snapshot-read dependency for the ASR worker. It does not start the PCM listener, launch the ASR worker, grant microphone consent, or enable capture. Those remain explicit runtime actions and require the existing Guardian microphone permission and consent gates.

## Isolated streaming ASR worker entry point

`alpha_voice_asr_worker.py` is the process entry point for the dedicated non-login `alpha-voice` identity. It validates the effective UID, requires the `alpha-voice-transport` supplementary group, and rejects membership in the `audio` or `alpha-guardian` groups. It reads the versioned es-MX sherpa-onnx profile, requires transcript persistence to remain disabled, obtains Guardian snapshots through the read-only authenticated query socket, and consumes PCM only from the desktop broker socket. It does not open PipeWire devices or grant consent.

The worker emits ephemeral transcript events as JSON Lines on stdout. The parent supervisor is responsible for collecting that stream and delivering recognized text into the ALPHA agent conversation pipeline. The model directory is an explicit runtime argument; model weights remain optional and are not bundled. The selected model is still a candidate: Mexican Spanish accuracy, resource use, and license redistribution obligations require separate validation before production approval.

This entry point is implemented and covered by CI, but it is not yet launched by the desktop app. A desktop-session PCM broker host and a supervised worker launcher still need to be composed, with Guardian session ID/generation supplied only after a successful bind. No microphone capture starts merely because this executable exists.

## PipeWire capture identity boundary correction

The desktop PCM broker and the isolated ASR worker are separate processes with different identities. PipeWire capture must execute in the logged-in desktop session (the account that owns the user's PipeWire session); the ASR worker must not be given direct access to PipeWire or the `audio` group. Accordingly, `PipeWireAudioInputCapture` now validates the explicitly configured desktop-session UID and primary GID, while `alpha_voice_asr_worker.py` retains its dedicated `alpha-voice` UID and requires only the supplementary `alpha-voice-transport` group.

The sysusers configuration now adds `alpha-voice` to that transport group and CI checks the exact membership. The worker still rejects `audio` and `alpha-guardian` supplementary groups. The desktop capture process is independently gated by the authenticated Guardian snapshot and must not infer OS permission from PipeWire device visibility.

This corrects the prior contradictory identity assumption. It does not yet compose a production desktop PCM broker host, launch the ASR worker under systemd, or connect transcription callbacks to the desktop app.

## Explicit-consent input session coordinator

`alpha_voice_input_service_host.py` composes the existing Guardian session request client, authenticated PCM listener/broker, and isolated ASR worker launcher. Binding a desktop session does not open PipeWire or launch ASR. The input host requires an explicit `grant_listen_consent()` call, confirms Guardian's microphone consent in a fresh snapshot, revalidates the same session ID and generation, authorizes `VoiceAction.LISTEN`, binds the secured PCM listener, and only then invokes the worker-launch adapter. Transcript JSONL is validated against the bound session ID and generation before it reaches the application callback. Revocation closes the broker/listener and terminates the worker.

The launcher is deliberately an injected platform adapter. This repository still needs a privileged, policy-controlled systemd/Guardian launcher that starts the process as `alpha-voice` with only `alpha-voice-transport`; a desktop process must not impersonate that account or use an unsafe setuid subprocess workaround. The desktop app also still needs to construct this host and route accepted transcript events into its conversation controller. Thus the coordinator is implemented and unit-tested, but end-to-end desktop microphone interaction is not yet enabled.

The input host now treats a PCM broker exception as a session failure: it closes the broker and listener, clears the in-memory consent flag, attempts Guardian consent revocation, and terminates the ASR worker. A post-launch state check also rejects a worker that races with broker failure. This cleanup path is covered by a dedicated failure-injection test.

### ASR launcher failure rollback

If the platform worker-launch adapter fails after the desktop PCM broker has been prepared, the input host now rolls back the whole attempted session: it marks the host failed, clears its in-memory consent and broker/thread/worker references, closes the broker/listener, joins the broker thread with a bounded wait, terminates any worker handle, and attempts Guardian consent revocation. A failure-injection test verifies that the listener is closed and consent revocation is requested. This is local rollback hardening; it does not implement the privileged systemd launcher or claim live microphone operation.

### Supplementary-group authentication for worker snapshot queries

The desktop-owned read-only Guardian snapshot query socket now authorizes the `alpha-voice` worker using the kernel-reported primary or supplementary group credentials. This is required because the worker's primary group is `alpha-voice`, while `alpha-voice-transport` is deliberately supplementary. The server uses Linux `SO_PEERGROUPS` when the primary GID does not match and fails closed if the kernel cannot provide a valid group list. It does not trust group claims supplied in the request. Tests cover supplementary-group acceptance, missing membership, unavailable peer-group evidence, and malformed credential data.

### Transcript delivery revocation boundary

The desktop ASR input host now serializes transcript delivery with consent revocation and stop operations. A transcript is delivered to the application only while the host remains in `LISTENING` with its explicit listen consent active; late worker callbacks are discarded after authority withdrawal. The transcript JSON parser rejects duplicate keys and non-finite constants, requires an exact integer generation, caps text at 4,000 characters, rejects NUL characters, and retains the existing session/generation/duration checks. This protects the application boundary against stale or ambiguous worker output; it does not replace Guardian's PCM authorization or establish a privileged launcher.

### Restricted systemd worker launcher (staged)

Added `alpha_systemd_asr_worker_launcher.py`, a fail-closed adapter that permits only the fixed `/usr/lib/alpha/alpha_voice_asr_worker.py` executable and validates the complete argument set and provisioned `alpha-voice` UID/GID plus `alpha-voice-transport` GID. It requests a transient system service with `NoNewPrivileges`, `PrivateDevices`, read-only system/home protections, AF_UNIX-only networking, empty capability sets, a restrictive umask, and a one-hour runtime ceiling. It never uses a shell or falls back to running the worker as the desktop user. The adapter is staged in the OS overlay and has mocked unit tests in CI. **It is not yet wired into `AlphaVoiceInputServiceHost` or enabled by a polkit rule**; actual systemd authorization and stop behavior must be validated on an installed system before microphone input can be called operational.

The transient ASR unit now additionally applies a private network namespace (the worker only needs filesystem AF_UNIX sockets), PID-only process visibility, namespace restrictions, a system-service syscall allowlist, native syscall architecture, and bounded resources (`MemoryMax=4G`, `CPUQuota=400%`, `TasksMax=64`, `LimitNOFILE=256`). These controls are unit-tested. This remains a staged launcher, not a production authorization policy: unrestricted `systemd-run` must not be granted to the desktop user, and a narrowly scoped root-owned launch broker or fixed service-template authorization is still required before wiring it into the desktop host.
