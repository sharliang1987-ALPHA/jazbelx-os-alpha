#!/usr/bin/env python3
"""Static contract checks for ALPHA's Linux process supervisor."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "alpha-layer/component-sdk/supervisor/src/lib.rs").read_text()
MANIFEST = (ROOT / "alpha-layer/component-sdk/supervisor/Cargo.toml").read_text()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    require('#![cfg(all(target_os = "linux", target_pointer_width = "64"))]' in SOURCE, "supervisor must be gated to 64-bit Linux")
    require("fs::canonicalize(approved_root)" in SOURCE, "approved root must be canonicalized")
    require("path.starts_with(&self.approved_root)" in SOURCE, "executable must remain inside approved root")
    require("metadata.is_file()" in SOURCE, "executable must be a regular file")
    require("metadata.permissions().mode() & 0o111" in SOURCE, "executable bit must be checked")
    require("ExecutableFormatUnsupported" in SOURCE and 'b"\\x7fELF"' in SOURCE,
            "only approved-root ELF binaries may be launched")
    require(".env_clear()" in SOURCE, "child environment must not be inherited")
    require('.env("ALPHA_COMPONENT_ID", component_id)' in SOURCE, "child identity must be explicit")
    require("Stdio::null()" in SOURCE, "child stdio must not inherit Runtime descriptors")
    require("command.spawn()" in SOURCE, "managed process launch missing")
    require("child.try_wait()" in SOURCE, "child liveness must be polled")
    require("managed.child.kill()" in SOURCE and "managed.child.wait()" in SOURCE,
            "stop must terminate and reap the child")
    require("managed.pid == peer.pid" in SOURCE, "peer PID must match exact managed process")
    require("managed.child.try_wait()" in SOURCE and "managed.state = ProcessState::Exited" in SOURCE,
            "exited process must lose peer authorization")
    require("let mut child = match command.spawn()" in SOURCE,
            "spawned process handle must remain available for cleanup")
    require("managed.uid == peer.uid" in SOURCE and "managed.gid == peer.gid" in SOURCE,
            "peer UID/GID must match launch credentials")
    require("MAX_ARGUMENTS" in SOURCE and "MAX_ARGUMENT_BYTES" in SOURCE,
            "argument input must be bounded")
    require("impl Drop for ProcessSupervisor" in SOURCE, "supervisor drop must clean up managed children")
    require("pub struct ResourceLimits" in SOURCE, "resource limit profile missing")
    require("command.pre_exec" in SOURCE, "limits must be applied before exec")
    require("command.pre_exec(move ||" in SOURCE and "unsafe { apply_child_limits(limits)?; }" in SOURCE, "pre-exec syscall boundary must be explicit")
    require("setrlimit(resource, &limit)" in SOURCE, "kernel rlimits are not applied")
    require("apply(0, limits.cpu_seconds)" in SOURCE, "CPU time limit missing")
    require("apply(1, limits.max_file_bytes)" in SOURCE, "file size limit missing")
    require("apply(7, limits.max_open_files)" in SOURCE, "open file limit missing")
    require("apply(9, limits.address_space_bytes)" in SOURCE, "address-space limit missing")
    require("setpgid(0, 0)" in SOURCE, "child process group isolation missing")
    require("kill(-pid, 9)" in SOURCE, "process-group termination missing")
    require('target_pointer_width = "64"' in SOURCE, "rlimit ABI must be architecture-gated")
    require('[dependencies]' in MANIFEST, "crate manifest missing")
    require("alpha_isolation_runtime::cgroup_v2" in SOURCE, "supervisor must use shared cgroup runtime")
    require("pub fn launch_in_cgroup" in SOURCE, "cgroup-backed launch API missing")
    require("AdmissionRequired" in SOURCE, "public launch must fail closed until verified admission is wired")
    require("Err(SupervisorError::AdmissionRequired)" in SOURCE, "unadmitted launch path must never spawn")
    require("#[cfg(test)]\n    fn launch_internal(" in SOURCE, "raw process spawn primitive must not exist in production builds")
    require("scope.pre_exec_hook()" in SOURCE, "test-only cgroup attachment path must preserve pre-exec ordering")
    require("scope.kill_all()" in SOURCE, "cgroup descendants must be terminated")
    require("scope.remove_if_empty()" in SOURCE, "scope cleanup must require emptiness")
    require('alpha-isolation-runtime = { path = "../../isolation-runtime" }' in MANIFEST, "shared isolation runtime dependency missing")
    print("PASS: ALPHA process supervisor static contract (37 assertions)")


if __name__ == "__main__":
    main()
