# ALPHA Persistent Worker V1 — Implementation Notes

**Status:** Feature branch implementation; not yet runtime-certified.  
**Related contract:** `alpha-agent-lab/docs/contracts/ALPHA-RUNTIME-SUPERVISOR-CONTRACT-V1.md`  
**Scope:** Opt-in persistent polling over the existing SQLite TaskQueue.

## What this change adds

- `alpha.worker.SandboxWorker.run_once(lease_seconds=...)` renews the claimed task lease on a daemon heartbeat thread while the fixed task handler is executing.
- A failed renewal is treated as loss of ownership. The worker withholds `complete()` and does not attempt to fail a task it may no longer own.
- Completion still performs the queue's own lease/worker ownership check, covering expiry between the last heartbeat and commit.
- `alpha.supervisor.WorkerSupervisor` serially polls one worker, waits between idle polls, applies bounded backoff after retryable/pending or lease-lost outcomes, and stops when its caller sets a stop event.
- `alpha.runtime.run_forever()` is an explicit opt-in entry point. The CLI keeps one-shot behavior by default; persistent mode requires `--persistent`.
- One-shot and persistent invocations take the same advisory `flock` lock adjacent to the task database. The lock file is retained; operators must not delete it while a worker may be running.
- Worker construction rejects root execution before the supervisor can report readiness.
- SIGTERM and SIGINT set the stop event. The supervisor stops claiming new work after the current synchronous task returns.

## Run locally for development

From the installed agent package environment, with a valid unprivileged Linux account and Bubblewrap available:

```bash
python -m alpha.runtime --worker-id alpha-worker-01
python -m alpha.runtime --worker-id alpha-worker-01 --persistent --poll-interval 2 --lease-seconds 60
```

The first command remains one-shot. The second polls until SIGTERM or SIGINT. The service must not be started from FastAPI lifespan or a request handler.

The queue database parent directory must be writable by the dedicated service account. The task database, approval database, workspace and lock file must be private to that account. The worker must run unprivileged; Bubblewrap absence or failure must not be bypassed.

## Current safety limits

- The current registered worker operations are workspace reads/listing and text analysis. This implementation does not introduce workspace writes, deletes, arbitrary commands, package installation, repository commits, or self-updates.
- The current `SandboxRunner` is synchronous and has a bounded execution timeout. SIGTERM is observed between tasks; an active bounded task is allowed to return before the supervisor exits.
- Lease loss does not forcibly interrupt an already-running handler. This is acceptable only for the currently registered read-only operations. Any future side-effecting capability must add cooperative cancellation/process-group termination and reconciliation before registration.
- A heartbeat failure is conservative: it withholds completion even if the underlying error was transient.
- The advisory lock prevents two ALPHA worker invocations using the same task database path on the same host. It is not a distributed lock for network filesystems or multiple hosts.
- No systemd unit, service account, ISO overlay activation, API worker startup, production database, or production deployment is included.

## Tests added

Run on a clean Linux environment with the project's Python dependencies installed:

```bash
python ci/test-agent-persistent-worker.py
```

The tests cover:
- lease renewal during a handler that outlives the initial polling interval;
- completion withholding when renewal fails;
- supervisor shutdown through a stop event;
- rejection of invalid poll/lease settings;
- rejection of a second worker lock on the same database.

A test is accepted only after it is executed and its output is retained. Adding the test file does not mean the tests have passed.
