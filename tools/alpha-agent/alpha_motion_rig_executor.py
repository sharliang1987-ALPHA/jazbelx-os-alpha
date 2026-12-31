"""Fail-closed semantic ocular/body motion to rig-control execution adapter."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Protocol

from alpha_motion_contract import BodyMotionPlan, MotionExecutionGuard, MotionFrame
from alpha_rig_contract import RigContractError, validate_rig_profile


class MotionRigExecutionError(RuntimeError):
    """Raised when semantic motion cannot safely reach the rig backend."""


class MotionRigSink(Protocol):
    def apply_pose_channels(self, rig_id: str, values: Mapping[str, float]) -> bool:
        ...

    def neutralize_pose(self, rig_id: str, reason: str) -> None:
        ...


# The semantic planner names are deliberately mapped only to same-named
# declared rig controls. No guessed aliases or implicit axis conversions.
_EXPECTED_KIND = {
    "eye_aim_horizontal": "parameter",
    "eye_aim_vertical": "parameter",
    "head_yaw": "bone",
    "head_pitch": "bone",
    "head_roll": "bone",
    "shoulder_raise_left": "bone",
    "shoulder_raise_right": "bone",
    "elbow_flex_left": "bone",
    "elbow_flex_right": "bone",
    "wrist_turn_left": "bone",
    "wrist_turn_right": "bone",
    "hand_open_left": "bone",
    "hand_open_right": "bone",
}


class AlphaMotionRigExecutor:
    """Validate semantic motion, re-check Guardian, then dispatch one pose frame."""

    def __init__(
        self,
        profile: Mapping,
        sink: MotionRigSink,
        *,
        guard: MotionExecutionGuard,
        clock_ms: Callable[[], int],
    ):
        try:
            normalized = validate_rig_profile(profile)
        except RigContractError as exc:
            raise MotionRigExecutionError("invalid rig profile") from exc
        if not callable(getattr(sink, "apply_pose_channels", None)):
            raise TypeError("sink must implement apply_pose_channels")
        if not callable(getattr(sink, "neutralize_pose", None)):
            raise TypeError("sink must implement neutralize_pose")
        if not isinstance(guard, MotionExecutionGuard) or not callable(clock_ms):
            raise TypeError("a MotionExecutionGuard and monotonic clock are required")
        self._rig_id = normalized["rig_id"]
        self._controls = {item["name"]: item for item in normalized["controls"]}
        self._sink = sink
        self._guard = guard
        self._clock = clock_ms

    def apply(self, plan: BodyMotionPlan, frame: MotionFrame) -> None:
        try:
            values = self._validate(plan, frame)
            if not self._guard.authorize(plan, frame):
                raise MotionRigExecutionError("Guardian denied or motion plan expired")
            if self._sink.apply_pose_channels(self._rig_id, values) is not True:
                raise MotionRigExecutionError("motion rig backend rejected pose frame")
        except Exception as exc:
            self._neutralize("motion_frame_rejected")
            if isinstance(exc, MotionRigExecutionError):
                raise
            raise MotionRigExecutionError("motion frame failed closed") from exc

    def neutralize(self, reason: str = "requested") -> None:
        if not isinstance(reason, str) or not reason or len(reason) > 96:
            raise MotionRigExecutionError("invalid neutralization reason")
        try:
            self._sink.neutralize_pose(self._rig_id, reason)
        except Exception as exc:
            raise MotionRigExecutionError("motion rig could not be neutralized") from exc

    def _validate(self, plan: BodyMotionPlan, frame: MotionFrame) -> dict[str, float]:
        if not isinstance(plan, BodyMotionPlan) or not isinstance(frame, MotionFrame):
            raise MotionRigExecutionError("a BodyMotionPlan and MotionFrame are required")
        now = self._clock()
        if type(now) is not int or now < 0 or now >= plan.expires_monotonic_ms:
            raise MotionRigExecutionError("motion plan expired or monotonic clock invalid")
        if frame not in plan.frames:
            raise MotionRigExecutionError("frame is not part of the supplied motion plan")
        if not isinstance(frame.channels, tuple):
            raise MotionRigExecutionError("motion channels must be immutable")
        values: dict[str, float] = {}
        previous = None
        for entry in frame.channels:
            if not isinstance(entry, tuple) or len(entry) != 2:
                raise MotionRigExecutionError("malformed motion channel")
            name, value = entry
            if not isinstance(name, str) or (previous is not None and name <= previous):
                raise MotionRigExecutionError("motion channel names must be unique and sorted")
            expected = _EXPECTED_KIND.get(name)
            control = self._controls.get(name)
            if expected is None or control is None or control["kind"] != expected:
                raise MotionRigExecutionError(f"missing or incompatible rig control: {name}")
            if isinstance(value, bool) or type(value) not in (int, float):
                raise MotionRigExecutionError("motion channel value must be numeric")
            numeric = float(value)
            if not control["min"] <= numeric <= control["max"]:
                raise MotionRigExecutionError(f"motion channel exceeds rig profile range: {name}")
            values[name] = numeric
            previous = name
        return values

    def _neutralize(self, reason: str) -> None:
        try:
            self._sink.neutralize_pose(self._rig_id, reason)
        except Exception:
            pass
