# ALPHA Guardian Unix IPC — V0.1

## Purpose
This is the local transport boundary between a session-scoped Guardian event
producer and the existing GuardianEventAdapter. It does not observe devices,
open microphones or speakers, grant permissions, or create consent.

## Transport
- Linux Unix-domain stream socket; kernel peer credentials via SO_PEERCRED.
- Peer UID must equal configured Guardian service UID; optional GID restriction.
- Absolute short socket path in a service-user-owned directory that is not
  group/world writable. Socket mode is 0600.
- Existing paths are never replaced; cleanup removes only the socket inode
  created by this server.
- One newline-delimited JSON event per connection; maximum 4096 bytes.
- Duplicate JSON keys, unknown fields, invalid types, unknown event types,
  oversized frames and invalid peer credentials are rejected.
- Source, sequence, generation and monotonic freshness/replay checks are
  enforced again by GuardianEventAdapter.

## Security boundary
SO_PEERCRED authenticates the local process identity at connection time; it
does not prove that the peer is a genuine Guardian implementation. The service
account, executable ownership, socket directory and launch policy must remain
protected by the OS. The expected UID must identify the trusted Guardian
producer, not a broad shared account unless that trust decision is explicit.

## Runtime limitations
This block is not installed in the ISO, started by Openbox, connected to a
real Guardian daemon, or linked to PipeWire device observation. No microphone
capture is initiated. A later integration must provision the socket directory
and expected UID, launch the server in the intended session trust boundary,
and prove real revocation and clean shutdown on Linux hardware.
