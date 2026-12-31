# ALPHA Guardian Voice Snapshot Provider — V0.1

## Purpose
GuardianVoiceSnapshotStore is a small, fail-closed cache adapter for typed voice-capability snapshots. It is callable, so it can be supplied to AlphaVoiceResponseBridge and VoiceSessionCoordinator as their snapshot provider.

## Trust boundary
publish_authenticated() is only for the post-authentication callback of a trusted Guardian transport. peer_uid and peer_pid must be obtained from kernel peer credentials (for example SO_PEERCRED), not copied from message fields. The store checks them against the configured Guardian producer identity, but does not itself authenticate a socket, process, signature, or message.

The current GuardianUnixIPCServer is an event-ingress server. It does not implement a snapshot request/response protocol or a Guardian daemon. Consequently, this store is not wired to a live producer and cannot independently establish device permission or availability. A production Guardian transport must deliver snapshots through its authenticated callback.

## Validation
- Rejects absent or untyped snapshots.
- Checks producer UID and optional exact PID.
- Requires strictly increasing transport sequence.
- Rejects Guardian generation rollback and same-generation capability mutation.
- Rejects stale and future timestamps on publication.
- Expires cached snapshots on read.
- clear() removes the cached state but preserves anti-replay counters.
- GuardianVoiceGate remains the final policy authority and independently validates field types, consent, health, device capability, freshness and generation.

## Failure behavior
No cached snapshot, expired snapshot, wrong peer, replay, generation rollback, or invalid transport metadata raises GuardianSnapshotProviderError. The voice response bridge must treat this as denial and remain silent.

## Tests
The tests use an injected monotonic clock and synthetic typed snapshots. They verify the store's contract only; they do not prove a live Guardian daemon, OS permission broker, PipeWire device state, microphone, speaker, or renderer integration.
