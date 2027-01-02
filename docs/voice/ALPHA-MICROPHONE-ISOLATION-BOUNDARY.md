# ALPHA microphone isolation boundary

Status: architecture constraint identified; implementation remains fail-closed.

## Current topology

The current input path has two different identities:

- `PipeWireAudioInputCapture` launches `pw-cat` from the desktop-session process. It requires the desktop UID/GID because it connects to that user's PipeWire runtime socket.
- `AlphaSystemdASRWorkerLauncher` runs the ASR worker as the dedicated non-login `alpha-voice` account with only the `alpha-voice-transport` supplementary group.
- PCM crosses from the desktop capture process to the ASR worker through the authenticated Unix-socket broker. The worker does not open the microphone directly.

This separation protects the ASR worker, but it does not isolate the microphone capture client from other processes belonging to the same desktop UID.

## Security consequence

`GuardianPipeWireClientPolicy` currently recognizes a configured worker UID from the trusted `pipewire.sec.uid` / `pipewire.sec.gid` properties. That policy cannot authorize the existing desktop-owned `pw-cat` capture process: it has a different UID. Replacing the worker UID with the desktop UID would authorize every PipeWire client sharing that UID and is therefore not an acceptable fix.

PipeWire also exposes protocol-supplied, read-only client identity properties including `pipewire.sec.pid`. The policy layer now has an exact-process capture authorization primitive: it requires both the expected desktop UID and the exact PID from a trusted Guardian/launcher binding, then applies the fresh LISTEN gate. A different process under the same desktop UID is rejected. Application labels such as `application.name` and `application.process.binary` are not security identities.

This is only a policy primitive. The expected PID is not yet delivered through a production Guardian binding, and no WirePlumber hook currently calls it. PID reuse and process replacement must be handled by the live session/generation binding before this can be enabled.

## Required integration contract

Before microphone capture can be enabled in production:

1. Bind the capture client to a process identity that is distinct from ordinary desktop applications, or replace the current capture topology with an equivalent OS-mediated capability.
2. Make the PipeWire connection available to that isolated capture client without granting the desktop UID or unrelated applications access to the microphone.
3. Have Guardian publish a short-lived, session- and generation-bound authorization for the exact trusted capture identity. WirePlumber must consume that authorization through a supported access-policy integration; a static UID allowlist alone is insufficient.
4. On consent revocation, session loss, stale snapshot, capture-process exit, or Guardian failure, remove source-node permissions and terminate capture. The default must remain deny.
5. Keep the ASR worker isolated and retain the authenticated PCM transport. Do not add the worker to the desktop user's `audio` or `alpha-guardian` groups.
6. Prove both sides in a real PipeWire session: ALPHA capture succeeds only while authorized, and an unauthorized process under the same desktop account cannot capture. Verify revocation while streaming, not only before startup.

## WirePlumber / portal notes

WirePlumber 0.5 uses the `select-access` event and permission-manager model. A Lua hook is an enforcement integration point, not proof that the current capture process has been identified or that Guardian consent is being consulted. The hook must use protocol-supplied identity and a trusted, revocable authorization source.

Do not assume that the XDG Screencast portal is a general microphone-permission API. Do not add a speculative Audio portal dependency or enable global microphone denial until an end-to-end ALPHA capture path and recovery path are available.

## Current operational status

- Microphone OS permission: not established; Guardian remains fail-closed.
- WirePlumber ALPHA enforcement hook: not installed.
- Desktop-to-ASR PCM broker: implemented, but not validated with real hardware.
- ASR model: optional download and marked `candidate-not-production-approved`.
- Bootstrap composition of input host and conversation coordinator: not yet connected.
- No automatic listening; explicit consent remains mandatory.

This note records the architectural blocker so future work does not weaken the sandbox or confuse ASR-worker isolation with microphone-capture isolation.
## Capture child identity verifier

A read-only GuardianCaptureProcessVerifier primitive now verifies the pw-cat child against context that must come from Guardian: the authenticated desktop peer PID/UID and the already-resolved logind session ID. It checks direct parentage, effective UID, the resolved executable, the raw-record command shape, session cgroup membership, and stable /proc start time. Revalidation rejects a changed process identity or PID reuse.

This verifier is not yet connected to the session IPC protocol, the capture lifecycle, the snapshot publisher, or the WirePlumber policy hook; it is not installed in the runtime image and does not authorize capture by itself. The next integration must pass only the kernel-authenticated peer credentials and Guardian-resolved session, persist the returned process identity against the active generation, and invalidate it on stop/revocation/session loss. Until then, production microphone access remains disabled.
