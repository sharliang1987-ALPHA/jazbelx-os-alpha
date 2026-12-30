# User namespace probe — implementation contract

**Status: partially implemented in Rust; the active capability probe is not a workload sandbox and does not authorize execution.** The implementation is in `alpha-layer/isolation-runtime/src/userns_probe.rs`, dispatched by `src/main.rs` through the fixed `probe-userns` CLI mode and a private child-mode argument.

## Implemented behavior

The current code:
- refuses to start when effective UID is 0;
- resolves and validates the current executable, then re-executes that helper as one private child;
- arms `PR_SET_PDEATHSIG(SIGKILL)` before child namespace/protocol work and checks the expected parent PID;
- creates only a user namespace in the child;
- writes `deny` to setgroups and exact one-ID UID/GID mappings for the invoking user's real IDs;
- reads back UID/GID maps, setgroups state, and distinct user namespace identity;
- uses bounded protocol frames, readiness polling, a monotonic startup deadline, and bounded child cleanup/reaping;
- reports stable probe states and distinguishes an unconfirmed child reap as supervisor failure.

The implementation is capability evidence only. It does not create cgroups, mount filesystems, install seccomp, supervise workload process trees, or authorize BUILD ENGINE / ALPHA AGENT execution.

## Remaining verification

Source presence is not proof of kernel behavior. The following still require execution evidence on a disposable real Linux environment:
- successful user namespace creation and exact mappings under the intended unprivileged ALPHA service identity;
- namespaces disabled or denied by kernel/LSM/seccomp policy;
- UID/GID mapping failures and setgroups restrictions;
- parent-death race and parent termination after arming;
- malformed/short child frames and startup timeout;
- bounded cleanup and child reaping on every failure path;
- behavior when the child cannot be reaped within the cleanup deadline.

Do not mark the probe operational until these tests have run and their kernel/environment details and results are recorded.

## Purpose

Prove that the current unprivileged ALPHA OS service identity can create a user namespace and establish valid UID/GID mappings. A sysctl value is only a hint and never a successful probe result.

## Process model

Use a controlled re-exec of the same installed runtime executable as one internal child mode, launched with Rust's `std::process::Command`. Do not call `fork()` and continue running Rust code in the post-fork child: the runtime may be multithreaded, and post-fork allocator/stdio locks can deadlock. The child mode must be a private, fixed argument path; never invoke a shell or accept a command from the caller.

The parent must resolve and validate the current executable, launch exactly one child, retain its PID, and own all pipe handles. Child stdout is a narrowly defined handshake channel; diagnostics go to stderr. The parent must use a monotonic deadline and bounded readiness polling (not an unbounded blocking line read). The child must not spawn descendants.

## Parent-death and child-lifecycle control

1. Before spawning, the parent captures its own PID and includes that exact numeric value only in the private child-mode invocation. This value is generated internally; it is not accepted from an external caller or configuration.
2. The child-mode entry point must do no filesystem, namespace or protocol work before arming Linux `prctl(PR_SET_PDEATHSIG, SIGKILL)`.
3. Immediately after arming the parent-death signal, the child reads `getppid()` and compares it with the internally supplied expected parent PID. If they differ, the parent exited before the signal was armed; the child exits without probing.
4. If the parent exits after the signal is armed, the kernel delivers SIGKILL to the child. The child must not fork, daemonize or create descendants, so this protection cannot be bypassed by a child-created process tree.
5. The parent retains ownership of the exact child handle. On timeout, malformed protocol, failed mapping, I/O error or any other failure, it closes protocol pipes, sends termination to that child if it is still running, and calls `wait()` to reap it.
6. A successful `kill()` request is not itself proof that the process has exited. The implementation must distinguish termination requested from child reaped. If the kernel does not allow the child to be reaped within the bounded cleanup policy (for example, while it is stuck in uninterruptible kernel sleep), return a supervisor-failure result and never report cleanup as successful. Do not claim that SIGKILL guarantees immediate termination.
7. No detached threads, process groups, helper daemons or background children are permitted in this probe. Process-group or cgroup-wide termination belongs to a later workload supervisor, not this single-child capability probe.

The expected-parent-PID check closes the race in which the parent exits immediately before the child arms `PR_SET_PDEATHSIG`. The signal is armed before `unshare` or any other meaningful child work.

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
10. Every error path closes pipe handles, terminates the exact child if still running, reaps it, and reports a stable reason code. A failed or unconfirmed reap is a supervisor failure, not a successful cleanup.

The probe must never write global sysctls, change host ownership, create cgroups, mount filesystems, execute a shell, or run a workload.

## Protocol and timeout

- Use fixed, versioned, bounded frames; reject unknown versions, malformed frames, extra data and premature EOF.
- Keep stdout exclusively for protocol. Send diagnostics to stderr and cap diagnostic length.
- Set one overall monotonic deadline covering child startup, namespace creation, parent mapping writes, child verification and exit.
- Readiness polling must be bounded by the remaining deadline. Do not rely on a blocking `read_line` to enforce timeout.
- On timeout or protocol failure, terminate the exact child, wait/reap it, close all pipes and verify it is no longer running.
- Do not use detached threads or background child processes.
- Cleanup has its own strict upper bound. If the child has not been reaped by that bound, return a distinct supervisor failure; never wait forever or falsely report that the child is gone.

## Required failure handling

- `EPERM` / `EACCES`: report blocked by kernel policy, seccomp, LSM or host configuration; do not guess which without evidence.
- `EINVAL`: report unsupported or invalid namespace operation; preserve errno.
- Mapping rejection: report mapping failure and never continue.
- Timeout: terminate and reap the exact child; report timed out only after successful reap. If reap cannot be confirmed, report supervisor failure.
- Parent-death race: child exits before probing when its observed parent PID differs from the expected parent PID.
- Parent death after arming: kernel parent-death signal terminates the child; the child performs no cleanup work after SIGKILL.
- Any inability to verify maps: report error and block runtime.

## API contract

The Rust API is `probe_user_namespace() -> ProbeResult`. The result contains:
- `state`: available, unavailable, error, timed_out, supervisor_failure;
- `reason_code`: stable machine-readable code;
- `evidence`: bounded, non-sensitive diagnostic;
- `uid_map_verified` and `gid_map_verified`: booleans;
- `child_reaped`: boolean, true only after `wait()` confirms child termination.

The probe must not return `available` unless both maps are read back and exactly match the expected single-range mapping, and the child has been reaped successfully.

## Acceptance tests

- Successful mapping under an explicitly configured disposable Linux test environment.
- User namespaces disabled.
- User namespace syscall denied by policy.
- `setgroups` unavailable or mapping denied.
- UID map write rejected.
- GID map write rejected.
- Parent timeout while child is waiting.
- Parent exits before child arms the parent-death signal; child detects PID mismatch and exits without probing.
- Parent exits after the signal is armed; child receives the parent-death signal.
- Child exits before synchronization.
- Parent receives malformed/short pipe message.
- Child is reaped after every parent-controlled failure path; no process remains after successful cleanup.
- Simulated or observed inability to reap is reported as supervisor failure, not success.
- Run as root is rejected before child creation.
- Child mode rejects malformed arguments and never enters a general command-execution path.

Unit tests for parsing and state mapping do not prove kernel behavior. This probe cannot authorize BUILD ENGINE or ALPHA AGENT by itself; later gates for cgroups, mount isolation, seccomp and lifecycle remain mandatory.
