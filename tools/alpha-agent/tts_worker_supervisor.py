"""OS-process supervisor for one-shot ALPHA TTS workers."""
from __future__ import annotations
import os, signal, socket, subprocess, sys, threading, time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator
from tts_contract import AudioChunk, SynthesisRequest
from tts_worker_protocol import WorkerRequest, TTSProtocolError, decode_audio_chunk, encode_request, read_frame, write_frame


class TTSWorkerError(RuntimeError):
    pass


@dataclass(frozen=True)
class TTSWorkerLimits:
    timeout_seconds: float = 45.0
    cpu_seconds: int = 40
    memory_bytes: int = 2 * 1024 * 1024 * 1024
    file_size_bytes: int = 32 * 1024 * 1024
    process_count: int = 32
    open_files: int = 64
    terminate_grace_seconds: float = 0.5

    def validate(self):
        if not 1 <= self.timeout_seconds <= 300:
            raise ValueError("timeout_seconds outside safe bounds")
        if not 1 <= self.cpu_seconds <= 300:
            raise ValueError("cpu_seconds outside safe bounds")
        if not 256 * 1024 * 1024 <= self.memory_bytes <= 16 * 1024 * 1024 * 1024:
            raise ValueError("memory_bytes outside safe bounds")
        if not 1024 <= self.file_size_bytes <= 256 * 1024 * 1024:
            raise ValueError("file_size_bytes outside safe bounds")
        if not 1 <= self.process_count <= 128 or not 16 <= self.open_files <= 256:
            raise ValueError("process_count or open_files outside safe bounds")
        if not 0 <= self.terminate_grace_seconds <= 5:
            raise ValueError("terminate_grace_seconds outside safe bounds")


@dataclass(frozen=True)
class TTSWorkerConfig:
    provider_id: str
    model_path: str
    worker_script: str

    def validate(self):
        if self.provider_id not in {"piper-tts", "voxcpm2"}:
            raise ValueError("provider is not allowlisted")
        if not isinstance(self.model_path, str) or not os.path.isabs(self.model_path):
            raise ValueError("model_path must be an absolute trusted path")
        if not isinstance(self.worker_script, str) or not os.path.isabs(self.worker_script):
            raise ValueError("worker_script must be an absolute trusted path")
        if not Path(self.worker_script).is_file():
            raise TTSWorkerError("worker entry point is unavailable")
        model = Path(self.model_path)
        if self.provider_id == "piper-tts" and (not model.is_file() or model.suffix.lower() != ".onnx"):
            raise TTSWorkerError("Piper model must be an existing local ONNX file")
        if self.provider_id == "voxcpm2" and not model.is_dir():
            raise TTSWorkerError("VoxCPM2 model must be an existing local directory")


class TTSWorkerSupervisor:
    def __init__(self, providers: dict[str, TTSWorkerConfig], *, limits=None, monotonic=time.monotonic):
        if not isinstance(providers, dict) or not providers:
            raise ValueError("a non-empty provider allowlist is required")
        for key, config in providers.items():
            if not isinstance(config, TTSWorkerConfig) or key != config.provider_id:
                raise ValueError("provider map keys must match worker configs")
            config.validate()
        if os.name != "posix" or not hasattr(os, "killpg"):
            raise TTSWorkerError("worker supervision requires POSIX process groups")
        self._providers = dict(providers)
        self._limits = limits or TTSWorkerLimits()
        self._limits.validate()
        self._monotonic = monotonic
        self._lock = threading.RLock()
        self._active_process = None
        self._active_socket = None
        self._revoked = False

    @property
    def active(self):
        with self._lock:
            return self._active_process is not None and self._active_process.poll() is None

    def _spawn(self, config, child_fd):
        import resource
        limits = self._limits
        def apply_limits():
            resource.setrlimit(resource.RLIMIT_CPU, (limits.cpu_seconds, limits.cpu_seconds))
            resource.setrlimit(resource.RLIMIT_AS, (limits.memory_bytes, limits.memory_bytes))
            resource.setrlimit(resource.RLIMIT_FSIZE, (limits.file_size_bytes, limits.file_size_bytes))
            resource.setrlimit(resource.RLIMIT_NPROC, (limits.process_count, limits.process_count))
            resource.setrlimit(resource.RLIMIT_NOFILE, (limits.open_files, limits.open_files))
        env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": "/tmp"}
        command = [sys.executable, config.worker_script, "--socket-fd", str(child_fd),
                   "--provider-id", config.provider_id, "--model-path", config.model_path]
        return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, close_fds=True, pass_fds=(child_fd,), env=env,
            cwd=str(Path(config.worker_script).parent), start_new_session=True, preexec_fn=apply_limits)

    def _terminate(self, process):
        if process is None or process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            process.wait(timeout=self._limits.terminate_grace_seconds)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()

    @property
    def revoked(self):
        with self._lock:
            return self._revoked

    def cancel_current(self):
        with self._lock:
            process, channel = self._active_process, self._active_socket
            if process is None or process.poll() is not None:
                return False
            if channel is not None:
                try:
                    channel.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                channel.close()
            self._terminate(process)
            return True

    def revoke(self):
        """Permanently revoke this one-session worker, including not-yet-started work."""
        with self._lock:
            self._revoked = True
        return self.cancel_current()

    def synthesize(self, request: SynthesisRequest, provider_id: str) -> Iterator[AudioChunk]:
        if not isinstance(request, SynthesisRequest):
            raise TTSWorkerError("request must be a validated SynthesisRequest")
        if len(request.text) > 4000:
            raise TTSWorkerError("worker request exceeds 4000-character limit")
        config = self._providers.get(provider_id)
        if config is None:
            raise TTSWorkerError("provider is not allowlisted")
        with self._lock:
            if self._revoked:
                raise TTSWorkerError("TTS worker was permanently revoked")
            if self._active_process is not None and self._active_process.poll() is None:
                raise TTSWorkerError("a TTS worker is already active")
            parent, child = socket.socketpair()
            try:
                process = self._spawn(config, child.fileno())
            except Exception:
                parent.close()
                child.close()
                raise
            child.close()
            self._active_process, self._active_socket = process, parent
        deadline = self._monotonic() + self._limits.timeout_seconds
        expected_sequence, saw_final = 0, False
        try:
            write_frame(parent, encode_request(WorkerRequest(request.request_id, request.text, provider_id)))
            while not saw_final:
                remaining = deadline - self._monotonic()
                if remaining <= 0:
                    raise TTSWorkerError("TTS worker deadline exceeded")
                parent.settimeout(remaining)
                try:
                    frame = read_frame(parent)
                except (OSError, TTSProtocolError) as exc:
                    raise TTSWorkerError("TTS worker transport failed") from exc
                chunk = decode_audio_chunk(frame)
                if chunk.request_id != request.request_id or chunk.sequence != expected_sequence:
                    raise TTSWorkerError("TTS worker returned mismatched or discontinuous audio")
                expected_sequence += 1
                saw_final = chunk.final
                yield chunk
            try:
                return_code = process.wait(timeout=max(0.01, deadline - self._monotonic()))
            except subprocess.TimeoutExpired as exc:
                raise TTSWorkerError("worker did not exit after final audio") from exc
            if return_code != 0:
                raise TTSWorkerError("TTS worker exited unsuccessfully")
        except (socket.timeout, OSError, TTSProtocolError) as exc:
            raise TTSWorkerError("TTS worker failed or exceeded its deadline") from exc
        finally:
            with self._lock:
                if self._active_socket is parent:
                    self._active_socket = None
                    self._active_process = None
            try:
                parent.close()
            except OSError:
                pass
            if process.poll() is None:
                self._terminate(process)
