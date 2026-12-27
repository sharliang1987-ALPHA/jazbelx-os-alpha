#!/usr/bin/env python3
"""Static contract checks for explicit delegated cgroup v2 scopes."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "alpha-layer/isolation-runtime/src/cgroup_v2.rs").read_text()
LIB = (ROOT / "alpha-layer/isolation-runtime/src/lib.rs").read_text()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    require("pub mod cgroup_v2;" in LIB, "cgroup manager must be exported")
    require("pub struct CgroupV2Manager" in SOURCE, "manager missing")
    require("fs::canonicalize(delegated_root)" in SOURCE, "delegated root must be canonicalized")
    require('"cpu", "memory", "pids"' in SOURCE, "required controllers must be checked")
    require("cgroup.subtree_control" in SOURCE, "controllers must already be delegated")
    require("pub fn prepare_scope" in SOURCE, "scope preparation API missing")
    require("policy.cgroup_v2_plan()" in SOURCE, "policy must be validated before provisioning")
    require("memory.max" in SOURCE and "memory.high" in SOURCE, "memory limits missing")
    require("cpu.max" in SOURCE and "pids.max" in SOURCE, "CPU/PID limits missing")
    require("write_and_verify" in SOURCE, "each limit must be read back")
    require("pub fn pre_exec_hook" in SOURCE, "pre-exec attach hook missing")
    require("attach_current_process(&path)" in SOURCE, "child self-attachment missing")
    require('write(fd, value.as_ptr().cast(), value.len())' in SOURCE, "cgroup.procs write missing")
    require("populated" in SOURCE and 'Some("0")' in SOURCE, "cleanup must require empty scope")
    require("fs::remove_dir(&self.path)" in SOURCE, "scope cleanup missing")
    require("fs::create_dir(&path)" in SOURCE, "scope creation must not reuse existing path")
    require("pub fn kill_all" in SOURCE and '"cgroup.kill"' in SOURCE, "kernel descendant kill interface missing")
    require("impl Drop for PreparedCgroup" in SOURCE, "abandoned empty scopes must be cleaned up")
    print("PASS: ALPHA delegated cgroup v2 static contract (18 assertions)")


if __name__ == "__main__":
    main()
