# ALPHA AGENT persistent session service — implementation slice v1

## Scope
This branch introduces the per-user systemd service bootstrap for ALPHA AGENT.
The service is designed to outlive the desktop window while the user's systemd
session is active. It runs as the logged-in user, never as root, and binds the
API only to 127.0.0.1.

## Added artifacts
- `usr/lib/alpha/agent_service.py`: creates/validates the owner-only API token,
  constructs a minimal environment, fixes cloud inference off, and execs one
  Uvicorn worker on loopback port 8765.
- `usr/lib/systemd/user/alpha-agent.service`: restart policy, control-group
  shutdown, private temporary directory, restrictive filesystem/kernel
  settings, and narrowly scoped writable state.
- The unit is deliberately not enabled by a default.target.wants symlink in
  this slice. Enabling it before the desktop client is migrated would start a
  second API alongside the existing AgentRuntime child process.

## Integration gate before enabling
1. Migrate AgentRuntime from child-process ownership to authenticated client
   mode at 127.0.0.1:8765, retaining conversation ID and import operations.
2. Remove Jan-specific model discovery from the assistant UI and use the
   configured ALPHA model endpoint/provider adapter.
3. Add service health/status reporting that distinguishes API-ready from
   inference-ready.
4. Add offline tests for token ownership/mode, loopback-only endpoint parsing,
   environment allowlisting, service-client behavior, and close-window
   persistence.
5. Enable the user unit only after those tests and a local session test pass.

## Explicit limitations
- This is not a system-wide daemon before login. It is a persistent per-user
  service for the active desktop session.
- It does not include an inference engine or model. The configured loopback
  model endpoint must be supplied separately.
- Jan is not required by the service contract; the current assistant UI still
  contains Jan-specific discovery until the next integration slice.
- No cloud provider, privileged operation, workload execution, or Runtime
  bypass is enabled.
- The service has not been installed, started, compiled, or runtime-tested by
  this repository change.

## Security notes
The API token remains under the user's private state directory with mode 0600.
The service does not inherit arbitrary shell environment variables; only a
small locale and PATH allowlist is passed to Uvicorn. The model endpoint is
restricted to HTTP loopback. The API itself remains authenticated by the
existing Bearer-token middleware.
