# User namespace probe — implementation contract

**Status: specification only. No active probe code is enabled.**

## Purpose

Prove that the current unprivileged ALPHA OS service identity can create a user namespace and establish valid UID/GID mappings. A sysctl value is only a hint and never a successful probe result.

## Isolation boundary

The probe must:

1. Refuse execution when effective UID is 0.
2. Create exactly one disposable child process.
3. In that child only, invoke `unshare(CLONE_NEWUSER)`.
4. Synchronize with the parent over an anonymous pipe; use a monotonic deadline.
5. Parent writes only to `/proc/<child-pid>/setgroups`, `uid_map` and `gid_map` for that exact child.
6. Map exactly the caller's real UID/GID to namespace ID 0, with a single ID range of length 1. Never accept caller-supplied ranges.
7. Child verifies `/proc/self/uid_map`, `gid_map`, `/proc/self/setgroups` and namespace identity, then exits.
8. Parent waits for the exact child, enforces timeout, and reports exit status. No detached descendants are allowed.
9. Every error path closes pipe descriptors, reaps the child and reports a stable reason code.

The probe must never write global sysctls, change host ownership, create cgroups, mount filesystems, execute a shell, or run a workload.

## Required failure handling

- `EPERM` / `EACCES`: report blocked by kernel policy, seccomp, LSM or host configuration; do not guess which without evidence.
- `EINVAL`: report unsupported or invalid namespace operation; preserve errno.
- Mapping rejection: report mapping failure and never continue.
- Timeout: kill and reap the exact child; report timed out.
- Any inability to verify maps: report error and block runtime.

## API contract

The future Rust API is `probe_user_namespace() -> ProbeResult`. The result contains only:
- `state`: available, unavailable, error, timed_out;
- `reason_code`: stable machine-readable code;
- `evidence`: bounded, non-sensitive diagnostic;
- `uid_map_verified` and `gid_map_verified`: booleans.

The probe must not return `available` unless both maps are read back and exactly match the expected single-range mapping.

## Acceptance tests

- Successful mapping under an explicitly configured disposable Linux test environment.
- User namespaces disabled.
- User namespace syscall denied by policy.
- `setgroups` unavailable or mapping denied.
- UID map write rejected.
- GID map write rejected.
- Parent timeout while child is waiting.
- Child exits before synchronization.
- Parent receives malformed/short pipe message.
- Child is always reaped; no process remains after every test.
- Run as root is rejected before fork.

Unit tests for parsing and state mapping do not prove kernel behavior. This probe cannot authorize BUILD ENGINE or ALPHA AGENT by itself; later gates for cgroups, mount isolation, seccomp and lifecycle remain mandatory.
