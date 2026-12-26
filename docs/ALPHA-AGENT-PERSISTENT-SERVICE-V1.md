# ALPHA AGENT persistent session service — integration v1

## Implemented in this branch
- Per-user systemd unit: `usr/lib/systemd/user/alpha-agent.service`.
- Service bootstrap: `usr/lib/alpha/agent_service.py`; API bound to loopback port 8765.
- Desktop session autostart entry requests the user service at login.
- Desktop client migrated from owning a child Uvicorn process to an authenticated persistent-service client.
- Closing ALPHA ASSISTANT no longer terminates ALPHA AGENT.
- Jan-specific client behavior and UI strings replaced by generic local model-engine wording.
- Default model endpoint is configurable at `/etc/alpha/assistant.conf`, currently loopback `127.0.0.1:8766/v1`.
- Chat requests now carry the selected model ID to the Agent API and the local provider.
- Readiness now requires the persistent memory journal as well as the memory store and task queue.

## Runtime behavior
The desktop autostart entry starts the service at session login. The UI also requests
`systemctl --user start alpha-agent.service` before checking readiness, making
startup idempotent. The service runs as the logged-in user and remains running
when the assistant window closes; the user service manager stops it at session
shutdown.

## Important distinction
The model endpoint is a generic OpenAI-compatible local endpoint. This change
does not install an inference engine or model. ALPHA AGENT can remain available
while inference is unavailable, and reports model absence rather than silently
switching to a cloud provider.

## Validation status
- Repository changes are stored on the isolated implementation branch.
- Offline tests were added for endpoint validation, fixed systemd invocation,
  and non-termination on UI close.
- Tests have not yet been run in the user's Debian/antiX environment.
- No ISO rebuild, deployment, merge, or modification to main was performed.

## Remaining gates
1. Run the focused offline tests in a compatible test environment.
2. Verify user systemd manager availability in the target live session.
3. Verify authenticated API readiness, selected-model inference, and close-window persistence.
4. Verify the model-engine endpoint is implemented and listening; port 8766 is reserved only.
5. Only then mark the integration operational.
