# ALPHA synchronized audio and body-motion coordinator

## Purpose

`audio_motion_coordinator.py` composes existing contracts rather than
reimplementing them:
- `AudioSessionClock` validates media/monotonic ordering, freshness, and drift;
- `PresentationCommand` supplies the already validated viseme timeline;
- `AlphaMotionPlanner` supplies the immutable body-motion plan;
- `MotionExecutionGuard` rechecks Guardian permission for each emitted update.

The host playback loop calls `AudioMotionCoordinator.tick()` with the current
media position and monotonic timestamp. The coordinator selects the latest
viseme event and body-motion keyframe at or before that same media position.
Both outputs therefore share one validated clock sample.

## Fail-closed behavior

A tick is rejected when the session is not active, the session identifier does
not match the speaking command, the motion plan belongs to another plan/turn,
the audio clock reports stale/out-of-order/drifting samples, or Guardian
denies the update. Guardian denial interrupts the audio session with a
revocation reason; the existing `AudioExpressionBridge` can then cancel
expression plans associated with that session.

## Integration boundary

This is a deterministic scheduler/selector, not a playback engine or renderer.
It does not open audio devices, schedule operating-system timers, interpolate
between keyframes, render visemes, or neutralize a 3D model. The host renderer
must call `tick()` from its playback update loop, apply both selected outputs
together, and neutralize immediately when the coordinator raises
`AudioMotionError`.

The Guardian callback used by `MotionExecutionGuard` must read a fresh,
trusted permission decision. This module does not authenticate IPC or create
Guardian snapshots.

## Verification

Unit tests cover synchronized selection from a shared media timestamp,
pre-viseme silence, per-tick Guardian checks, Guardian denial, clock drift,
session binding, plan identity, and stopped-session rejection. Passing these
tests verifies scheduling contracts only; no live audio/3D integration or
perceptual lip-sync test has been performed.
