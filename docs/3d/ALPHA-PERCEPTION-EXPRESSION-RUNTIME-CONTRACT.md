# ALPHA Agent — Perception and Expression Runtime Contract

Status: architecture contract (not a claim of an implemented runtime).

## Purpose

Define a deterministic boundary between ALPHA's cognitive/orchestration layer and its future digital-human renderer. The renderer is a presentation endpoint: it must never become the source of truth for identity, permissions, user intent, or system state.

## Non-negotiable identity constraints

1. The five original reference photographs remain immutable source assets. Runtime code must never rewrite, resize, retouch, synthesize, or replace them.
2. The 3D identity asset must be authored from those references and reviewed before it is considered approved. A reference scene or image plane is not a 3D human.
3. Geometry in occluded regions is an approximation and must be explicitly marked as such; no claim of photographic recovery is permitted.
4. Facial proportions, freckles, eye/nose/mouth shape, jawline, and short black hairstyle are identity-critical. Expressions may deform the approved rig but cannot redefine the identity.
5. Clothing, lighting, camera, and environment are presentation layers and must not alter the identity asset.

## Runtime topology

```text
Input adapters (voice / text / system events)
              |
              v
Intent + dialogue orchestrator
              |
              v
ALPHA expression planner
  - emotion label (bounded vocabulary)
  - speech visemes / timing
  - gaze target
  - gesture intent
  - confidence + expiry
              |
              v
Policy and consent gate <---- Guardian permissions / device state
              |
              v
Presentation adapter
  - approved rig controls
  - animation clips
  - audio playback clock
              |
              v
Digital-human renderer (Blender authoring; runtime renderer TBD)
```

The planner emits intents, not arbitrary executable scripts or unrestricted bone transforms. The presentation adapter maps approved intents to rig-specific controls.

## Separation of concerns

- **Identity asset:** mesh, materials, topology, UVs, rig definition, reference provenance and approval state.
- **Perception:** audio/text/system input normalization and confidence. It does not infer private traits from appearance.
- **Dialogue state:** semantic response, turn ID, language and cancellation.
- **Expression plan:** time-bounded nonverbal and speech synchronization instructions.
- **Guardian gate:** permission checks, device availability, user presence/consent, safety policy and revocation.
- **Renderer adapter:** translates allowed plans into renderer-specific operations; no network or OS privileges.
- **Telemetry:** reports renderer health and timing only; it must not fabricate CPU/GPU/device metrics.

## Lifecycle

1. Stopped -> Initializing: load approved identity manifest and rig profile.
2. Initializing -> Ready: validate asset hashes, rig version, renderer and audio clock.
3. Ready -> Speaking: accept a validated speech plan and synchronized visemes.
4. Speaking -> Ready: complete or cancel plan; release transient expression state.
5. Any active state -> Degraded: renderer/audio clock/device failure; stop expressive output and preserve dialogue state.
6. Any state -> Stopped: Guardian revocation, user stop command, shutdown or fatal integrity failure.

No automatic microphone activation is implied by this contract. Wake-word listening, recording and playback each require explicit device policy and separately observable state.

## Timing and cancellation

- Every plan carries a unique plan ID, dialogue turn ID, monotonic start time, and expiry.
- Newer plans supersede older plans only for the same controlled channel.
- Cancellation is idempotent and must stop audio-linked mouth motion.
- Renderer clock drift must be measured. If audio/animation synchronization exceeds the configured tolerance, switch to neutral idle and report degraded state.
- A renderer crash must not crash the cognitive/orchestration process.

## Security boundary

- Renderer input is schema-validated and size-bounded.
- No arbitrary file paths, shell commands, URLs, plugin names, or executable code in expression plans.
- Asset loading is allowlisted by manifest and content hash.
- Guardian can deny or revoke audio, camera, microphone, and renderer capabilities independently.
- Logs must redact audio payloads and avoid storing raw biometric data by default.

## Acceptance gates

A future implementation is not considered complete until all gates pass:

- Contract/schema validation tests.
- Guardian allow/deny/revoke integration tests.
- Audio/viseme synchronization tests using a monotonic clock.
- Cancellation and crash-recovery tests.
- Asset integrity checks against original reference hashes.
- Rig review confirming identity-critical features and approved expression range.
- A real Blender-authored mesh and rig; image empties alone do not pass.
- Runtime renderer test on supported GPU/CPU targets.
- No microphone, camera, or network permission is granted implicitly.

## Current implementation status

This document defines interfaces and acceptance criteria only. It does not claim that perception, expression planning, Guardian integration, audio synchronization, a mesh, a rig, or a renderer is implemented.
