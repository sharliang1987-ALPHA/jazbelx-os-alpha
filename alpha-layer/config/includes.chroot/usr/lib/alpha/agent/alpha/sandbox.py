"""Fail-closed Linux process sandbox for ALPHA AGENT.

This is an execution boundary, not an authorization system. Callers must obtain
PermissionBroker approval before invoking it. There is deliberately no
unsandboxed fallback when bubblewrap or Linux namespaces are unavailable.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence


@dataclass(frozen=True)
class SandboxLimits:
    timeout_seconds: int = 30
    cpu_seconds: int = 20
    memory_bytes: int = 512 * 1024 * 1024
    file_size_bytes: int = 8 * 1024 * 1024
    process_count: int = 32
    open_files: int = 64

    def validate(self) -> None:
        if not 1 <= self.timeout_seconds <= 300:
            raise ValueError("timeout_seconds must be between 1 and 300")
        if not 1 <= self.cpu_seconds <= 300:
            raise ValueError("cpu_seconds must be between 1 and 300")
        if not 64 * 1024 * 1024 <= self.memory_bytes <= 4 * 1024 * 1024 * 1024:
            raise ValueError("memory_bytes must be between 64 MiB and 4 GiB")
        if not 1024 <= self.file_size_bytes <= 64 * 1024 * 1024:
            raise ValueError("file_size_bytes must be between 1 KiB and 64 MiB")
        if not 1 <= self.process_count <= 128 or not 16 <= self.open_files <= 256:
            raise ValueError("process_count or open_files is outside its safe range")


@dataclass(frozen=True)
class SandboxResult:
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False


class SandboxUnavailable(RuntimeError):
    """Raised when the required OS isolation cannot be established."""


class SandboxRunner:
    """Run allowlisted executables in a network-isolated bubblewrap namespace."""

    def __init__(
        self,
        workspace: str | Path,
        executables: Mapping[str, str],
        *,
        limits: SandboxLimits | None = None,
        bwrap_path: str | None = None,
    ):
        self.workspace = Path(workspace).resolve(strict=True)
        if not self.workspace.is_dir():
            raise ValueError("workspace must be an existing directory")
        self.executables = dict(executables)
        if not self.executables:
            raise ValueError("At least one executable must be explicitly allowlisted")
        for name, path in self.executables.items():
            if not name or not isinstance(path, str) or not Path(path).is_absolute():
                raise ValueError("Executable allowlist entries require names and absolute paths")
        self.limits = limits or SandboxLimits()
        self.limits.validate()
        self._bwrap_path = bwrap_path

    def _bubblewrap(self) -> str:
        path = self._bwrap_path or shutil.which("bwrap")
        if not path or not Path(path).is_file():
            raise SandboxUnavailable("bubblewrap is not installed; refusing unsandboxed execution")
        if not sys_platform_linux():
            raise SandboxUnavailable("The process sandbox is supported only on Linux")
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            raise SandboxUnavailable(
                "The sandbox must run as an unprivileged host user; refusing root execution."
            )
        return path

    def _build_command(self, executable: str, args: Sequence[str]) -> list[str]:
        if executable not in self.executables:
            raise PermissionError("Executable is not in the sandbox allowlist")
        if isinstance(args, (str, bytes)) or not isinstance(args, Sequence):
            raise ValueError("args must be a sequence of individual strings")
        if any(not isinstance(arg, str) or "\x00" in arg for arg in args):
            raise ValueError("Arguments must be strings without NUL bytes")
        target = self.executables[executable]
        if not Path(target).is_file():
            raise SandboxUnavailable("Allowlisted executable does not exist")
        bwrap = self._bubblewrap()
        command = [
            bwrap, "--die-with-parent", "--new-session", "--unshare-all",
            "--ro-bind", "/usr", "/usr",
        ]
        for runtime_dir in ("/bin", "/sbin", "/lib", "/lib64"):
            if Path(runtime_dir).exists():
                command += ["--ro-bind", runtime_dir, runtime_dir]
        command += [
            "--ro-bind", "/etc", "/etc",
            # Current worker operations are read-only. Do not expose a writable
            # host workspace until a separately reviewed write capability exists.
            "--ro-bind", str(self.workspace), "/workspace",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
            "--chdir", "/workspace", "--clearenv",
            "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin",
            "--setenv", "HOME", "/tmp",
            "--setenv", "LANG", "C.UTF-8",
            "--", target, *args,
        ]
        return command

    def run(self, executable: str, args: Sequence[str] = ()) -> SandboxResult:
        command = self._build_command(executable, args)
        import resource

        limits = self.limits

        def apply_limits() -> None:
            resource.setrlimit(resource.RLIMIT_CPU, (limits.cpu_seconds, limits.cpu_seconds))
            resource.setrlimit(resource.RLIMIT_AS, (limits.memory_bytes, limits.memory_bytes))
            resource.setrlimit(resource.RLIMIT_FSIZE, (limits.file_size_bytes, limits.file_size_bytes))
            resource.setrlimit(resource.RLIMIT_NPROC, (limits.process_count, limits.process_count))
            resource.setrlimit(resource.RLIMIT_NOFILE, (limits.open_files, limits.open_files))

        with tempfile.TemporaryFile() as stdout_file, tempfile.TemporaryFile() as stderr_file:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=stdout_file,
                stderr=stderr_file,
                env={},
                close_fds=True,
                start_new_session=True,
                preexec_fn=apply_limits,
            )
            timed_out = False
            try:
                process.wait(timeout=limits.timeout_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
            stdout_file.seek(0)
            stderr_file.seek(0)
            stdout = stdout_file.read(limits.file_size_bytes + 1)
            stderr = stderr_file.read(limits.file_size_bytes + 1)
        return SandboxResult(
            returncode=process.returncode,
            stdout=stdout[:limits.file_size_bytes].decode("utf-8", errors="replace"),
            stderr=stderr[:limits.file_size_bytes].decode("utf-8", errors="replace"),
            timed_out=timed_out,
        )


def sys_platform_linux() -> bool:
    return os.name == "posix" and Path("/proc").is_dir()
