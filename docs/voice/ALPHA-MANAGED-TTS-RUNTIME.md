# ALPHA Managed TTS Runtime

## Purpose
`ManagedTTSProvider` wraps a provider-neutral TTS adapter with lazy construction, one active request at a time, cooperative cancellation, a monotonic deadline, text/audio byte budgets, and explicit close/disposal.

## Lifecycle
- `UNLOADED`: provider factory has not been called.
- `READY`: provider is loaded and no request is active.
- `SYNTHESIZING`: one request owns the provider.
- `FAILED`: provider construction or its synchronous synthesize setup failed; create a new runtime rather than retrying silently.
- `CLOSED`: no new request is accepted; provider disposal occurs immediately if idle, otherwise after the active stream unwinds.

## Resource controls
- Default text budget: 4,000 characters per request.
- Default emitted audio budget: 32 MiB per request.
- Default deadline: 45 seconds, measured with a monotonic clock.
- Concurrent synthesis is rejected rather than queued.
- Stream chunks remain subject to the shared 256 KiB contract and ordered final-marker validator.

## Cancellation and timeout semantics
Cancellation and deadlines are checked between yielded provider chunks. Closing the stream releases its iterator. Closing the runtime signals cancellation and defers provider disposal until the stream unwinds.

**These are cooperative limits, not hard isolation.** If a provider blocks indefinitely inside model loading, `synthesize()`, or a generator's `next()`, this wrapper cannot preempt it. It cannot enforce a process memory ceiling or kill an inference kernel. A future worker-process host must implement OS-level timeout, memory/CPU limits, IPC framing, and forced termination. Do not claim hard timeout or memory isolation based on this wrapper.

## Integration boundary
This runtime does not import provider libraries itself; factories should import/load Piper or VoxCPM only when invoked. It does not access audio devices, start playback, authorize speech, or replace Guardian. The host must gate output and propagate Guardian revocation to `cancel_current()`, close the stream, and then close the runtime.

## Validation
Tests use a fake provider and deterministic clock. They verify lazy loading, concurrency rejection, text/audio budgets, cooperative cancellation, deadline checks, deferred disposal, and terminal load failure. They do not validate real Piper/VoxCPM2 inference or OS process isolation.
