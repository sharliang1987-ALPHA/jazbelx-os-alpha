"""Fail-closed launcher for the isolated ALPHA ASR worker via systemd.

The desktop process never changes UID itself and never invokes a shell. systemd
creates a transient service under the dedicated non-login worker identity.
Authorization to create/stop that system service remains a host polkit/systemd
policy requirement; denial is surfaced as a launch failure.
"""
from __future__ import annotations

import grp
import pwd
import subprocess
import threading
import uuid
from pathlib import Path


class AlphaSystemdASRLauncherError(RuntimeError):
    pass


class _SystemdWorkerHandle:
    def __init__(self, process, unit_name, transcript_callback, *, popen=subprocess.Popen,
                 run=subprocess.run):
        self._process = process
        self._unit_name = unit_name
        self._callback = transcript_callback
        self._run = run
        self._lock = threading.Lock()
        self._closed = False
        self._reader = threading.Thread(target=self._read_output,
                                        name="alpha-asr-transcript-reader", daemon=True)
        self._reader.start()

    def _read_output(self):
        stream = self._process.stdout
        if stream is None:
            return
        try:
            while True:
                line = stream.readline(16385)
                if not line:
                    return
                if len(line) > 16384:
                    self.terminate()
                    return
                self._callback(line)
        except Exception:
            # The input host owns protocol validation and revocation. A callback
            # failure terminates the transient service rather than leaking output.
            self.terminate()

    def poll(self):
        return self._process.poll()

    def terminate(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
        try:
            self._run(["/usr/bin/systemctl", "stop", self._unit_name],
                      check=False, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL, timeout=5)
        except Exception:
            pass
        if self._process.poll() is None:
            try:
                self._process.terminate()
                self._process.wait(timeout=1)
            except Exception:
                try:
                    self._process.kill()
                except Exception:
                    pass
        if self._reader is not threading.current_thread():
            self._reader.join(timeout=1)

    def wait(self, timeout=None):
        return self._process.wait(timeout=timeout)

    def kill(self):
        self.terminate()
        if self._process.poll() is None:
            self._process.kill()


class AlphaSystemdASRWorkerLauncher:
    """Start only the fixed ASR worker as alpha-voice with transport-only access."""

    WORKER = "/usr/lib/alpha/alpha_voice_asr_worker.py"
    REQUIRED_FLAGS = (
        "--pcm-socket", "--snapshot-socket", "--broker-uid", "--desktop-uid",
        "--worker-uid", "--transport-gid", "--session-id", "--generation",
        "--model-dir", "--profile",
    )

    def __init__(self, *, systemd_run="/usr/bin/systemd-run",
                 worker_uid=None, worker_gid=None, transport_gid=None,
                 popen=subprocess.Popen, run=subprocess.run):
        try:
            account = pwd.getpwnam("alpha-voice")
            primary = grp.getgrnam("alpha-voice")
            transport = grp.getgrnam("alpha-voice-transport")
        except KeyError as exc:
            raise AlphaSystemdASRLauncherError("dedicated ASR account/groups are unavailable") from exc
        self.worker_uid = account.pw_uid if worker_uid is None else worker_uid
        self.worker_gid = primary.gr_gid if worker_gid is None else worker_gid
        self.transport_gid = transport.gr_gid if transport_gid is None else transport_gid
        if (self.worker_uid < 1 or self.worker_gid < 1 or self.transport_gid < 1
                or account.pw_uid != self.worker_uid or primary.gr_gid != self.worker_gid
                or transport.gr_gid != self.transport_gid
                or account.pw_gid != self.worker_gid
                or account.pw_shell != "/usr/sbin/nologin"
                or account.pw_dir != "/nonexistent"):
            raise AlphaSystemdASRLauncherError("ASR worker identity does not match the provisioned system account")
        self.systemd_run = str(systemd_run)
        if not Path(self.systemd_run).is_absolute():
            raise AlphaSystemdASRLauncherError("systemd-run path must be absolute")
        self._popen, self._run = popen, run

    def _validate_argv(self, argv):
        if not isinstance(argv, (list, tuple)) or len(argv) < 2:
            raise AlphaSystemdASRLauncherError("worker argv is invalid")
        if argv[0] != "/usr/bin/python3" or argv[1] != self.WORKER:
            raise AlphaSystemdASRLauncherError("launcher only permits the fixed ALPHA ASR worker")
        args = list(argv[2:])
        if len(args) != len(self.REQUIRED_FLAGS) * 2:
            raise AlphaSystemdASRLauncherError("ASR worker argument count is invalid")
        values = {}
        for index in range(0, len(args), 2):
            flag, value = args[index:index + 2]
            if flag not in self.REQUIRED_FLAGS or flag in values or not isinstance(value, str) or not value:
                raise AlphaSystemdASRLauncherError("ASR worker arguments are malformed")
            values[flag] = value
        if set(values) != set(self.REQUIRED_FLAGS):
            raise AlphaSystemdASRLauncherError("ASR worker arguments are incomplete")
        if values["--worker-uid"] != str(self.worker_uid):
            raise AlphaSystemdASRLauncherError("requested worker UID does not match alpha-voice")
        if values["--transport-gid"] != str(self.transport_gid):
            raise AlphaSystemdASRLauncherError("requested transport GID does not match alpha-voice-transport")
        for flag in ("--broker-uid", "--desktop-uid", "--worker-uid",
                     "--transport-gid", "--generation"):
            value = values[flag]
            if not value.isascii() or not value.isdecimal() or int(value) < 1:
                raise AlphaSystemdASRLauncherError(flag + " must be a positive decimal integer")
        session_id = values["--session-id"]
        if (not session_id or len(session_id) > 128 or "\\x00" in session_id):
            raise AlphaSystemdASRLauncherError("Guardian session binding is invalid")
        for flag in ("--pcm-socket", "--snapshot-socket", "--model-dir", "--profile"):
            if not Path(values[flag]).is_absolute():
                raise AlphaSystemdASRLauncherError(flag + " must be an absolute path")
        return values

    def __call__(self, argv, transcript_callback):
        if not callable(transcript_callback):
            raise TypeError("transcript_callback must be callable")
        self._validate_argv(argv)
        unit = "alpha-asr-" + uuid.uuid4().hex
        command = [
            self.systemd_run, "--system", "--pipe", "--wait", "--collect",
            "--unit=" + unit, "--service-type=exec",
            "--property=User=alpha-voice",
            "--property=Group=alpha-voice",
            "--property=SupplementaryGroups=alpha-voice-transport",
            "--property=NoNewPrivileges=yes",
            "--property=PrivateDevices=yes",
            "--property=ProtectSystem=strict",
            "--property=ProtectHome=yes",
            "--property=ProtectKernelTunables=yes",
            "--property=ProtectKernelModules=yes",
            "--property=ProtectControlGroups=yes",
            "--property=ProtectClock=yes",
            "--property=ProtectHostname=yes",
            "--property=ProtectProc=invisible",
            "--property=ProcSubset=pid",
            "--property=PrivateTmp=yes",
            "--property=PrivateNetwork=yes",
            "--property=RestrictNamespaces=yes",
            "--property=SystemCallFilter=@system-service",
            "--property=SystemCallArchitectures=native",
            "--property=MemoryMax=4G",
            "--property=CPUQuota=400%",
            "--property=TasksMax=64",
            "--property=LimitNOFILE=256",
            "--property=RestrictSUIDSGID=yes",
            "--property=LockPersonality=yes",
            "--property=RestrictAddressFamilies=AF_UNIX",
            "--property=CapabilityBoundingSet=",
            "--property=AmbientCapabilities=",
            "--property=UMask=0077",
            "--property=RuntimeMaxSec=1h",
            "--", *argv,
        ]
        try:
            process = self._popen(command, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  text=True, encoding="utf-8", errors="strict",
                                  bufsize=1, close_fds=True)
        except OSError as exc:
            raise AlphaSystemdASRLauncherError("could not request isolated systemd ASR service") from exc
        return _SystemdWorkerHandle(process, unit, transcript_callback, run=self._run)
