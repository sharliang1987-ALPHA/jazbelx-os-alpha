"""Bounded PipeWire playback sink for raw PCM supplied by AudioOutputPump.

The adapter invokes pw-cat without a shell and owns one playback process.
It does not perform authorization; AudioOutputPump must recheck Guardian.
"""
from __future__ import annotations

import shutil
import subprocess
import threading
from typing import Callable

from audio_output_pump import PCMOutputFormat


class PipeWireSinkError(RuntimeError):
    """PipeWire playback could not be started or completed safely."""


class PipeWirePCMSink:
    def __init__(
        self,
        audio_format: PCMOutputFormat | None = None,
        *,
        executable: str = "/usr/bin/pw-cat",
        process_factory: Callable[..., object] = subprocess.Popen,
        drain_timeout_seconds: float = 8.0,
        terminate_timeout_seconds: float = 0.5,
    ):
        self._format = audio_format or PCMOutputFormat()
        if not isinstance(self._format, PCMOutputFormat):
            raise TypeError("audio_format must be PCMOutputFormat")
        if not isinstance(executable, str) or not executable.startswith("/") or len(executable) > 256:
            raise ValueError("pw-cat executable must be an absolute bounded path")
        if not callable(process_factory):
            raise TypeError("process_factory must be callable")
        if not isinstance(drain_timeout_seconds, (int, float)) or not 0.1 <= drain_timeout_seconds <= 60:
            raise ValueError("drain timeout must be in [0.1, 60] seconds")
        if not isinstance(terminate_timeout_seconds, (int, float)) or not 0.05 <= terminate_timeout_seconds <= 5:
            raise ValueError("terminate timeout must be in [0.05, 5] seconds")
        self._executable = executable
        self._process_factory = process_factory
        self._drain_timeout = float(drain_timeout_seconds)
        self._terminate_timeout = float(terminate_timeout_seconds)
        self._lock = threading.RLock()
        self._process = None
        self._stdin = None
        self._closed = False
        self._aborted = False

    def _command(self) -> list[str]:
        return [
            self._executable, "--playback", "--raw", "--format", "s16",
            "--rate", str(self._format.sample_rate_hz),
            "--channels", str(self._format.channels), "-",
        ]

    def _ensure_started(self):
        with self._lock:
            if self._aborted or self._closed:
                raise PipeWireSinkError("PipeWire sink is no longer available")
            if self._process is not None:
                return self._process, self._stdin
            if not shutil.which(self._executable):
                raise PipeWireSinkError("pw-cat is not installed at the configured path")
            try:
                process = self._process_factory(
                    self._command(), stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    close_fds=True,
                )
            except OSError as exc:
                raise PipeWireSinkError("could not start PipeWire playback") from exc
            if getattr(process, "stdin", None) is None:
                try:
                    process.terminate()
                    process.wait(timeout=self._terminate_timeout)
                except Exception:
                    try:
                        process.kill()
                    except Exception:
                        pass
                raise PipeWireSinkError("pw-cat did not expose its PCM input pipe")
            self._process = process
            self._stdin = process.stdin
            return process, self._stdin

    def write(self, payload: bytes) -> None:
        if not isinstance(payload, bytes) or not payload:
            raise PipeWireSinkError("PCM payload must be non-empty bytes")
        process, stream = self._ensure_started()
        if stream is None:
            raise PipeWireSinkError("PipeWire input is already closed")
        if process.poll() is not None:
            raise PipeWireSinkError("PipeWire playback process exited unexpectedly")
        try:
            stream.write(payload)
            stream.flush()
        except (BrokenPipeError, OSError, ValueError) as exc:
            raise PipeWireSinkError("PipeWire stopped accepting PCM data") from exc

    def drain(self) -> None:
        with self._lock:
            if self._aborted:
                raise PipeWireSinkError("PipeWire playback was aborted")
            process = self._process
            stream, self._stdin = self._stdin, None
            self._closed = True
        if process is None:
            raise PipeWireSinkError("no PCM data was submitted to PipeWire")
        try:
            if stream is not None:
                stream.close()
            returncode = process.wait(timeout=self._drain_timeout)
        except subprocess.TimeoutExpired as exc:
            self.abort()
            raise PipeWireSinkError("PipeWire playback drain timed out") from exc
        except (BrokenPipeError, OSError, ValueError) as exc:
            self.abort()
            raise PipeWireSinkError("PipeWire playback failed while draining") from exc
        if returncode != 0:
            self.abort()
            raise PipeWireSinkError(f"pw-cat exited with status {returncode}")

    def abort(self) -> None:
        with self._lock:
            self._aborted = True
            process, self._process = self._process, None
            self._stdin = None
        if process is None:
            return
        try:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=self._terminate_timeout)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=self._terminate_timeout)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass
