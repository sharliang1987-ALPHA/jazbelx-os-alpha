"""Map validated ALPHA presentation commands onto an approved facial rig profile.

This is a pure mapping layer. It does not load a model, call Blender, render,
or access hardware.
"""
from __future__ import annotations

from dataclasses import dataclass

from alpha_presentation_adapter import PresentationCommand
from alpha_rig_contract import RigContractError, validate_rig_profile


class RigBindingError(ValueError):
    """Raised when a presentation command cannot be mapped to the rig."""


@dataclass(frozen=True)
class RigFrame:
    rig_id: str
    offset_ms: int
    gaze: str
    gesture: str
    controls: tuple[tuple[str, float], ...]


class AlphaRigBinding:
    """Convert symbolic emotion/viseme commands into bounded blendshape values."""

    def __init__(self, profile):
        try:
            self._profile = validate_rig_profile(profile)
        except RigContractError as exc:
            raise RigBindingError("invalid rig profile") from exc
        self._control_by_name = {
            control["name"]: control for control in self._profile["controls"]
        }

    @property
    def rig_id(self) -> str:
        return self._profile["rig_id"]

    def bind(self, command: PresentationCommand) -> tuple[RigFrame, ...]:
        if not isinstance(command, PresentationCommand):
            raise RigBindingError("command must be a PresentationCommand")
        if command.mode not in {"idle", "listening", "thinking", "speaking"}:
            raise RigBindingError("unsupported presentation mode")
        if command.emotion not in self._profile["expressions"]:
            raise RigBindingError("emotion is not mapped by this rig")
        if command.expires_monotonic_ms <= 0:
            raise RigBindingError("invalid command expiry")

        if command.gaze not in {"forward", "user", "display", "down", "neutral"}:
            raise RigBindingError("unsupported gaze intent")
        if command.gesture not in {"none", "small_nod", "open_hand", "subtle_shrug"}:
            raise RigBindingError("unsupported gesture intent")
        base = self._weights(self._profile["expressions"][command.emotion])
        if command.mode != "speaking":
            if command.audio_session_id is not None or command.visemes:
                raise RigBindingError("non-speaking command cannot contain audio visemes")
            return (self._frame(0, base, command.gaze, command.gesture),)

        if not isinstance(command.audio_session_id, str) or not command.audio_session_id:
            raise RigBindingError("speaking command requires an audio session")
        if not isinstance(command.visemes, tuple):
            raise RigBindingError("visemes must be immutable")
        frames = []
        previous = -1
        for event in command.visemes:
            if type(event.at_ms) is not int or event.at_ms < 0 or event.at_ms < previous:
                raise RigBindingError("viseme timestamps must be non-negative and ordered")
            if event.value not in self._profile["visemes"]:
                raise RigBindingError("viseme is not mapped by this rig")
            values = dict(base)
            for name, value in self._weights(self._profile["visemes"][event.value]).items():
                values[name] = max(values.get(name, value), value)
            frames.append(self._frame(event.at_ms, values, command.gaze, command.gesture))
            previous = event.at_ms
        if not frames:
            frames.append(self._frame(0, base, command.gaze, command.gesture))
        return tuple(frames)

    def _weights(self, names: tuple[str, ...] | list[str]) -> dict[str, float]:
        values = {}
        for name in names:
            control = self._control_by_name.get(name)
            if control is None or control["kind"] != "blendshape":
                raise RigBindingError(f"rig control is not a blendshape: {name}")
            maximum = float(control["max"])
            if maximum <= 0:
                raise RigBindingError(f"blendshape has no positive activation range: {name}")
            values[name] = maximum
        return values

    def _frame(self, offset_ms: int, values: dict[str, float], gaze: str, gesture: str) -> RigFrame:
        return RigFrame(
            rig_id=self.rig_id,
            offset_ms=offset_ms,
            gaze=gaze,
            gesture=gesture,
            controls=tuple(sorted(values.items())),
        )
