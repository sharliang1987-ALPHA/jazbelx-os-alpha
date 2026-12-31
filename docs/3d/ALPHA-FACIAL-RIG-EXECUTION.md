# ALPHA facial rig execution boundary

## Purpose

`alpha_rig_executor.py` is the final validation and authorization boundary
between the existing `RigFrame` mapping layer and a future concrete facial
renderer. It accepts one immutable facial frame, verifies its rig identity,
control ordering, control kinds, numeric values and profile ranges, checks
expiry, rechecks a caller-supplied per-frame authorization callback, and then
dispatches one atomic blendshape update to a backend implementing
`FacialRigSink`.

## Fail-closed behavior

- A mismatched rig ID, expired frame, malformed controls, non-blendshape
  control, out-of-range value, unsupported gaze/gesture, authorization denial,
  backend rejection, or backend exception prevents the update.
- Every rejected update triggers best-effort backend neutralization.
- The executor never treats a missing eye/body mapping as a no-op. Gaze other
  than neutral/forward and all gestures are rejected until a concrete mapping
  is declared and tested.
- The authorization callback must re-read a fresh trusted Guardian decision.
  The executor does not authenticate IPC, construct Guardian snapshots, or
  substitute for `MotionExecutionGuard` on body-motion frames.

## Backend boundary

The sink receives a rig identifier and a complete mapping of facial
blendshape values. A production sink must apply that mapping atomically and
implement a reliable neutralization operation. This repository currently has
no Blender, glTF, or other live renderer implementing this protocol. The test
sink is a deterministic fake used only for contract verification.

## Verification

Unit tests cover valid dispatch, authorization denial, expiry, rig identity,
range enforcement, control ordering, unsupported motion intent, backend
rejection/exception, and authorization callback failure. Passing these tests
does not demonstrate a rendered face, actual mesh deformation, calibrated
expressions, live Guardian IPC, or hardware execution.
