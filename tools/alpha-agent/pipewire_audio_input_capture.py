"""Guardian-gated, bounded PipeWire microphone capture.

This module captures raw PCM only. It does not perform speech recognition,
persist recordings, or infer OS permission from device presence. Every read
rechecks the latest authenticated Guardian snapshot before releasing samples.
"""
from __future__ import annotations

import os
import select
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable

from guardian_voice_gate import GuardianVoiceGate, GuardianVoiceSnapshot, VoiceAction


class AudioInputCaptureError(RuntimeError):
    """Microphone capture failed or violated its bounded PCM contract."""


class AudioInputAuthorizationError(PermissionError):
    """Guardian no longer authorizes microphone capture."""


@dataclass(frozen=True)
class PCMInputFormat:
    sample_rate_hz: int = 16000
    channels: int = 1
    encoding: str = "pcm_s16le"

    def __post_init__(self):
        if type(self.sample_rate_hz) is not int or not 8000 <= self.sample_rate_hz <= 48000:
            raise ValueError("sample rate must be an integer in [8000, 48000]")
        if type(self.channels) is not int or self.channels not in (1, 2):
            raise ValueError("channels must be mono or stereo")
        if self.encoding != "pcm_s16le":
            raise ValueError("only signed 16-bit little-endian PCM is supported")

    @property
    def frame_bytes(self) -> int:
        return self.channels * 2


class PipeWireAudioInputCapture:
    """Capture bounded PCM from the current user's PipeWire session.

    The supplied snapshot provider must be backed by the authenticated
    Guardian snapshot transport. A local boolean or UI toggle is not evidence.
    """

    def __init__(
        self,
        snapshot_provider: Callable[[], GuardianVoiceSnapshot],
        gate: GuardianVoiceGate,
        *,
        executable: str = "/usr/bin/pw-cat",
        audio_format: PCMInputFormat | None = None,
        max_chunk_bytes: int = 64 * 1024,
        max_total_bytes: int = 64 * 1024 * 1024,
        max_duration_seconds: float = 120.0,
        read_poll_seconds: float = 0.1,
        monotonic: Callable[[], float] = time.monotonic,
        process_factory: Callable[..., object] = subprocess.Popen,
        required_uid: int | None = None,
        required_gid: int | None = None,
        forbidden_gids: tuple[int, ...] = (),
    ):
        if not callable(snapshot_provider):
            raise TypeError("snapshot_provider must be callable")
        if not isinstance(gate, GuardianVoiceGate):
            raise TypeError("gate must be a GuardianVoiceGate")
        if not isinstance(executable, str) or not os.path.isabs(executable):
            raise ValueError("pw-cat executable must be an absolute path")
        if type(max_chunk_bytes) is not int or not 2 <= max_chunk_bytes <= 256 * 1024:
            raise ValueError("max_chunk_bytes must be in [2, 262144]")
        if max_chunk_bytes % 2:
            raise ValueError("max_chunk_bytes must be sample-aligned")
        if type(max_total_bytes) is not int or not max_chunk_bytes <= max_total_bytes <= 512 * 1024 * 1024:
            raise ValueError("max_total_bytes is outside supported bounds")
        if (isinstance(max_duration_seconds, bool)
                or not isinstance(max_duration_seconds, (int, float))
                or not 1 <= max_duration_seconds <= 600):
            raise ValueError("max_duration_seconds must be in [1, 600]")
        if (isinstance(read_poll_seconds, bool)
                or not isinstance(read_poll_seconds, (int, float))
                or not 0.01 <= read_poll_seconds <= 1):
            raise ValueError("read_poll_seconds must be in [0.01, 1]")
        if not callable(monotonic) or not callable(process_factory):
            raise TypeError("monotonic and process_factory must be callable")
        self._snapshot_provider = snapshot_provider
        self._gate = gate
        self._executable = executable
        self._format = audio_format or PCMInputFormat()
        if not isinstance(self._format, PCMInputFormat):
            raise TypeError("audio_format must be PCMInputFormat")
        self._max_chunk = max_chunk_bytes
        self._max_total = max_total_bytes
        self._max_duration = float(max_duration_seconds)
        self._poll = float(read_poll_seconds)
        self._clock = monotonic
        if required_uid is not None and (type(required_uid) is not int or required_uid < 1):
            raise ValueError("required_uid must be a positive system UID")
        if required_gid is not None and (type(required_gid) is not int or required_gid < 1):
            raise ValueError("required_gid must be a positive system GID")
        if (not isinstance(forbidden_gids, tuple)
                or any(type(gid) is not int or gid < 1 for gid in forbidden_gids)):
            raise ValueError("forbidden_gids must be a tuple of positive system GIDs")
        self._process_factory = process_factory
        self._required_uid = required_uid
        self._required_gid = required_gid
        self._forbidden_gids = frozenset(forbidden_gids)
        self._lock = threading.RLock()
        self._process = None
        self._starting = False
        self._started_at = None
        self._total_bytes = 0
        self._carry = b""
        self._closed = False

    @property
    def active(self) -> bool:
        with self._lock:
            return self._process is not None and not self._closed

    @property
    def total_bytes(self) -> int:
        with self._lock:
            return self._total_bytes

    def _authorize(self) -> None:
        try:
            snapshot = self._snapshot_provider()
            self._gate.authorize(VoiceAction.LISTEN, snapshot)
        except Exception as exc:
            raise AudioInputAuthorizationError(
                "Guardian denied or could not verify microphone capture"
            ) from exc

    def _validate_process_identity(self) -> None:
        """Refuse to start capture outside the explicitly isolated worker identity."""
        if self._required_uid is None and self._required_gid is None and not self._forbidden_gids:
            return
        try:
            effective_uid = os.geteuid()
            effective_gid = os.getegid()
            supplementary_groups = set(os.getgroups())
        except OSError as exc:
            raise AudioInputAuthorizationError("could not verify audio worker process identity") from exc
        if self._required_uid is not None and effective_uid != self._required_uid:
            raise AudioInputAuthorizationError("microphone worker is not running under alpha-voice UID")
        if self._required_gid is not None and effective_gid != self._required_gid:
            raise AudioInputAuthorizationError("microphone worker primary GID is not alpha-voice")
        if supplementary_groups.intersection(self._forbidden_gids):
            raise AudioInputAuthorizationError("microphone worker has a forbidden supplementary group")

    def start(self) -> None:
        with self._lock:
            if self._process is not None or self._closed or self._starting:
                raise AudioInputCaptureError("capture object is single-use")
            self._starting = True
        process = None
        try:
            self._validate_process_identity()
            self._authorize()
            if not shutil.which(self._executable):
                raise AudioInputCaptureError("PipeWire pw-cat executable is unavailable")
            command = [
                self._executable,
                "--record",
                "--raw",
                f"--rate={self._format.sample_rate_hz}",
                f"--channels={self._format.channels}",
                "--format=s16",
                "-",
            ]
            try:
                process = self._process_factory(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    start_new_session=True,
                    bufsize=0,
                )
            except OSError as exc:
                raise AudioInputCaptureError("could not start PipeWire microphone capture") from exc
            if getattr(process, "stdout", None) is None:
                raise AudioInputCaptureError("PipeWire capture did not expose a PCM stream")
            with self._lock:
                if self._closed:
                    raise AudioInputCaptureError("capture was stopped during startup")
                self._process = process
                self._started_at = self._clock()
                self._total_bytes = 0
                self._carry = b""
        except Exception:
            if process is not None:
                try:
                    process.terminate()
                    process.wait(timeout=0.5)
                except Exception:
                    try:
                        process.kill()
                    except Exception:
                        pass
                stream = getattr(process, "stdout", None)
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
            raise
        finally:
            with self._lock:
                self._starting = False

    def read_chunk(self, *, timeout_seconds: float = 0.25) -> bytes | None:
        if (isinstance(timeout_seconds, bool)
                or not isinstance(timeout_seconds, (int, float))
                or not 0 <= timeout_seconds <= 5):
            raise ValueError("timeout_seconds must be in [0, 5]")
        with self._lock:
            process = self._process
            if process is None or self._closed:
                raise AudioInputCaptureError("microphone capture is not active")
            started_at = self._started_at
        deadline = self._clock() + float(timeout_seconds)
        try:
            while True:
                self._authorize()
                if self._clock() - started_at > self._max_duration:
                    raise AudioInputCaptureError("microphone capture duration budget exceeded")
                if process.poll() is not None:
                    raise AudioInputCaptureError("PipeWire microphone capture process exited")
                remaining = deadline - self._clock()
                if remaining <= 0:
                    return None
                fd = process.stdout.fileno()
                readable, _, _ = select.select([fd], [], [], min(self._poll, remaining))
                if not readable:
                    continue
                raw = os.read(fd, self._max_chunk)
                if not raw:
                    raise AudioInputCaptureError("PipeWire microphone stream ended unexpectedly")
                data = self._carry + raw
                if len(data) % self._format.frame_bytes:
                    aligned = len(data) - (len(data) % self._format.frame_bytes)
                    self._carry = data[aligned:]
                    data = data[:aligned]
                else:
                    self._carry = b""
                if not data:
                    continue
                with self._lock:
                    if self._total_bytes + len(data) > self._max_total:
                        raise AudioInputCaptureError("microphone capture byte budget exceeded")
                    self._total_bytes += len(data)
                return data
        except AudioInputAuthorizationError:
            self.stop()
            raise
        except (OSError, ValueError, AudioInputCaptureError) as exc:
            self.stop()
            if isinstance(exc, AudioInputCaptureError):
                raise
            raise AudioInputCaptureError("PipeWire PCM capture failed closed") from exc

    def stop(self) -> bool:
        with self._lock:
            process, self._process = self._process, None
            if process is None:
                self._closed = True
                return False
            self._closed = True
        try:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=0.5)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass
        stream = getattr(process, "stdout", None)
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass
        return True

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_args):
        self.stop()
