# ALPHA Guardian → TTS worker revocation binding — V0.1

## Flow
The Guardian Unix IPC server authenticates its peer with Linux SO_PEERCRED, parses a bounded event and passes it to GuardianEventAdapter. Only after the adapter validates source, sequence, generation and freshness does the optional verified-event callback run. Configure that callback with GuardianTTSRevocationRegistry.

The registry maps an audio session ID to its active TTS worker supervisor. A session-scoped event calls revoke() on that session's worker. A global event calls revoke() on all registered workers. Registrations are removed before process termination, and a new worker can be registered only after the host has established a fresh authorized session.

## Failure semantics
The registry attempts all selected revocations and reports a failure if any worker's revoke() raises. The IPC response is then rejected; the already-accepted Guardian event has nevertheless invalidated the voice gate and interrupted the corresponding audio session. The host must treat a revocation error as a critical degraded state and must not start replacement workers until it has reconciled process state.

## Trust boundary
The callback must be wired only to GuardianUnixIPCServer's post-authentication on_verified_event hook. Never call the registry with untrusted JSON or directly supplied session identifiers. SO_PEERCRED validates the local peer UID/GID; it does not prove the peer binary is genuine. Service-account and socket-directory protections remain mandatory.

## Scope and limitations
This binds the existing Guardian IPC receiver to the existing TTS worker supervisor API. It does not create the Guardian daemon, device monitor, OS permission provider, systemd unit, or a production service bootstrap. It does not claim physical microphone/speaker revocation or validate real TTS synthesis.
