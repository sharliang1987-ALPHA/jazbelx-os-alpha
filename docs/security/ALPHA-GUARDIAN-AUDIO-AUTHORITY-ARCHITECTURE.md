# ALPHA Guardian — audio authority architecture

**Status:** Architecture decision; implementation not yet present  
**Scope:** Microphone capture, speech output, renderer access, consent, and revocation  
**Branch:** `feat/alpha-digital-human-3d-v0.1`

## Decision

Do not turn the existing voice capability aggregator into an authority. It is a mapper from trusted policy inputs plus PipeWire availability into the existing `GuardianVoiceSnapshot` contract. It must never create consent, infer permission from device presence, or accept a user-interface boolean as proof of authorization.

The production authority must be a separately supervised Guardian service with an operating-system identity distinct from the unprivileged ALPHA desktop process. The service is the only permitted publisher of voice authority snapshots and revocation events.

## Existing boundary

The repository currently contains:

- A PipeWire probe that observes source and sink node availability.
- A capability aggregator that combines those observations with a caller-supplied `GuardianVoiceAuthorityState`.
- A snapshot store and Unix-socket receiver that check kernel peer credentials, message shape, sequence, generation, and freshness.
- A voice gate and event adapter that fail closed and interrupt sessions on revocation.
- A desktop voice controller that can use an injected runtime factory.
- A peer-authenticated session request IPC component that reads PID/UID/GID from `SO_PEERCRED`, checks the configured socket group against the primary GID or kernel-reported supplementary groups via Linux `SO_PEERGROUPS`, permits `bind`, `revalidate`, `grant_consent`, and `revoke_consent` only for the same kernel-authenticated peer, and resolves/revalidates that peer against an active local logind session. If supplementary group data is unavailable or malformed, the request is denied. It is started by the staged Guardian session-authority daemon; its consent operations are lifecycle state transitions, not proof of a trusted human interaction or OS-level permission.

The repository does not yet contain a trusted consent UI, a production Guardian voice-snapshot publisher, or a proven operating-system enforcement path for microphone access. The packaged service identity and session-request socket wiring are staged and statically/CI validated, but the installed first-boot lifecycle remains pending. A reusable session liveness monitor component now periodically revalidates a bound kernel peer and revokes the lifecycle on disappearance or monitor errors; it is not yet started by a production daemon. The session-request IPC server exposes the currently bound PID/UID pair and accepts revalidation and consent transitions only from that same peer, allowing the daemon to compose the monitor with the IPC server and clear the binding on revocation. A new integration test exercises this exact IPC-to-monitor composition, including stale-peer cleanup and a subsequent bind; passing CI for this test does not establish a packaged or production daemon. The desktop entry point does not inject a runtime factory.

## Threat model and trust boundaries

Treat the following as untrusted inputs:

- A desktop process asking to enable voice.
- A UI checkbox or client-provided `user_consent` value.
- PipeWire device discovery results.
- A snapshot received from a process that has not passed transport authentication.
- A previously authorized snapshot after its expiry, session end, or revocation.

A valid authority decision must be derived by Guardian from a live local user session, an explicit user authorization interaction, current service health, and the effective access-control state. The publisher must not accept a client-supplied assertion that consent or permission is already granted.

## Proposed authority service

### 1. Service identity and lifecycle

- Run Guardian as a dedicated, non-login system service identity, separate from the ALPHA desktop UID and ordinary user processes.
- Supervise it with systemd and apply filesystem, device, capability, and syscall restrictions appropriate to the selected audio backend.
- Create runtime sockets beneath a root-owned, non-group/world-writable directory such as `/run/alpha-guardian/`.
- Set socket ownership and mode explicitly. The ALPHA voice host must pin the expected Guardian UID; it must not accept the desktop UID as the publisher.
- Fail closed if the service identity, runtime directory, socket ownership, or expected peer credentials cannot be verified.

The exact UID/GID, unit hardening options, socket ACL, and package paths must be selected against the final Debian image and tested in the image build. They are intentionally not guessed in this architecture record. The current session-request IPC component also rejects a symlink at the socket's immediate parent path; production provisioning must still ensure every ancestor is service-controlled and immutable to the desktop user.

### 2. Consent and session binding

- Resolve the requesting process to its active local logind session using kernel-provided sender credentials; do not trust a session ID supplied by the client.
- Require an explicit, resource-specific authorization interaction for microphone capture and speech output. Consent must be scoped to the active user session and purpose.
- Default to denied. Do not restore microphone consent across reboot or a new login session.
- Record grant time, session identity, resource, policy generation, and expiry in Guardian-owned state.
- A user denial, logout, session lock where policy requires suspension, service restart, or explicit revocation must invalidate the grant.
- A new grant must advance the Guardian generation. Old snapshots and replayed grants must remain unusable.

The trusted interaction mechanism must be selected and implemented with the desktop security model. A client-provided boolean, ordinary application dialog without an authenticated service decision, or cached test fixture is not sufficient proof.

### 3. Operating-system enforcement

A Guardian snapshot is a policy signal; it does not, by itself, prevent an arbitrary process under the same user account from opening a PipeWire capture stream.

Before microphone permission can be marked effective, the implementation must demonstrate an enforcement mechanism that prevents unauthorized capture outside the ALPHA voice path. Evaluate the deployed PipeWire/WirePlumber policy and process isolation model, including whether a dedicated sandboxed voice worker identity is required.

For speech output, route playback through the supervised ALPHA output worker and enforce the Guardian gate before synthesis and before PCM delivery. Device availability remains a separate observation from permission.

If the selected PipeWire policy cannot enforce the required boundary, keep microphone capture unavailable rather than reporting a permission that is only advisory.

### 4. Authenticated publication

- Guardian alone publishes authority snapshots and revocation events.
- The receiver authenticates the kernel peer credentials before decoding and accepting a message.
- The expected peer UID must be the dedicated Guardian service UID, not merely the current desktop user.
- Keep bounded framing, strict schema validation, monotonic sequence and generation checks, freshness limits, and fail-closed behavior.
- Do not treat `SO_PEERCRED` as authentication of an arbitrary executable. Its security value depends on the dedicated service UID and protected runtime socket.
- Snapshot fields must be computed by Guardian. PipeWire discovery may update availability fields only; it must never elevate consent or permission.

### 5. Revocation behavior

Revocation must invalidate the snapshot before returning success, interrupt active sessions, stop PCM delivery, cancel pending synthesis where possible, and publish a new generation. A missing, stale, malformed, or unreachable authority must disable voice rather than preserve the last positive grant.

## Implementation sequence and acceptance gates

1. **Platform inventory:** identify the exact Debian packages, PipeWire/WirePlumber versions, logind session API, service manager layout, and current user-session model in the image.
2. **Enforcement proof:** demonstrate, with a negative test, that an unauthorized process cannot capture microphone audio. Do not proceed to granting microphone permission until this passes.
3. **Guardian service:** implement the dedicated service identity, lifecycle, policy state machine, session binding, and resource-specific consent/revocation API.
4. **Publisher integration:** connect the service to the existing snapshot and event IPC contracts; pin the dedicated UID and test forged, replayed, stale, and cross-session messages.
5. **Voice runtime bootstrap:** package the TTS/output worker and inject the runtime factory only after all previous gates pass.
6. **End-to-end validation:** test grant, denial, revoke during capture/playback, logout, service crash/restart, device loss, and unauthorized peer attempts on a real Linux session and in the target image.

## Release criteria

The `voice_io` capability must remain `planned` until all of the following are true:

- Guardian is a packaged, supervised service with a dedicated identity.
- Explicit consent is bound to a verified local session and resource.
- Microphone access has a demonstrated OS-level enforcement boundary.
- Snapshot and event publication accept only the dedicated Guardian peer.
- Revocation stops active audio and invalidates prior generations.
- The desktop entry point creates the real runtime through a production factory.
- Unit, integration, negative-security, and target-image tests pass.

No implementation or runtime readiness is claimed by this document.

## Composed session-authority service status

The branch now contains `guardian_authority_service.py`, a composition root for the existing session-authority components. It reserves a durable process generation, starts the lifecycle in the ready state, binds the authenticated desktop session-request socket, and starts the independent liveness monitor. The monitor reads only the server's kernel-authenticated active peer and clears that peer after session loss. Shutdown stops monitoring, revokes/unbinds the session, closes the socket, joins the server thread, and transitions the lifecycle to stopped.

The composition root requires explicit `socket_path`, `generation_state_path`, `expected_uid`, and `allowed_gid` inputs. It does not create the state directory, choose account IDs, provision groups, create a systemd unit, or launch itself at boot. A failed startup is marked failed and does not replace a pre-existing socket path.

This is a tested-in-CI candidate component, not a production Guardian daemon. The service identity and runtime-directory provisioning, desktop group membership, systemd supervision, consent UI/API, publication into the voice host, and PipeWire enforcement remain unimplemented release gates. No audio capability should be marked operational from this composition alone.

### 6. Daemon entry point and deployment contract

The branch also contains `guardian_authority_daemon.py`, a signal-aware process entry point for the composed service. It accepts only four explicit environment values:

- `ALPHA_GUARDIAN_SOCKET`: absolute AF_UNIX socket path.
- `ALPHA_GUARDIAN_GENERATION_STATE`: absolute durable generation-state path.
- `ALPHA_GUARDIAN_DESKTOP_UID`: decimal UID authenticated at the session-request socket.
- `ALPHA_GUARDIAN_ACCESS_GID`: decimal primary or kernel-reported supplementary GID authorized for the socket.

Missing, relative, signed, or malformed values are rejected. The entry point does not choose IDs, create directories, modify desktop group membership, or configure systemd. It handles SIGTERM/SIGINT by closing the composed service and restoring prior signal handlers.

The current live-build tree has a Calamares `users.conf` with a fixed `defaultGroups` list and a system preset that enables only the update-check timer. It does not yet provision the Guardian access group, configure the desktop user's membership, install the daemon modules into the target filesystem, or enable a Guardian system service. Therefore the entry point is not yet launchable from the installed ALPHA OS image. Deployment must be implemented only after the Calamares target-user/group lifecycle and module installation paths are verified together; do not hard-code UID 1000 or GID 991 from test fixtures.

### 7. Debian installation wiring (staged; runtime verification pending)

The Calamares target now creates the `alpha-guardian` system group before the selected desktop account is created, and adds that account to the group. The ISO overlay stages the Guardian Python modules under `/usr/lib/alpha/guardian`, provisions the unprivileged `alpha-guardian` service identity through systemd-sysusers, installs a hardened `alpha-guardian.service`, and enables it offline in the installed target.

The daemon no longer requires a guessed numeric desktop UID or group GID. It resolves the GID by the configured group name and resolves the desktop UID from that group's actual supplementary member list. It fails closed unless exactly one non-service account is present. The service identity itself is excluded from desktop-peer selection.

Static CI verifies Calamares ordering, the group and user policy, systemd unit hardening, and byte-for-byte equality between staged runtime modules and their authoritative source files. These checks do not prove first boot. A disposable-disk install and QEMU boot must still confirm that systemd-sysusers creates the service account, the selected user's supplementary membership is preserved, the runtime directory meets the IPC server's ownership/mode contract, and the daemon successfully binds and resolves the live logind session. Until that test passes, the service is staged but not declared operational.

### 8. Session-scoped consent IPC (implemented; trusted UI pending)

The session-request protocol now accepts two additional operations after a successful bind:

- `grant_consent` with an exact, bounded, duplicate-free resource list drawn from `microphone`, `speaker`, and `renderer`.
- `revoke_consent` with no caller-supplied fields.

Both operations require the same kernel-authenticated PID/UID peer that owns the active binding. The server revalidates that peer against logind immediately before the transition; if the session has disappeared, it clears the binding and rejects the request. The client cannot supply PID, UID, session ID, permission booleans, or extra JSON keys. The coordinator delegates the state transition to the lifecycle, which advances its generation and clears consent on revocation.

The desktop-side `guardian_session_request_client.py` now implements the same bounded newline-delimited protocol without accepting caller-supplied identity or session fields. Its source is staged into `/usr/lib/alpha/` and checked for exact source/overlay equality. A Linux socket integration test exercises bind, consent grant, and revocation through the client against the real AF_UNIX server, including kernel-derived peer credentials. This is still not a trusted consent experience: a future desktop consent UI must explicitly explain each resource and call `grant_consent` only after a deliberate user action. The daemon currently has no publisher wired to this lifecycle, so the operation does not yet produce a trusted voice snapshot. `GuardianOSPermissionEvidence` remains a separate required input, and no OS-level microphone permission is inferred from the grant. The staged runtime copies of the coordinator and IPC server must match their authoritative source files; CI must validate both the IPC tests and staging equality.

### 9. Microphone PCM capture boundary (implemented; ASR and desktop wiring pending)

`tools/alpha-agent/pipewire_audio_input_capture.py` adds a bounded PipeWire capture primitive. It launches `pw-cat` in raw 16 kHz mono PCM16 record mode, requires a fresh authenticated Guardian snapshot with `LISTEN` authorization before launch and before every read, and enforces chunk, total-byte, and session-duration budgets. Guardian denial, process failure, stream EOF, and budget violations stop capture and fail closed.

The component is capture-only: it does not perform speech recognition, persist audio, or claim that device presence is OS permission. It is not yet staged into the installed image or connected to `assistant_app.py`; a trusted snapshot publisher, platform permission evidence, a speech-recognition worker, and a consent-driven desktop lifecycle remain required before microphone interaction can be called operational.

### 10. Desktop-to-Guardian snapshot socket directory (implemented; runtime wiring pending)

The desktop snapshot ingress must be created by the desktop user, while the
Guardian system service connects as the dedicated `alpha-guardian` account.
The image now provisions `/run/alpha-voice` as a root-owned sticky directory
(mode `01777`). The desktop user creates only its own UID-named child,
changes its group to `alpha-guardian`, and restricts it to mode `0710`.
Guardian can traverse that child through group execute but cannot list or
modify it. The desktop snapshot server creates the socket there, assigns the
Guardian group, and applies mode `0660`.

The helper rejects a non-sticky or incorrectly owned runtime root, symlink
children, another user's UID, and pre-existing child directories with incorrect
owner/group/mode. It does not create permissions or consent. The publisher's
optional `SO_PEERCRED` UID pinning separately verifies that the connected
snapshot socket is owned by the expected desktop account.

The Guardian daemon now composes the lifecycle adapter and durable snapshot
publisher, pins the desktop socket UID with `SO_PEERCRED`, and publishes after
bind, consent, revocation, and session-loss transitions. Its system-service
context deliberately reports microphone, speaker, and renderer OS permission
as unavailable; it does not inspect the user's PipeWire session or infer
permission from device discovery. The desktop host source now provisions the
private directory before binding the snapshot ingress. The complete desktop
host/application wiring and real hardware permission provider remain pending.

### 11. Desktop voice bootstrap, explicit consent, and snapshot revocation

The ALPHA Assistant entry point now supplies a fail-closed voice bootstrap
factory. It requires an explicit `/etc/alpha/voice.conf` configuration, an
existing local Piper ONNX model, the isolated worker entry point, the Piper
runtime dependency, PipeWire, and the Guardian access group. Missing
configuration or dependencies leaves the assistant in text-only mode.

The runtime binds the current desktop session through the Guardian request
client. The voice-output control is enabled only if a fresh authenticated
Guardian snapshot reports speaker and renderer permission plus device
availability. Enabling the control requests explicit `speaker` and
`renderer` consent; disabling it revokes that consent. The runtime refuses
spoken output unless Guardian confirms the consent.

The desktop event socket now uses the Guardian group (mode `0660`) when a
group is configured. Both desktop sockets are created only after the private
per-UID runtime directory has been provisioned. On every authenticated
Guardian snapshot, the desktop host immediately revokes all TTS workers and
stops playback controllers if Guardian health, consent, speaker permission,
speaker availability, renderer permission, or renderer availability is lost.
The trusted snapshot is committed before the interruption callback runs, so
the voice gate independently denies any subsequent chunk even if a worker
interruption callback reports an error.

The production Guardian service still supplies unavailable OS-permission
evidence by design. Therefore the UI remains disabled until a trusted platform
permission provider is implemented and deployed. The bootstrap is not evidence
that Piper is installed or that a model is present; those are deployment
requirements. Microphone capture and ASR are not connected to the assistant.

### 12. Desktop peer identity correction and platform inventory

The desktop voice bootstrap now resolves the dedicated `alpha-guardian`
service account and group by name. It rejects a missing account, a Guardian UID
equal to the desktop UID, or a service account whose primary GID does not match
the Guardian group. The snapshot store and both desktop IPC ingress servers pin
the expected publisher UID to the dedicated Guardian service UID. The desktop
UID remains the owner of its per-user runtime directory and the expected server
UID checked by the Guardian-side snapshot publisher. These are opposite sides
of the local socket connection and must not be interchanged.

Unit tests cover successful identity resolution and reject UID collision and
primary-group mismatch. The authoritative bootstrap source and its installed
overlay copy are synchronized.

The current Debian package manifest explicitly includes `pipewire`,
`pipewire-pulse`, `pipewire-bin`, and `wireplumber`. It does not explicitly
declare `xdg-desktop-portal` or a portal backend, and no ALPHA WirePlumber
policy configuration is currently staged. The Guardian system unit has
`PrivateDevices=true` and `ProtectHome=true`; therefore its system-service
process is intentionally unable to inspect the desktop user's PipeWire
runtime or home state. This is why the daemon's permission provider remains
fail-closed and its PipeWire probe remains unavailable.

The next enforcement gate is not to weaken Guardian's systemd sandbox or to
turn a `pw-dump` node count into permission. It is to select and test a
session-scoped WirePlumber policy that restricts microphone capture to the
supervised ALPHA worker boundary, and separately validate the permitted output
path. A negative test must demonstrate that an unauthorized process cannot
open microphone capture before Guardian can publish microphone permission as
true. Until that proof exists, microphone permission remains false.

### 13. PipeWire peer identity contract (pre-enforcement)

The WirePlumber 0.5.19 access-control design is based on per-client,
per-object PipeWire permissions. PipeWire's `pipewire.sec.uid` and
`pipewire.sec.gid` are protocol-populated peer credentials and are marked
read-only; application labels such as `application.name` are not suitable
security identities. The new source contract
`guardian_pipewire_client_policy.py` accepts only the `pipewire.sec.*`
credentials and requires the dedicated voice-worker UID plus a fresh
Guardian snapshot authorizing the requested LISTEN or SPEAK action.

This module is a testable authorization contract, **not** a WirePlumber hook
and does not yet enforce PipeWire permissions. It is deliberately not copied
into the system image or enabled as a policy. The CI tests prove that spoofed
application names, missing credentials, a different UID, stale snapshots, and
missing microphone consent/permission are rejected.

The next implementation boundary is process isolation: the microphone capture
worker must run under a dedicated non-login `alpha-voice` system UID, with a
narrowly provisioned connection to the logged-in user's PipeWire socket.
Guardian must be the only component allowed to start and terminate that worker.
Only after that boundary exists can a WirePlumber 0.5.19 `select-access`
hook safely grant `Audio/Source*` object permissions to the authenticated
`pipewire.sec.uid` and deny them to ordinary desktop clients. A simple
`application.name` or `application.process.binary` match is explicitly
prohibited because those labels are client-controlled.

No global microphone-deny policy is enabled yet: doing so before the isolated
worker and its PipeWire socket access are deployed would disable microphone
capture for ALPHA and other desktop applications without providing a working
authorized path. Guardian's production OS-permission evidence therefore
remains false until both the positive ALPHA capture test and negative
unauthorized-client capture test pass on a real PipeWire session.

### 14. Dedicated voice-worker account provisioned (socket access not enabled)

A separate `alpha-voice` system account and primary group are now provisioned
through `systemd-sysusers`. The account has `/usr/sbin/nologin`, a
`/nonexistent` home, and receives no supplementary `audio`,
`alpha-guardian`, or desktop-user groups. The provisioning test creates the
Guardian and voice accounts in a temporary root, checks their passwd/group
records, and verifies that `alpha-voice` is not a member of the audio or
Guardian groups. The check is part of ALPHA TTS Worker CI.

This is only the first isolation prerequisite. No capture process is yet
launched under `alpha-voice`; the existing `pw-cat` capture helper runs in
its caller's security context. The new account intentionally has no access to
the desktop user's PipeWire socket. Do not add it to the global `audio`
group or loosen the per-user runtime directory permissions as a workaround.

Before implementing the worker launcher, the design must establish a narrow,
session-bound transport to PipeWire that does not grant the worker general
access to the desktop user's runtime directory or unrelated session services.
The corresponding WirePlumber policy must authenticate the peer UID and apply
Guardian's current microphone authorization to source-node permissions. Until
that transport and both positive/negative live-session tests exist, the
microphone capability remains unavailable in production.

### 15. Capture process identity precondition

The PipeWire PCM capture primitive now supports an optional strict process
identity contract: when configured with `required_uid` and `required_gid`,
it checks the effective UID and primary GID before launching `pw-cat`. It can
also reject explicitly forbidden supplementary group IDs. A mismatch aborts
before any capture subprocess is created. Unit tests cover the authorized
identity, a wrong effective UID, and a forbidden supplementary group.

The updated module is staged at
`/usr/lib/alpha/pipewire_audio_input_capture.py` in the desktop image. This
does not mean the application has begun using it: the desktop runtime factory
does not yet construct or start a microphone capture worker, and no deployed
configuration currently supplies the required identity values. The optional
identity check is therefore a hardened primitive, not an active system-wide
restriction.

The next integration must provision and resolve the `alpha-voice` UID/GID,
launch the capture process under that identity, and establish a session-bound
PipeWire socket transport. The service must pass those resolved identity values
to the capture primitive. Until then, the microphone remains unavailable to
ALPHA and Guardian's OS-permission evidence must remain false.

### 16. Mandatory process identity at capture construction

The PCM capture constructor now requires both `required_uid` and
`required_gid`; there is no unbound/default identity mode. Every capture
start checks effective UID, effective primary GID, and any configured
forbidden supplementary groups before `pw-cat` can be spawned. The desktop
image copy is synchronized to the same source revision.

This is a fail-closed API contract, not yet a live runtime integration:
`alpha_voice_bootstrap.py` does not currently construct a microphone capture
instance or resolve the `alpha-voice` account for it. Consequently there is
no active microphone worker and no claim of effective isolation. The next
integration must resolve the provisioned account at runtime, create the
worker under that identity, and supply the resolved UID/GID to this mandatory
constructor. If it cannot, capture must remain disabled.

### 17. Runtime validation of the isolated worker account

The desktop bootstrap now resolves `alpha-voice` by account and group name
rather than assuming numeric IDs. It validates that the account is distinct
from the desktop UID, has `alpha-voice` as its primary group, uses
`/nonexistent` and `/usr/sbin/nologin`, and is not a member of the
`audio` or `alpha-guardian` groups. The bootstrap module is synchronized
into the desktop image and dedicated unit tests cover valid identity,
desktop-UID collision, invalid login shell, and privileged supplementary
membership.

This helper is not yet called by `create_voice_runtime`, because no
microphone worker is started by that runtime today. It establishes the
validated identity-resolution primitive only. A later launcher must consume
the returned UID/GID and ensure the capture subprocess actually runs with
those credentials before enabling capture.

### 18. Guardian PCM transport framing (codec and receiver validation)

A bounded PCM frame protocol is now available in
`guardian_pcm_transport_protocol.py` and staged in the desktop image. Each
frame carries a session identifier, Guardian generation, strictly increasing
sequence number, monotonic capture timestamp, PCM sample rate, channel count,
encoding marker, and a bounded payload (maximum 64 KiB). The decoder rejects
duplicate JSON keys, unknown/missing fields, malformed lengths, unaligned
16-bit PCM, and trailing bytes. The receiver validator binds a stream to one
session and generation and rejects replay, stale frames, and timestamps beyond
the configured future-skew tolerance.

This is only a framing/validation primitive. It does not create an AF_UNIX
socket, authenticate peer credentials, acquire PipeWire, launch the
`alpha-voice` process, or deliver microphone samples. The future broker must
authenticate its client with kernel peer credentials before decoding frames,
re-check Guardian authorization for each bounded read, and terminate the
stream on revocation or generation change. No microphone capture is enabled
by this change.

### 19. Authenticated PCM stream receiver

The isolated receiver now has a dedicated AF_UNIX stream adapter,
`guardian_pcm_stream_receiver.py`. On connection it obtains peer credentials
from the kernel using `SO_PEERCRED` and rejects any broker UID other than the
configured desktop UID. It reads one bounded frame at a time, enforces the
protocol's header and payload limits, validates session/generation/sequence
and freshness, and closes the stream on any protocol or authorization error.

Guardian authorization is checked both before beginning a frame read and
again after the complete frame has been received and validated. The second
check discards a frame if consent or session authority is revoked while bytes
are in transit. The receiver is staged in the desktop image and has tests for
peer UID denial, replay, successful frame delivery, and revocation during
receive.

This is the receiving endpoint primitive only. No broker-side PipeWire capture
loop, socket listener lifecycle, systemd sandbox, or end-to-end worker launch
has been wired yet. The current implementation also relies on the socket
filesystem ACL to constrain who can connect; SO_PEERCRED independently
authenticates the connecting process UID. This must be paired with a broker
that owns the socket and an explicit socket-directory policy before activation.

### 20. Session-side PCM broker sender

A sender-side primitive is now implemented as `guardian_pcm_stream_broker.py`.
It is intended to run in the logged-in desktop session, where the user's
PipeWire endpoint is available, while the receiving process remains the
isolated `alpha-voice` worker. The broker authenticates the connected
consumer using kernel `SO_PEERCRED` and requires the configured worker UID.
It obtains a trusted Guardian snapshot and authorizes LISTEN before capture,
then obtains and authorizes a second snapshot immediately before transmitting
the PCM frame. Any changed snapshot, generation mismatch, oversized or
unaligned payload, or transport error closes the stream and stops capture.

The sender emits the existing bounded PCM protocol and is staged in the
desktop image. Tests exercise peer UID checks, valid PCM delivery through a
socket pair, generation changes, post-capture authorization changes, and
payload bounds.

This does not yet constitute a running broker service. A production
integration still needs a narrowly permissioned socket creation/connection
path between the desktop-session broker and the non-login worker, a worker
launcher that supplies the connected descriptor, actual OS microphone
permission evidence, and a real PipeWire hardware test. The current Guardian
service intentionally reports microphone permission/availability as false,
so the broker cannot start a real capture session on the present system.

### 21. Desktop PCM broker socket listener

A separate AF_UNIX listener primitive is now implemented in
`guardian_pcm_unix_listener.py`. It binds only beneath an existing
desktop-owned runtime directory whose group and mode are explicitly verified
(owner = current desktop UID, group = configured transport GID, mode = 0710).
The socket is created with exact owner/group and mode 0660, refuses to replace
an existing path, and removes only a socket it still owns. It supports bounded
accept timeouts and is staged in the desktop image with dedicated tests.

This listener is deliberately not activated or connected to the app yet. The
current `alpha-guardian` group is also used for Guardian authority IPC, so it
must not be reused as the PCM worker's transport group without a separate
security review: adding `alpha-voice` to that group could broaden access to
Guardian control sockets. Before enabling the listener, installer provisioning
must create a dedicated transport-only group containing the selected desktop
account and the `alpha-voice` worker, while keeping the Guardian authority
group separate. The desktop broker must also obtain a fresh Guardian snapshot
and use the existing SO_PEERCRED UID check on every accepted worker connection.

No worker service or microphone capture is enabled by this change.

### 22. Dedicated PCM transport group and runtime root

The installer now provisions `alpha-voice-transport` as a distinct system
group, separate from `alpha-guardian`. Calamares creates the transport group
inside the installed target before creating the selected desktop account and
adds that account to the transport group. The `alpha-voice` non-login
identity is provisioned separately by systemd-sysusers. Its eventual worker
unit must opt into the transport group with systemd's `SupplementaryGroups=`
directive; sysusers is not used to mutate supplementary membership. The worker
is not added to `audio` or `alpha-guardian`; the Guardian authority socket
group therefore remains isolated from PCM transport access.

A separate root-owned sticky runtime root, `/run/alpha-pcm`, is provisioned
through tmpfiles. The desktop account can create its UID-specific child and
assign that child to `alpha-voice-transport` for the broker socket listener.
The Guardian snapshot IPC continues to use its independent `/run/alpha-voice`
root and `alpha-guardian` access group.

Static validation now checks Calamares execution order, exact overlay/module
parity, systemd-sysusers account/group creation, and the distinct tmpfiles
runtime root. The system-account test verifies the dedicated transport group
is provisioned separately and rejects worker membership in either the desktop
`audio` group or the Guardian authority group. This is provisioning
only: no worker service is started, no broker is activated, and no microphone
permission is granted by this change. First-boot group resolution and a real
socket connection test in the installed target remain outstanding.

### 23. PCM UID-scoped runtime directory

The desktop-side PCM socket now has its own provisioning wrapper,
`guardian_pcm_socket_directory.py`. It reuses the existing hardened
UID-scoped directory contract but resolves the dedicated
`alpha-voice-transport` group and the separate `/run/alpha-pcm` sticky
runtime root. The resulting desktop-owned child is mode 0710 and group-owned
by the transport group; the listener creates its socket as 0660. The wrapper
and its tests are included in the image overlay and voice CI.

The listener's documentation and parent-directory error now explicitly refer
to the transport group, not `alpha-guardian`. The desktop broker can therefore
publish a socket accessible to a worker that is granted only the transport
group by its future systemd unit. That worker unit does not exist yet, and the
desktop application still does not start this listener or broker. This remains
a secured provisioning primitive, not an active PCM connection.

### 24. Authenticated PCM broker lifecycle coordinator

The desktop-side `guardian_pcm_broker_service.py` now coordinates the
previously separate Unix listener and PCM stream broker. It accepts one
connection at a time, checks kernel-reported `SO_PEERCRED` PID/UID/GID,
checks the current Guardian LISTEN authorization and generation, and only
then invokes the microphone capture factory. The broker repeats peer
authentication and checks Guardian authority both before capture and
immediately before releasing each PCM frame. A worker with an unexpected UID
or a denied/stale Guardian snapshot cannot cause the capture factory to run.

The service owns the active broker lifecycle, closes capture and the socket
when a session ends, and rejects concurrent workers. Four unit tests cover
authenticated startup, wrong-UID rejection before capture, Guardian denial
before capture, and service shutdown. The service is staged in the image
overlay and included in voice CI.

This coordinator is a lifecycle primitive, not yet an activated desktop
feature. No systemd worker unit, installed-target SupplementaryGroups
verification, desktop-app factory wiring, microphone OS permission evidence,
or physical microphone test has been delivered. The current test uses local
Unix socket credentials and a fake capture; it does not claim real hardware
capture or end-to-end spoken interaction.

### 25. Persistent PCM worker runtime

The new `guardian_pcm_worker.py` provides a single-use, persistent frame
consumer around `GuardianPCMStreamReceiver`. It delivers each already
authenticated, bounded and freshness-checked PCM frame to an injected
consumer, counts processed frames, and closes the receiver on stop, stream
failure, or consumer failure. It retains no audio itself and does not open
devices, grant consent, or implement speech recognition. The consumer callback
is the explicit future VAD/ASR integration seam.

Five tests cover authenticated frame delivery, consumer failure shutdown,
stop-before-run, single-use lifecycle, and invalid frame limits. The worker
module is staged in the image overlay and the tests are part of voice CI.

The systemd unit is intentionally still deferred: there is not yet a concrete
production consumer (VAD/ASR), nor an application-owned broker listener and
Guardian authorization callback that can be supplied to a worker entrypoint.
Starting a service that merely drains and discards microphone audio would
misrepresent progress and waste resources. The next integration step is to
implement the local streaming consumer contract and bind it to the desktop
session lifecycle; only then should a systemd worker unit be enabled.

### Additive consent for bidirectional voice

Guardian resource consent is additive within the same authenticated, bound desktop session. A first explicit grant can authorize a subset such as `speaker` and `renderer`; a later explicit grant can extend it with `microphone` without silently dropping the earlier resources or requiring a second session bind. Repeating a grant for resources already authorized is idempotent and does not advance the generation. Any global consent revocation still clears the complete resource set and advances the generation, invalidating prior snapshots and active voice work. This supports a future unified bidirectional voice consent flow while preserving explicit user action for each newly requested resource.
