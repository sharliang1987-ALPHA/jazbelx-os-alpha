# ALPHA Voice Service Host — V0.1

## Scope
AlphaVoiceServiceHost composes the existing GuardianUnixIPCServer, GuardianEventAdapter, GuardianTTSRevocationRegistry and AlphaVoicePlaybackController. It owns the IPC server thread and playback controller lifecycles for one process.

## Startup
The caller supplies:
- a GuardianEventAdapter backed by the same GuardianVoiceGate used by the VoiceSessionCoordinator;
- the same GuardianTTSRevocationRegistry used by VoiceSessionCoordinator;
- an absolute socket path in a private directory owned by the service UID;
- the expected Guardian producer UID and, optionally, GID.

start() binds the private Unix socket before starting the accept thread. If bind or thread startup fails, the host enters FAILED and no playback can be started. The existing IPC server enforces SO_PEERCRED, bounded frames, strict JSON decoding and event freshness/order through GuardianEventAdapter.

## Playback
start_playback() accepts an already-created VoiceSynthesisSession and an AudioOutputPump. The controller is registered in the shared revocation registry before audio starts. A verified Guardian event is applied by GuardianEventAdapter first (invalidating authorization and interrupting expression sessions), then the registry revokes the synthesis session and playback controller. The controller aborts the sink and closes the session.

## Shutdown
close() first closes the IPC ingress, then closes active playback controllers, and joins the IPC thread with a bounded timeout. It is idempotent. A thread that does not stop within the bound leaves the host in FAILED rather than claiming a clean shutdown.

## Security and deployment boundary
This host does not create or authenticate Guardian snapshots, start a Guardian daemon, observe actual microphone/speaker permissions, choose or load a TTS model, or instantiate itself from assistant_app.py. The service bootstrap must inject snapshots from a trusted Guardian state source; stale, missing or unhealthy snapshots remain denied by GuardianVoiceGate. The configured expected UID must identify the trusted Guardian producer. A shared account is not sufficient isolation by itself.

This module is not yet installed as a systemd service or wired into the live ISO. It has no production socket path, Guardian daemon unit, hardware permission provider, or real audio-device validation. Tests use a temporary Unix socket and fake TTS/audio components.


## Guardian snapshot IPC integration

The host can now optionally own both Guardian ingress sockets. Configure
`snapshot_socket_path` and a `GuardianVoiceSnapshotStore` together; supplying
only one is rejected. The existing event socket remains dedicated to verified
revocation/device events. The snapshot socket uses the separate
`GuardianSnapshotUnixIPCServer` protocol.

Both sockets are bound before the host transitions to RUNNING. Their serving
threads are started under the same lifecycle and both sockets are closed and
joined during shutdown. If either bind fails, startup rolls back both sockets.
The host exposes the configured store as the callable `snapshot_provider`
for construction of `AlphaVoiceResponseBridge` and `VoiceSessionCoordinator`.
Accessing that property without snapshot IPC configuration fails closed.

When snapshot IPC is configured, start_playback also requires that a fresh
snapshot is currently available. The response bridge/coordinator must still
use the same host.snapshot_provider callable so that GuardianVoiceGate rechecks
the current state during synthesis. The host does not create a bridge or
coordinator automatically, and does not manufacture snapshots.

Tests cover dual-socket startup/shutdown, live local snapshot delivery, the
callable provider, and rejection of partial configuration. They use a local
test process and synthetic state; no production Guardian daemon or device
observer is included.
