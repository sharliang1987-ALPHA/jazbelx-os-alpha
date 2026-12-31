"""Bounded, renderer-neutral ocular and upper-body motion contracts for ALPHA.

This module plans symbolic pose channels only. It does not load a model,
animate a skeleton, access a camera, or control a renderer.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from alpha_presentation_adapter import PresentationCommand


class MotionContractError(ValueError):
    """Raised when a motion command is outside the approved contract."""


@dataclass(frozen=True)
class MotionFrame:
    """Immutable normalized pose-channel values at an audio-relative offset."""

    offset_ms: int
    channels: tuple[tuple[str, float], ...]


@dataclass(frozen=True)
class BodyMotionPlan:
    """Immutable motion plan tied to one presentation command."""

    plan_id: str
    turn_id: str
    expires_monotonic_ms: int
    frames: tuple[MotionFrame, ...]


# These are semantic channels, not claims about an existing mesh or skeleton.
_NEUTRAL_CHANNELS = (
    "eye_aim_horizontal",
    "eye_aim_vertical",
    "head_yaw",
    "head_pitch",
    "head_roll",
    "shoulder_raise_left",
    "shoulder_raise_right",
    "elbow_flex_left",
    "elbow_flex_right",
    "wrist_turn_left",
    "wrist_turn_right",
    "hand_open_left",
    "hand_open_right",
)
_GAZE = {
    "neutral": {},
    "forward": {},
    "user": {"eye_aim_vertical": 0.04},
    "display": {"eye_aim_vertical": -0.08, "head_pitch": -0.04},
    "down": {"eye_aim_vertical": -0.22, "head_pitch": -0.10},
}
_GESTURES = {
    "none": ((0, {}),),
    "small_nod": (
        (0, {}),
        (120, {"head_pitch": 0.12}),
        (360, {}),
    ),
    "open_hand": (
        (0, {"hand_open_left": 0.62, "hand_open_right": 0.62}),
        (520, {}),
    ),
    "subtle_shrug": (
        (0, {}),
        (120, {"shoulder_raise_left": 0.10, "shoulder_raise_right": 0.10}),
        (520, {}),
    ),
}
_LIMITS = {
    "eye_aim_horizontal": (-0.35, 0.35),
    "eye_aim_vertical": (-0.30, 0.30),
    "head_yaw": (-0.18, 0.18),
    "head_pitch": (-0.16, 0.16),
    "head_roll": (-0.08, 0.08),
    "shoulder_raise_left": (0.0, 0.12),
    "shoulder_raise_right": (0.0, 0.12),
    "elbow_flex_left": (0.0, 0.25),
    "elbow_flex_right": (0.0, 0.25),
    "wrist_turn_left": (-0.15, 0.15),
    "wrist_turn_right": (-0.15, 0.15),
    "hand_open_left": (0.0, 0.70),
    "hand_open_right": (0.0, 0.70),
}


def _validated_channels(values: dict[str, float]) -> tuple[tuple[str, float], ...]:
    clean = {}
    for name, value in values.items():
        if name not in _LIMITS:
            raise MotionContractError("unknown semantic motion channel")
        if type(value) not in (int, float):
            raise MotionContractError("motion values must be numeric")
        numeric = float(value)
        low, high = _LIMITS[name]
        if not low <= numeric <= high:
            raise MotionContractError("motion value exceeds its safety envelope")
        clean[name] = numeric
    return tuple(sorted(clean.items()))


class AlphaMotionPlanner:
    """Compile approved gaze/gesture intents into bounded semantic keyframes."""

    def __init__(self, *, clock_ms: Callable[[], int], max_plan_lifetime_ms: int = 2000):
        if not callable(clock_ms):
            raise TypeError("clock_ms must be callable")
        if type(max_plan_lifetime_ms) is not int or not 100 <= max_plan_lifetime_ms <= 10000:
            raise ValueError("max_plan_lifetime_ms must be between 100 and 10000")
        self._clock = clock_ms
        self._max_lifetime = max_plan_lifetime_ms

    def build(self, command: PresentationCommand) -> BodyMotionPlan:
        if not isinstance(command, PresentationCommand):
            raise MotionContractError("command must be a PresentationCommand")
        now = self._clock()
        if type(now) is not int or now < 0 or command.expires_monotonic_ms <= now:
            raise MotionContractError("presentation command is expired")
        if command.gaze not in _GAZE or command.gesture not in _GESTURES:
            raise MotionContractError("unsupported gaze or gesture intent")
        expiry = min(command.expires_monotonic_ms, now + self._max_lifetime)
        gaze = dict(_GAZE[command.gaze])
        gesture_events = _GESTURES[command.gesture]
        offsets = sorted({offset for offset, _ in gesture_events})
        frames = []
        for offset in offsets:
            if offset > self._max_lifetime:
                raise MotionContractError("gesture exceeds motion plan lifetime")
            channels = dict(gaze)
            active_values = {}
            for event_offset, event_values in gesture_events:
                if event_offset <= offset:
                    active_values = event_values
            channels.update(active_values)
            frames.append(MotionFrame(offset, _validated_channels(channels)))
        if not frames:
            frames = [MotionFrame(0, ())]
        return BodyMotionPlan(
            plan_id=command.plan_id,
            turn_id=command.turn_id,
            expires_monotonic_ms=expiry,
            frames=tuple(frames),
        )


class MotionExecutionGuard:
    """Re-check Guardian permission and expiry immediately before each frame.

    The renderer must call authorize() for every frame, not just once when a
    plan is created. False means discard the frame and neutralize the renderer.
    """

    def __init__(self, *, clock_ms: Callable[[], int], guardian_allows_motion: Callable[[], bool]):
        if not callable(clock_ms) or not callable(guardian_allows_motion):
            raise TypeError("clock and Guardian permission provider must be callable")
        self._clock = clock_ms
        self._guardian_allows = guardian_allows_motion

    def authorize(self, plan: BodyMotionPlan, frame: MotionFrame) -> bool:
        if not isinstance(plan, BodyMotionPlan) or not isinstance(frame, MotionFrame):
            return False
        now = self._clock()
        if type(now) is not int or now < 0 or now >= plan.expires_monotonic_ms:
            return False
        if frame not in plan.frames:
            return False
        try:
            return self._guardian_allows() is True
        except Exception:
            return False
