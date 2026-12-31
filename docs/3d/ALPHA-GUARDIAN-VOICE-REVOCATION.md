# ALPHA Guardian voice authorization and revocation contract

## Scope

The Python voice gate is a policy boundary. It consumes a Guardian snapshot
provided by a trusted platform adapter. It does not discover hardware, request
permissions, open audio streams, authenticate IPC, or assert that a device works.

## Snapshot requirements

Every snapshot must contain exact booleans for Guardian health, user consent,
microphone permission and availability, speaker permission and availability,
and renderer permission and availability. Its monotonic capture timestamp and
generation must be non-negative integers.

A snapshot is accepted only when it is within the configured age window and
its generation is not older than the last accepted generation. Reusing a
generation with different contents is rejected. A trusted revocation handler
must call `invalidate()`; after invalidation, only a strictly newer Guardian
generation can authorize work.

The platform adapter must authenticate the source before constructing or
passing a snapshot. A Python dataclass is not a cryptographic trust boundary.

## Authorization matrix

| Expression mode | Required capability |
| --- | --- |
| listening | Guardian healthy, consent, renderer, microphone permission and availability |
| speaking | Guardian healthy, consent, renderer, speaker permission and availability |
| idle / thinking / degraded | Guardian healthy, consent, renderer |
| stop | Always allowed; stop only removes active capability |

The stop path intentionally does not depend on a fresh snapshot. Cancellation
must remain possible when consent is withdrawn, Guardian becomes unhealthy, or
an audio device disappears.

## Revocation flow

1. The platform Guardian service detects permission, consent, device, or health change.
2. It increments its authoritative generation and emits an authenticated event.
3. The trusted adapter invalidates the gate before accepting another plan.
4. It cancels affected audio sessions and expression plans.
5. New voice plans require a fresh snapshot from the newer generation.

Events must be delivered over a permission-restricted local IPC channel. The
adapter must reject unauthenticated peers, malformed messages, replayed
sequence numbers, and generation rollback. Device state must be queried from
the operating system; it must never be inferred from a previous successful
open.

## Current implementation boundary

Implemented in this branch:
- strict snapshot field and timestamp validation;
- generation rollback and same-generation mutation rejection;
- explicit invalidation requiring a newer generation;
- separate microphone, speaker, and renderer authorization;
- unconditional safe stop path;
- unit tests for the above policy cases.

Not implemented by this policy module:
- the Guardian daemon/event source;
- authenticated IPC and peer identity;
- OS permission integration and device hotplug monitoring;
- actual microphone/speaker stream lifecycle.

Those platform integrations must be implemented against the real Guardian
service and OS APIs before ALPHA voice can be described as operational.
