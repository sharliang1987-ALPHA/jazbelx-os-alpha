"""Supervised Blender job runner for ALPHA digital-human assets.

Only named operations are accepted. No shell, arbitrary script path, or
model-supplied command is executed. Blender is explicitly configured and all
job outputs are isolated beneath the configured workspace.
"""
from __future__ import annotations
import json
import os
import re
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


class BuildError(RuntimeError):
    """A 3D build request was invalid or execution failed safely."""


@dataclass(frozen=True)
class BuildResult:
    job_id: str
    operation: str
    status: str
    output_dir: str
    report_path: str
    return_code: int
    elapsed_seconds: float


_OPERATIONS = {
    "body_blockout": "build_alpha_body_blockout.py",
    "face_blockout": "build_alpha_face_blockout.py",
    "face_features_blockout": "add_alpha_face_feature_blockout.py",
    "face_details_blockout": "add_alpha_face_detail_blockout.py",
}
_JOB_ID = re.compile(r"^[a-f0-9]{32}$")


class Alpha3DBuildOrchestrator:
    """Run allowlisted Blender scripts with bounded time and artifact output."""

    def __init__(self, *, blender_executable, scripts_dir, workspace_dir,
                 timeout_seconds=900, max_output_bytes=64 * 1024 * 1024,
                 max_log_bytes=256 * 1024):
        self.blender = Path(blender_executable).resolve()
        self.scripts_dir = Path(scripts_dir).resolve()
        self.workspace = Path(workspace_dir).resolve()
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 3600:
            raise BuildError("timeout_seconds must be between 1 and 3600")
        if type(max_output_bytes) is not int or not 1024 <= max_output_bytes <= 2**31:
            raise BuildError("max_output_bytes is outside the permitted range")
        if type(max_log_bytes) is not int or not 1024 <= max_log_bytes <= 2**24:
            raise BuildError("max_log_bytes is outside the permitted range")
        if not self.blender.is_file() or not os.access(self.blender, os.X_OK):
            raise BuildError("configured Blender executable is unavailable")
        if not self.scripts_dir.is_dir():
            raise BuildError("configured ALPHA Blender scripts directory is unavailable")
        self.workspace.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.timeout_seconds = timeout_seconds
        self.max_output_bytes = max_output_bytes
        self.max_log_bytes = max_log_bytes

    def available_operations(self):
        return tuple(sorted(name for name, filename in _OPERATIONS.items()
                            if (self.scripts_dir / filename).is_file()))

    def run(self, operation: str, *, parameters: Mapping | None = None) -> BuildResult:
        if operation not in _OPERATIONS:
            raise BuildError("requested 3D operation is not allowlisted")
        if parameters:
            raise BuildError("this operation does not accept caller parameters")
        script = (self.scripts_dir / _OPERATIONS[operation]).resolve()
        if script.parent != self.scripts_dir or not script.is_file():
            raise BuildError("allowlisted build script is missing or unsafe")
        job_id = uuid.uuid4().hex
        job_dir = (self.workspace / job_id).resolve()
        if job_dir.parent != self.workspace:
            raise BuildError("invalid job directory")
        job_dir.mkdir(mode=0o700)
        report = job_dir / "build-report.json"
        log_path = job_dir / "blender.log"
        command = [str(self.blender), "--background", "--factory-startup",
                   "--python-exit-code", "17", "--python", str(script)]
        started = time.monotonic()
        return_code = -1
        try:
            with log_path.open("xb") as log:
                proc = subprocess.Popen(
                    command, cwd=str(job_dir), stdin=subprocess.DEVNULL,
                    stdout=log, stderr=subprocess.STDOUT, shell=False,
                    close_fds=True, env={"PATH": os.defpath, "HOME": str(job_dir),
                                         "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"})
                try:
                    return_code = proc.wait(timeout=self.timeout_seconds)
                except subprocess.TimeoutExpired as exc:
                    proc.kill()
                    proc.wait()
                    raise BuildError("Blender build timed out") from exc
            if log_path.stat().st_size > self.max_log_bytes:
                raise BuildError("Blender log exceeded the configured size limit")
            if return_code != 0:
                raise BuildError(f"Blender build failed with exit code {return_code}")
            total = sum(p.stat().st_size for p in job_dir.rglob("*") if p.is_file())
            if total > self.max_output_bytes:
                raise BuildError("3D build output exceeded the configured size limit")
            elapsed = round(time.monotonic() - started, 3)
            data = {
                "schema_version": "1.0", "job_id": job_id,
                "operation": operation, "status": "completed",
                "return_code": return_code, "elapsed_seconds": elapsed,
                "script": script.name,
                "limitations": [
                    "Process success does not certify anatomical likeness or deformation.",
                    "No asset is promoted to the active ALPHA model automatically.",
                    "Human approval and downstream geometry/rig validation remain required.",
                ],
            }
            report.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            return BuildResult(job_id, operation, "completed", str(job_dir),
                               str(report), return_code, elapsed)
        except Exception:
            if not report.exists():
                report.write_text(json.dumps({
                    "schema_version": "1.0", "job_id": job_id,
                    "operation": operation, "status": "failed",
                    "return_code": return_code,
                }, indent=2) + "\n", encoding="utf-8")
            raise

    def inspect_job(self, job_id: str) -> dict:
        if not isinstance(job_id, str) or not _JOB_ID.fullmatch(job_id):
            raise BuildError("invalid job id")
        directory = (self.workspace / job_id).resolve()
        if directory.parent != self.workspace:
            raise BuildError("invalid job path")
        report = directory / "build-report.json"
        if not report.is_file() or report.is_symlink():
            raise BuildError("job report is unavailable")
        try:
            value = json.loads(report.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise BuildError("job report is invalid") from exc
        if value.get("job_id") != job_id:
            raise BuildError("job report identity mismatch")
        return value
