"""Supervised one-shot client for ALPHA Isolation Runtime preflight.

Starts only a hash-pinned runtime executable in its dedicated stdio mode.
It performs a read-only preflight exchange; it grants no build authority.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import selectors
import signal
import stat
import subprocess
import time

from .runtime_protocol import MAX_FRAME_BYTES, PreflightResult, ProtocolError, _parse_response, _valid_request_id

MAX_STDIO_BYTES = MAX_FRAME_BYTES + 4
MIN_TIMEOUT_SECONDS = 0.1
MAX_TIMEOUT_SECONDS = 30.0


class RuntimeSupervisorError(RuntimeError):
    """Runtime identity, lifecycle, or transport failure."""


@dataclass(frozen=True)
class RuntimeBinary:
    path: Path
    sha256: str
    owner_uid: int


def _open_verified_runtime(binary: RuntimeBinary) -> tuple[int, Path]:
    """Open and hash the executable once; return the pinned descriptor for execve."""
    path = binary.path
    if not isinstance(path, Path) or not path.is_absolute():
        raise RuntimeSupervisorError("runtime path must be an absolute Path")
    if (
        not isinstance(binary.sha256, str)
        or len(binary.sha256) != 64
        or any(ch not in "0123456789abcdef" for ch in binary.sha256)
    ):
        raise RuntimeSupervisorError("runtime SHA-256 must be 64 lowercase hexadecimal characters")
    if type(binary.owner_uid) is not int or binary.owner_uid < 0:
        raise RuntimeSupervisorError("runtime owner UID must be a non-negative integer")
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise RuntimeSupervisorError("runtime executable is unavailable or is a symlink") from exc
    try:
        metadata = os.fstat(fd)
        if not stat.S_ISREG(metadata.st_mode):
            raise RuntimeSupervisorError("runtime must be a regular file")
        if metadata.st_uid != binary.owner_uid:
            raise RuntimeSupervisorError("runtime owner UID does not match trusted configuration")
        if metadata.st_mode & 0o222:
            raise RuntimeSupervisorError("runtime must be installed read-only")
        if metadata.st_mode & 0o111 == 0:
            raise RuntimeSupervisorError("runtime executable bit is missing")
        if os.read(fd, 4) != b"\x7fELF":
            raise RuntimeSupervisorError("runtime must be an ELF executable")
        os.lseek(fd, 0, os.SEEK_SET)
        digest = hashlib.sha256()
        while True:
            chunk = os.read(fd, 1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
        if digest.hexdigest() != binary.sha256:
            raise RuntimeSupervisorError("runtime executable SHA-256 mismatch")
        os.lseek(fd, 0, os.SEEK_SET)
        return fd, path
    except Exception:
        os.close(fd)
        raise


def verify_runtime_binary(binary: RuntimeBinary) -> Path:
    """Verify an absolute, non-writable ELF executable against its pinned digest."""
    fd, path = _open_verified_runtime(binary)
    os.close(fd)
    return path

def _request_frame(request_id: str) -> bytes:
    if not _valid_request_id(request_id):
        raise RuntimeSupervisorError("invalid runtime request ID")
    import json

    payload = json.dumps(
        {"protocol_version": 1, "request_id": request_id, "operation": "preflight"},
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    if not 1 <= len(payload) <= MAX_FRAME_BYTES:
        raise RuntimeSupervisorError("runtime request frame is outside protocol bounds")
    return len(payload).to_bytes(4, "big") + payload


def _kill_and_reap(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def run_preflight(
    binary: RuntimeBinary,
    request_id: str,
    timeout_seconds: float = 5.0,
) -> PreflightResult:
    """Launch, query, validate, and reap one runtime process under a hard deadline."""
    if (
        not isinstance(timeout_seconds, (int, float))
        or isinstance(timeout_seconds, bool)
        or not MIN_TIMEOUT_SECONDS <= timeout_seconds <= MAX_TIMEOUT_SECONDS
    ):
        raise RuntimeSupervisorError("timeout must be between 0.1 and 30 seconds")
    request = _request_frame(request_id)
    runtime_fd, executable = _open_verified_runtime(binary)
    deadline = time.monotonic() + float(timeout_seconds)

    # Execute through the already-verified open descriptor. This prevents a
    # path replacement between hashing the runtime and the kernel's exec.
    descriptor_path = f"/proc/self/fd/{runtime_fd}"
    try:
        process = subprocess.Popen(
            [descriptor_path, "serve-stdio"],
            executable=descriptor_path,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=str(executable.parent),
            env={"LANG": "C", "LC_ALL": "C"},
            close_fds=True,
            pass_fds=(runtime_fd,),
            start_new_session=True,
            bufsize=0,
        )
    except OSError as exc:
        raise RuntimeSupervisorError("could not start the verified Isolation Runtime") from exc
    finally:
        os.close(runtime_fd)

    output = bytearray()
    try:
        assert process.stdin is not None and process.stdout is not None
        process.stdin.write(request)
        process.stdin.close()

        selector = selectors.DefaultSelector()
        try:
            os.set_blocking(process.stdout.fileno(), False)
            selector.register(process.stdout, selectors.EVENT_READ)
            eof = False
            while not eof:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeSupervisorError("Isolation Runtime preflight timed out")
                events = selector.select(remaining)
                if not events:
                    raise RuntimeSupervisorError("Isolation Runtime preflight timed out")
                for key, _ in events:
                    chunk = os.read(key.fd, min(4096, MAX_STDIO_BYTES + 1 - len(output)))
                    if not chunk:
                        eof = True
                        selector.unregister(key.fileobj)
                        break
                    output.extend(chunk)
                    if len(output) > MAX_STDIO_BYTES:
                        raise RuntimeSupervisorError("Isolation Runtime response exceeded frame limit")
        finally:
            selector.close()

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeSupervisorError("Isolation Runtime preflight timed out")
        try:
            return_code = process.wait(timeout=remaining)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeSupervisorError("Isolation Runtime did not exit after preflight") from exc
        if return_code != 0:
            raise RuntimeSupervisorError(f"Isolation Runtime exited with status {return_code}")
        if len(output) < 5:
            raise RuntimeSupervisorError("Isolation Runtime returned an empty or truncated frame")
        frame_length = int.from_bytes(output[:4], "big")
        if frame_length == 0 or frame_length > MAX_FRAME_BYTES:
            raise RuntimeSupervisorError("Isolation Runtime returned an invalid frame length")
        if len(output) != frame_length + 4:
            raise RuntimeSupervisorError("Isolation Runtime returned trailing or truncated frame data")
        return _parse_response(bytes(output[4:]), request_id)
    except (BrokenPipeError, OSError, ProtocolError) as exc:
        raise RuntimeSupervisorError("Isolation Runtime preflight transport failed") from exc
    finally:
        _kill_and_reap(process)
        if process.stdin is not None:
            process.stdin.close()
        if process.stdout is not None:
            process.stdout.close()
