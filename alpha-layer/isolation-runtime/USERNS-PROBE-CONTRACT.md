# User namespace probe — implementation contract

**Status: specification only. No active probe code is enabled.**

## Purpose

Prove that the current unprivileged ALPHA OS service identity can create a user namespace and establish valid UID/GID mappings. A sysctl value is only a hint and never a successful probe result.

## Process model

Use a controlled re-exec of the same installed runtime executable as one internal child mode, launched with Rust's `std::process::Command`. Do not call `fork()` and continue running Rust code in the post-fork child: the runtime may be multithreaded, and post-fork allocator/stdio locks can deadlock. The child mode must be a private, fixed argument path; never invoke a shell or accept a command from the caller.

The parent must resolve and validate the current executable, launch exactly one child, retain its PID, and own all pipe handles. Child stdout is a narrowly defined handshake channel; diagnostics go to stderr. The parent must use a monotonic deadline and bounded readiness polling (not an unbounded blocking line read). The child must not spawn descendants.

## Isolation boundary

1. Refuse execution when effective UID is 0, before spawning.
2. Capture the caller's real UID and GID internally; never accept mapping IDs or ranges from user input.
3. Launch exactly one disposable child in the internal probe mode.
4. In that child only, invoke `unshare(CLONE_NEWUSER)`.
5. Child sends one fixed readiness frame only after successful namespace creation, then waits for the parent's mapping-complete frame.
6. Parent writes only to `/proc/<child-pid>/setgroups`, `uid_map` and `gid_map` for that exact child. Write `deny\\n` to `setgroups` before `gid_map`; then write the exact one-ID mappings to `uid_map` and `gid_map`.
7. Map exactly the caller's real UID/GID to namespace ID 0, with a single ID range of length 1. Never accept caller-supplied ranges.
8. Child verifies `/proc/self/uid_map`, `gid_map`, `/proc/self/setgroups` and user-namespace identity, then exits with a fixed status.
9. Parent waits for the exact child, enforces timeout, and reports exit status. No detached descendants are allowed.
10. Every error path closes pipe handles, terminates the exact child if still running, reaps it, and reports a stable reason code.

The probe must never write global sysctls, change host ownership, create cgroups, mount filesystems, execute a shell, or run a workload.

## Protocol and timeout

- Use fixed, versioned, bounded frames; reject unknown versions, malformed frames, extra data and premature EOF.
- Keep stdout exclusively for protocol. Send diagnostics to stderr and cap diagnostic length.
- Set one overall monotonic deadline covering child startup, namespace creation, parent mapping writes, child verification and exit.
- Readiness polling must be bounded by the remaining deadline. Do not rely on a blocking `read_line` to enforce timeout.
- On timeout or protocol failure, terminate the exact child, wait/reap it, close all pipes and verify it is no longer running.
- Do not use detached threads or background child processes.

## Required failure handling

- `EPERM` / `EACCES`: report blocked by kernel policy, seccomp, LSM or host configuration; do not guess which without evidence.
- `EINVAL`: report unsupported or invalid namespace operation; preserve errno.
- Mapping rejection: report mapping failure and never continue.
- Timeout: terminate and reap the exact child; report timed out.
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
- Run as root is rejected before child creation.
- Child mode rejects malformed arguments and never enters a general command-execution path.

Unit tests for parsing and state mapping do not prove kernel behavior. This probe cannot authorize BUILD ENGINE or ALPHA AGENT by itself; later gates for cgroups, mount isolation, seccomp and lifecycle remain mandatory.
