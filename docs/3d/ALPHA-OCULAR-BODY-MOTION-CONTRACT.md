# ALPHA Ocular and Body Motion Contract

Status: implemented as a pure-Python semantic motion planner and per-frame
execution guard. No 3D renderer, mesh, skeleton, camera tracking, or physical
pose driver is connected.

## Scope

`AlphaMotionPlanner` converts the approved symbolic gaze and gesture intents
from a `PresentationCommand` into immutable, time-indexed `BodyMotionPlan`
frames. It emits semantic normalized channels, not Blender bone names or
assumptions about the final model topology.

The current semantic channel vocabulary is:
- ocular aim: horizontal and vertical;
- head: yaw, pitch, and roll;
- upper body: left/right shoulder raise;
- arms: left/right elbow flex and wrist turn;
- hands: left/right open amount.

Every channel has an explicit conservative numeric envelope. The current
intent mapping is intentionally small: neutral/forward/user/display/down gaze
and none/small nod/open hand/subtle shrug gestures. Gesture keyframes return
to neutral instead of accumulating motion.

## Expiry and Guardian boundary

A plan expiry is capped by a configurable maximum lifetime (default 2 seconds).
The planner rejects expired commands and unsupported symbolic intents.

`MotionExecutionGuard.authorize(plan, frame)` must be called immediately
before every frame is submitted to a renderer. It checks:
- the frame belongs to the immutable plan;
- the monotonic clock is valid and the plan has not expired;
- the injected Guardian permission provider returns exactly `True`.

Any Guardian exception, denial, invalid clock, or expired plan returns
`False`. The renderer integration must then discard the frame and neutralize
the avatar. This module does not claim to stop a renderer by itself; the
renderer adapter must enforce this per-frame contract.

## Integration boundary and limitations

The semantic channel names are not mapped to the actual facial rig profile.
A future approved model adapter must explicitly map these channels to verified
skeleton/eye controls and reject missing or unsupported channels. No camera,
eye tracking, inverse kinematics, interpolation, collision checking, motion
capture, or anatomical calibration is implemented here.

Unit tests cover channel bounds, gesture neutral return, immutable plans,
expiry caps, Guardian re-check on each frame, and fail-closed behavior when
Guardian is unavailable. Structural tests do not prove visual quality,
real-time renderer cancellation, or likeness preservation.
