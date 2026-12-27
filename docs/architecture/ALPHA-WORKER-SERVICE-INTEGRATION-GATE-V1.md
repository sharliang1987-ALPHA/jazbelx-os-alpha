# ALPHA AGENT — persistent worker service integration gate V1

**Status:** service unit added for manual validation only; not enabled by default.
**Scope:** the persistent worker introduced in PR #4. This is not a production-readiness claim.

## Verified packaging facts

- The current OS overlay installs the Agent Python package at `/usr/lib/alpha/agent/alpha`.
- The current desktop runtime stores its task database, approval database, and workspace under `~/.local/share/alpha/agent/`.
- The desktop runtime starts the API as the logged-in desktop user. The worker must use that same user and those same three paths so it sees the same approved queue, permission records, and workspace.
- The current OS main branch does not contain a system service for the Agent worker.
- The older `alpha-os-lab` unit points to `/opt/alpha-agent` and is not compatible with the current OS overlay.
- The existing weekly memory compactor is already packaged as a systemd user service/timer under `/usr/lib/systemd/user`.

## Unit added

`alpha-agent-worker.service` is installed under `/usr/lib/systemd/user/`. It:

- Runs as the logged-in desktop user; it does not create a privileged system account.
- Uses the current package path and the same per-user task/approval/workspace locations as the desktop runtime.
- Starts only the explicit persistent worker CLI.
- Requires Bubblewrap through the existing fail-closed worker startup checks.
- Uses a user service sandbox, restrictive umask, journald output, SIGTERM shutdown, and restart-on-failure.
- Does not need the Agent API bearer token or model-provider credentials; the worker only processes already-approved tasks.
- Is deliberately **not enabled** by a preset or a `default.target.wants` symlink. It cannot start automatically in the ISO as currently packaged.

## Manual validation command (after a clean Linux install)

Inspect the unit first:

```sh
systemd-analyze --user verify /usr/lib/systemd/user/alpha-agent-worker.service
```

Before starting the unit, create the per-user data directory so systemd can apply its `ReadWritePaths` exception while `ProtectHome=read-only` is active:

```sh
install -d -m 0700 "$HOME/.local/share/alpha/agent/workspace"
```

Then, only in a disposable test account with the Agent dependencies and Bubblewrap installed:

```sh
systemctl --user daemon-reload
systemctl --user start alpha-agent-worker.service
systemctl --user status alpha-agent-worker.service
journalctl --user -u alpha-agent-worker.service -n 100 --no-pager
systemctl --user stop alpha-agent-worker.service
```

Do not enable the service on a daily-use system or production ISO until the gates below pass.

## Required acceptance gates

1. Verify the actual installed package path and Python dependencies in a clean Debian 13 user session.
2. Verify the service runs unprivileged and fails closed when Bubblewrap is missing or unusable.
3. Verify the unit can write only under the user's ALPHA agent data directory while reading the installed package.
4. Verify it shares the exact task DB, approval DB, and workspace with the desktop API runtime.
5. Verify an unapproved task is never claimed; an approved read-only task is claimed, heartbeat-renewed, and completed.
6. Verify SIGTERM produces a graceful STOPPED state and systemd does not leave a duplicate worker.
7. Verify API shutdown/restart does not corrupt or reset queue state.
8. Run the existing Agent/sandbox regression suite and the persistent-worker test file on clean Linux.
9. Only after explicit review, decide whether to add an opt-in user preset or enablement flow. Do not auto-enable by default.

## Validation status

No Linux service verification, Bubblewrap namespace test, worker execution, API integration test, GitHub Actions run, ISO build, or hardware test has been performed for this unit. The service is a packaging candidate, not a verified running service.
