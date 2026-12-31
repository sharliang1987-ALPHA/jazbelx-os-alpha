# ALPHA semantic motion rig execution

## Scope

`alpha_motion_rig_executor.py` is the execution boundary between the
renderer-neutral `BodyMotionPlan`/`MotionFrame` contracts and a future
ocular/body pose backend. It maps semantic channel names only to same-named
controls explicitly declared in the validated rig profile. It does not infer
bone aliases, axis conventions, units, rest poses, or anatomical transforms.

## Control mapping

- `eye_aim_horizontal`, `eye_aim_vertical`: declared `parameter` controls.
- `head_yaw`, `head_pitch`, `head_roll`: declared `bone` controls.
- `shoulder_raise_*`, `elbow_flex_*`, `wrist_turn_*`, `hand_open_*`:
  declared `bone` controls.

The profile's own min/max range is authoritative at dispatch time. A missing
channel or mismatched control kind is rejected; the executor does not silently
skip it. Optional motion controls need only be present when a plan uses them.

## Authorization and failure handling

Every frame must belong to the supplied immutable plan, remain within the
plan expiry, and pass `MotionExecutionGuard.authorize(plan, frame)`
immediately before dispatch. Guardian denial, exception, stale plan, invalid
control mapping, backend rejection, or backend exception prevents the update
and triggers best-effort pose neutralization.

The backend must apply the supplied channel map atomically. It must also
provide a neutral pose operation. If neutralization itself fails, the adapter
raises an error when explicitly requested; on an already failing frame it
preserves the original failure, so the host must report backend health.

## Verification and limits

Tests use a fake sink and cover mapped eye/head motion, per-frame Guardian
denial, plan membership, missing and incompatible controls, expiry, profile
range enforcement, backend rejection and backend exception.

This is a tested software boundary, not a live animation backend. No Blender
armature, eye bones, hand skeleton, inverse kinematics, interpolation, rig
calibration, camera tracking, or physical deformation is connected or verified.
A production rig profile must be populated from the actual approved model and
its control ranges calibrated against that model before enabling this adapter.
