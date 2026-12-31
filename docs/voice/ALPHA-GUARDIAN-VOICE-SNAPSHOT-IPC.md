# ALPHA Guardian Voice Snapshot IPC — V0.1

## Purpose
GuardianSnapshotUnixIPCServer receives capability snapshots from the Guardian producer over a local Linux Unix-domain stream socket and publishes them into GuardianVoiceSnapshotStore. It is separate from GuardianUnixIPCServer, which accepts revocation/device events. The two protocols have distinct schemas and socket paths.

## Wire protocol
One newline-delimited JSON envelope per connection:

```json
{
  "protocol": "alpha.guardian.voice-snapshot.v1",
  "sequence": 17,
  "snapshot": {
    "guardian_healthy": true,
    "user_consent": true,
    "microphone_permission": true,
    "microphone_available": true,
    "speaker_permission": true,
    "speaker_available": true,
    "renderer_permission": true,
    "renderer_available": true,
    "captured_monotonic_ms": 123456789,
    "generation": 4
  }
}
```

The envelope and snapshot require exact field sets. Duplicate keys, unknown fields, wrong protocol version, non-boolean capability values, boolean-as-integer sequence/timestamps, malformed JSON, trailing bytes, oversized frames and stale/future snapshots are rejected. Maximum frame size is 4096 bytes.

## Peer authentication
The server reads PID, UID and GID from Linux SO_PEERCRED. UID and optional GID are checked before the message is decoded. Kernel PID and UID are passed to GuardianVoiceSnapshotStore; sender-supplied identity fields are not accepted. The store may additionally pin an exact expected PID. This authenticates a local process identity, not the executable's provenance; service-account ownership, socket-directory permissions and Guardian launch policy remain part of the OS trust boundary.

## Socket safety
The path must be absolute and fit AF_UNIX limits. Its parent directory must be owned by the service effective UID and not group/world writable. The socket is created with mode 0600. Existing paths are never replaced; shutdown removes only the exact socket inode created by this server.

## Failure behavior
Any peer, protocol, freshness, replay, generation or provider validation failure receives a negative acknowledgement and does not publish a snapshot. The store independently enforces monotonic sequence, generation and snapshot age. GuardianVoiceGate remains the final authorization authority.

## Integration boundary
This component is a transport server and does not implement the Guardian daemon or a snapshot producer. It is not yet launched by AlphaVoiceServiceHost, installed as a system service, or wired to a live OS permission/device observer. A trusted Guardian producer must connect to the configured socket and send snapshots using the protocol above. The service bootstrap must start this server and the existing Guardian event server under the intended protected identity. Until then, no live snapshot is available and voice authorization remains denied.

## Tests
Unit tests exercise real local Unix sockets and kernel peer credentials in CI, using synthetic snapshot payloads and a controlled monotonic clock. They do not prove real microphone/speaker observation or production Guardian deployment.
