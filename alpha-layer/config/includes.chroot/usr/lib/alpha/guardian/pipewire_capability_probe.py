"""Read-only PipeWire device discovery for the ALPHA Guardian voice boundary.

This probe reports whether PipeWire currently exposes physical audio source and
sink nodes. It does not grant permission, infer user consent, or publish a
Guardian snapshot. Those decisions remain owned by the Guardian authority.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from typing import Callable


class PipeWireProbeError(RuntimeError):
    """PipeWire state could not be inspected reliably."""


@dataclass(frozen=True)
class PipeWireDeviceState:
    available: bool
    node_count: int


@dataclass(frozen=True)
class PipeWireCapabilityState:
    microphone: PipeWireDeviceState
    speaker: PipeWireDeviceState

    @property
    def audio_backend_ready(self) -> bool:
        return self.microphone.available and self.speaker.available


class PipeWireCapabilityProbe:
    """Inspect PipeWire's live object graph using the packaged pw-dump tool."""

    def __init__(
        self,
        *,
        executable: str = "/usr/bin/pw-dump",
        run: Callable[..., object] = subprocess.run,
        timeout_seconds: float = 2.0,
        max_output_bytes: int = 2 * 1024 * 1024,
    ):
        if not isinstance(executable, str) or not executable.startswith("/") or len(executable) > 256:
            raise ValueError("pw-dump executable must be an absolute bounded path")
        if not isinstance(timeout_seconds, (int, float)) or not 0.1 <= timeout_seconds <= 10:
            raise ValueError("timeout must be in [0.1, 10] seconds")
        if type(max_output_bytes) is not int or not 1024 <= max_output_bytes <= 16 * 1024 * 1024:
            raise ValueError("output limit must be in [1024, 16777216] bytes")
        if not callable(run):
            raise TypeError("run must be callable")
        self._executable = executable
        self._run = run
        self._timeout = float(timeout_seconds)
        self._max_output = max_output_bytes

    def inspect(self) -> PipeWireCapabilityState:
        if not shutil.which(self._executable):
            raise PipeWireProbeError("pw-dump is not installed")
        try:
            result = self._run(
                [self._executable],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                check=False,
                timeout=self._timeout,
                text=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise PipeWireProbeError("PipeWire inspection timed out") from exc
        except OSError as exc:
            raise PipeWireProbeError("could not execute pw-dump") from exc

        if getattr(result, "returncode", None) != 0:
            raise PipeWireProbeError("pw-dump returned an unsuccessful status")
        raw = getattr(result, "stdout", None)
        if not isinstance(raw, bytes) or not raw or len(raw) > self._max_output:
            raise PipeWireProbeError("pw-dump output is empty or exceeds its limit")
        try:
            objects = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise PipeWireProbeError("pw-dump returned invalid JSON") from exc
        if not isinstance(objects, list):
            raise PipeWireProbeError("pw-dump root must be a JSON array")

        sources = sinks = 0
        for item in objects:
            if not isinstance(item, dict):
                raise PipeWireProbeError("pw-dump contains a malformed object")
            if item.get("type") != "PipeWire:Interface:Node":
                continue
            info = item.get("info")
            if not isinstance(info, dict):
                continue
            props = info.get("props")
            if not isinstance(props, dict):
                continue
            media_class = props.get("media.class")
            if media_class == "Audio/Source":
                sources += 1
            elif media_class == "Audio/Sink":
                sinks += 1

        return PipeWireCapabilityState(
            microphone=PipeWireDeviceState(sources > 0, sources),
            speaker=PipeWireDeviceState(sinks > 0, sinks),
        )
