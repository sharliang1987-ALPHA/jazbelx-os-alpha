"""Fail-closed execution boundary for validated ALPHA facial rig frames.

The executor owns validation and dispatch only. A concrete Blender/GLTF
renderer must implement the sink protocol; no model or device is loaded here.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Protocol

from alpha_rig_binding import RigBindingError, RigFrame
from alpha_rig_contract import RigContractError, validate_rig_profile


class RigExecutionError(RuntimeError):
    """Raised when a rig frame cannot safely be applied."""


class FacialRigSink(Protocol):
    """Minimal backend contract for one atomic facial-control update."""

    def apply_blendshapes(self, rig_id: str, values: Mapping[str, float]) -> bool:
        ...

    def neutralize(self, rig_id: str, reason: str) -> None:
        ...


class AlphaRigExecutor:
    """Validate, authorize and atomically dispatch facial frames to a sink."""

    def __init__(
        self,
        profile: Mapping,
        sink: FacialRigSink,
        *,
        clock_ms: Callable[[], int],
        authorize_frame: Callable[[RigFrame], bool],
    ):
        try:
            self._profile = validate_rig_profile(profile)
        except RigContractError as exc:
            raise RigExecutionError("invalid rig profile") from exc
        if not callable(getattr(sink, "apply_blendshapes", None)):
            raise TypeError("sink must provide apply_blendshapes(rig_id, values)")
        if not callable(getattr(sink, "neutralize", None)):
            raise TypeError("sink must provide neutralize(rig_id, reason)")
        if not callable(clock_ms) or not callable(authorize_frame):
            raise TypeError("clock and frame authorization must be callable")
        self._sink = sink
        self._clock = clock_ms
        self._authorize = authorize_frame
        self._controls = {item["name"]: item for item in self._profile["controls"]}
        self._rig_id = self._profile["rig_id"]

    @property
    def rig_id(self) -> str:
        return self._rig_id

    def apply(self, frame: RigFrame, *, expires_monotonic_ms: int) -> None:
        """Apply one frame; any rejection triggers best-effort neutralization."""
        try:
            values = self._validate_frame(frame, expires_monotonic_ms)
            if self._authorize(frame) is not True:
                raise RigExecutionError("Guardian/frame authorization denied")
            if self._sink.apply_blendshapes(self._rig_id, values) is not True:
                raise RigExecutionError("facial rig backend rejected the frame")
        except Exception as exc:
            self._neutralize("rig_frame_rejected")
            if isinstance(exc, RigExecutionError):
                raise
            raise RigExecutionError("facial rig frame failed closed") from exc

    def neutralize(self, reason: str = "requested") -> None:
        if not isinstance(reason, str) or not reason or len(reason) > 96:
            raise RigExecutionError("invalid neutralization reason")
        try:
            self._sink.neutralize(self._rig_id, reason)
        except Exception as exc:
            raise RigExecutionError("facial rig could not be neutralized") from exc

    def _validate_frame(self, frame: RigFrame, expires_monotonic_ms: int) -> dict[str, float]:
        if not isinstance(frame, RigFrame):
            raise RigExecutionError("frame must be a RigFrame")
        if frame.rig_id != self._rig_id:
            raise RigExecutionError("frame belongs to another rig")
        now = self._clock()
        if type(now) is not int or now < 0:
            raise RigExecutionError("invalid monotonic clock")
        if type(expires_monotonic_ms) is not int or expires_monotonic_ms <= now:
            raise RigExecutionError("facial frame expired")
        # Gaze and gesture remain semantic intents until a concrete eye/body
        # control mapping exists. Never silently discard them at this boundary.
        if frame.gaze not in {"neutral", "forward"} or frame.gesture != "none":
            raise RigExecutionError("gaze/gesture require a mapped motion backend")
        if type(frame.offset_ms) is not int or frame.offset_ms < 0:
            raise RigExecutionError("invalid frame offset")
        if not isinstance(frame.controls, tuple):
            raise RigExecutionError("frame controls must be immutable")
        values: dict[str, float] = {}
        previous = None
        for item in frame.controls:
            if not isinstance(item, tuple) or len(item) != 2:
                raise RigExecutionError("invalid control entry")
            name, value = item
            if not isinstance(name, str) or (previous is not None and name <= previous):
                raise RigExecutionError("control names must be unique and sorted")
            control = self._controls.get(name)
            if control is None or control["kind"] != "blendshape":
                raise RigExecutionError("unknown or non-facial blendshape control")
            if isinstance(value, bool) or type(value) not in (int, float):
                raise RigExecutionError("blendshape value must be numeric")
            numeric = float(value)
            if not control["min"] <= numeric <= control["max"]:
                raise RigExecutionError("blendshape value exceeds rig profile range")
            values[name] = numeric
            previous = name
        return values

    def _neutralize(self, reason: str) -> None:
        try:
            self._sink.neutralize(self._rig_id, reason)
        except Exception:
            # Preserve the original failure; the host must surface backend health.
            pass
