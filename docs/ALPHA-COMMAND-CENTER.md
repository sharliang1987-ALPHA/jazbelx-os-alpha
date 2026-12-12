# ALPHA OS — Command Center

Status: architecture contract / implementation in progress  
Target: ALPHA OS desktop first; shared contract for future handheld and tablet presentations.

## Product intent

ALPHA OS is operated from a Command Center, not from a conventional desktop with a detached chatbot. The Command Center is the user's operational cockpit for observing the device, understanding background activity, issuing governed commands, and receiving spoken reports from Alpha Agent.

The same data and control contracts must serve desktop, tablet, and handheld layouts. Only presentation changes with viewport and input capabilities; authorization and command semantics remain identical.

## Main dashboard

The home surface is composed from live, timestamped subsystem reports:

1. **System health** — CPU/load, memory and swap, storage capacity, thermal sensors, battery/power, uptime, network link state.
2. **Background activity** — process/service inventory, active user jobs, scheduled jobs, resource-intensive tasks, and task state transitions.
3. **Alpha Agent** — agent availability, current task, delegated agents, queued work, blocked work, approvals waiting, and last completed actions.
4. **Security and permissions** — current session identity, permission grants, denied actions, pending approvals, and security-relevant events.
5. **Cloud continuity** — cloud connectivity, queued remote jobs, device online/offline state, last synchronization, and jobs waiting for this device.
6. **Event timeline** — append-only, timestamped records with source, severity, correlation ID, status, and a human-readable explanation.
7. **Command console** — text input, push-to-talk, transcript, execution plan, approval prompt, and result report.

Every metric must display its source, last observation time, and availability. Unknown or stale data must be labeled unknown/stale, never silently shown as healthy. The dashboard must distinguish observed facts, estimates, recommendations, and completed actions.

## Voice interaction

Voice is a first-class input/output path, not a cosmetic feature.

- Wake phrase is optional and disabled until explicitly configured; push-to-talk is the safe initial interaction.
- Speech-to-text produces a visible transcript before a consequential action is accepted.
- Text-to-speech reads concise status summaries, warnings, approval requests, and task completion reports.
- User can interrupt speech, repeat, slow down, mute, or switch to text.
- Reports have short and detailed modes. Detailed reports identify what was observed, what changed, what failed, and what needs attention.
- Microphone use is indicated visibly. Audio is processed locally where supported; any remote processing requires explicit configuration and disclosure.
- No always-on recording or audio upload by default.
- Voice recognition confidence below the configured threshold asks the user to repeat or confirm the transcript.

## Command lifecycle

All commands pass through the same pipeline, whether entered by voice, text, remote control, or an agent:

1. Capture request and origin.
2. Normalize intent and preserve the original transcript/text.
3. Resolve target, scope, and required capability.
4. Build a human-readable execution plan.
5. Classify impact and reversibility.
6. Check identity, current permission, device state, and policy.
7. Execute only if authorized; otherwise request explicit approval or reject.
8. Record start, result, exit status, and affected resources.
9. Report the result in the UI and, when enabled, by voice.

### Command classes

- **Read-only:** status, inspect, explain, report, list. May run under a read-only capability.
- **Reversible user action:** open an application, pause/resume a user task, change a user preference. Requires a scoped capability and records the action.
- **Privileged or system-changing:** install/remove software, change system services, drivers, firewall, accounts, security settings, or system configuration. Requires explicit, current, action-specific approval and elevated authorization.
- **Destructive or irreversible:** partition, format, delete user data, overwrite boot media, wipe, or irreversible migration. Always requires a separate confirmation that names the exact target and consequences; voice confirmation alone is insufficient.

A general statement such as “Alpha obey all my orders” does not grant permanent root access or bypass these checks. Approval is bound to one action, target, scope, and time window. No privilege escalation, policy bypass, or destructive action may be delegated silently to another agent.

## Observability and event model

Every subsystem publishes structured events to a local event bus. A record should include:

- schema version and event ID
- UTC timestamp and monotonic sequence
- source subsystem and device ID
- severity and event type
- correlation/job ID where applicable
- observed state and previous state when known
- evidence/source and freshness
- user-facing summary
- sensitivity classification
- action/approval reference, if applicable

The event journal is append-only from the application perspective. Retention and export are configurable. Secrets, credentials, raw microphone audio, and sensitive document contents are excluded from routine event records.

The dashboard aggregates events; it does not infer success from a request being accepted. A task is complete only when its executor reports a verified result.

## Alpha Agent responsibilities

Alpha Agent is the orchestration and reasoning layer. It may delegate bounded tasks to specialized agents, but it must:
- identify the agent and capability used;
- track each delegated task and its result;
- retain a correlation ID across the task chain;
- enforce the same policy at every delegation boundary;
- surface partial failure and uncertainty;
- never fabricate a report when a subsystem is disconnected.

## Offline and cloud continuity

Local monitoring, local commands, and the event journal must continue without cloud connectivity. Cloud services may queue remote-compatible work while the desktop is offline. Device-bound work remains queued until the device reconnects. On reconnection, the device revalidates identity, permissions, job state, and approval freshness. Privileged or destructive work is never auto-executed merely because the device came online.

## Adaptive presentation

The existing shared adaptive experience contract controls presentation only:
- handheld: focused status, push-to-talk, bottom navigation, one primary task;
- tablet: navigation rail and two-pane operational overview when space permits;
- desktop: persistent navigation, multi-panel dashboard, event timeline, command console.

The same authorization and audit behavior applies in every layout.

## Implementation sequence

1. Read-only local telemetry and event normalization.
2. Command Center dashboard using the existing adaptive shell contracts.
3. Event journal, freshness indicators, and task lifecycle.
4. Text command pipeline and policy/approval UI.
5. Speech output for status and result reports.
6. Push-to-talk and speech-to-text with visible transcript.
7. Agent delegation and cloud continuity integration.
8. Permissioned reversible actions, then narrowly scoped privileged operations after security review.

## Current implementation boundary

The repository contains a read-only resource observer, adaptive layout contracts, and these Command Center components:

- `alpha-command-policy.py` classifies a structured request and returns a decision; it does not execute it, grant permissions, or call a shell.
- `alpha-event-journal.py` validates and appends bounded operational metadata to a local JSONL journal, and reads a bounded recent-event window. It rejects sensitive fields, uses restrictive file permissions, and takes an advisory file lock while appending.
- `alpha-command-center-monitor.py` bridges resource observations to the local event journal; it does not change system state.
- `alpha-command-center.py` is a first GTK3 read-only dashboard for resource metrics and recent events. It starts and stops the monitor within the user session.
- `alpha-process-inventory.py` reads a bounded set of `/proc` entries and reports PID, process name, state, and resident memory. It deliberately does not read command lines, environment variables, file descriptors, or process memory.
- `alpha-service-inventory.py` detects whether systemd is actually running before making a bounded, timeout-limited, read-only `systemctl list-units` query. It reports unavailable/error distinctly and never starts, stops, restarts, enables, or disables services.\n- `alpha-job-registry.py` is a local append-only JSONL ledger for background-job lifecycle metadata. It tracks job/correlation IDs, agent, local/cloud scope, status, progress, approval reference, and timestamps. It is a registry only: it does not schedule, launch, resume, or execute jobs. It rejects invalid/terminal transitions, backward progress, unsafe labels, symlinks, oversized ledgers, and overly broad permissions. A sidecar lock serializes read/validate/append transitions across concurrent writers.\n- `alpha-task-orchestrator.py` validates a fixed task-type allowlist, creates a routing plan, and registers a queued job. It distinguishes local observation, cloud coordination, privileged changes, and destructive changes. It explicitly reports `execution_allowed=false`; the agent identifiers are routing labels, not evidence that those agents or workers are implemented or connected. It never invokes a shell or starts a process.\n- `ci/test_alpha_task_orchestrator.py` covers routing, local/cloud scope, approval flags, correlation IDs, unknown task rejection, and the no-execution boundary.\n- `ci/test_alpha_job_registry.py` covers lifecycle transitions, progress validation, approval references, sensitive-label rejection, unknown IDs, and file permissions.
- The desktop entry `alpha-control-center.desktop` launches the GTK3 dashboard.

The dashboard now includes a background-jobs panel that displays recorded job states and progress from the local ledger. An empty ledger is labeled “Sin tareas registradas”; it does not imply that no unregistered background activity exists. The registry is not a job executor. The dashboard now distinguishes monitor-process liveness from observation freshness and labels stale data. Missing RAM metrics are shown as unavailable rather than as zero. Process inventory is limited to 2,000 PID entries per refresh and displays the eight largest resident-memory users. The service panel reports up to 12 service rows when systemd is available; otherwise it displays an explicit unavailable/error reason.

Dedicated tests exist for the policy planner, event journal, monitor bridge, and process inventory, but they have not yet been executed in this environment. The dashboard has not been built into an ISO or physically validated. Process and service inventory are implemented in source, but have not yet been validated on the target ISO. The local background-job ledger and task-intake/routing planner are implemented. The planner can register work against a fixed allowlist, but no scheduler, executor, connected specialist agents, cloud queue, or actual agent delegation is connected yet. Job tracking beyond registered metadata, natural-language command parsing/execution, speech recognition, and speech synthesis remain incomplete. The current work is a functioning implementation slice in source, not a certified or finished Command Center. No GitHub Actions workflow is required or authorized for this work.
