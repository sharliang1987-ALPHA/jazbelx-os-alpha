# ALPHA MEMORY — integration status and delivery gate

Date: 2026-12-10
Branch: maintenance/alpha-stabilization
Status: security-oriented Rust library exists; OS integration is not complete.

## Verified repository state

The current source tree contains a Rust crate at `alpha-layer/alpha-memory` with:
- Consent policy and bounded file snapshots.
- Linux `openat2`-based file opening that fails closed when the required primitive is unavailable.
- Persistent SQLite consent/project storage and revocation handling.
- Bounded filesystem traversal and Rust symbol/import extraction.
- SQLite migration and unit/schema tests.

The current desktop assistant is a Python/Tk application. Its client communicates with Jan's OpenAI-compatible local API. The current assistant package does not call ALPHA MEMORY.

## Integration blockers

1. `alpha-layer/alpha-memory/Cargo.toml` defines a library crate; there is no service or executable target.
2. `alpha-layer/config/package-lists/alpha-core.list.chroot` does not install an ALPHA MEMORY binary, Rust runtime package, or service unit.
3. No ALPHA MEMORY systemd unit or installed service configuration is present in the current source tree.
4. No versioned local API server or MCP stdio adapter is implemented in the current source tree.
5. `assistant_app.py` and `assistant_client.py` contain no ALPHA MEMORY client or memory-search integration.
6. The architecture document describes these APIs as planned operations; they must not be represented as implemented.

## Delivery sequence

### M1 — Local service executable
- Add a dedicated Rust binary target without changing the existing policy library API.
- Use a restrictive service account and directories; never run as root.
- Listen only on loopback or use a Unix domain socket with restrictive filesystem permissions.
- Add health/version reporting and bounded request/response sizes.
- Do not expose arbitrary filesystem paths or shell execution.

### M2 — Authenticated, versioned local API
- Implement the minimum `alpha-memory.v1` operations: health, projects.list, memory.search, permissions.list, permissions.grant, permissions.revoke, and audit.events.
- Require a random local credential or Unix-socket peer authorization for every request.
- Validate request origin/host where HTTP is used; reject non-loopback binds and redirects.
- Keep writes explicit and auditable. No implicit folder grants.

### M3 — OS packaging and lifecycle
- Package the executable and service unit in the ISO.
- Create state directories with restrictive ownership/modes.
- Make the service optional and non-blocking for graphical login.
- Verify service restart, unavailable-service behavior, database migration, and clean shutdown.

### M4 — Assistant integration
- Add a separate ALPHA MEMORY client to the assistant.
- Show memory status and provenance.
- Never silently index a folder; present the exact root and require user approval.
- Keep Jan chat usable when ALPHA MEMORY is stopped or unavailable.

### M5 — Release gate
- Run offline unit, integration, permission, revocation, migration, and service lifecycle tests.
- Verify BIOS and UEFI boot, desktop login, assistant launch, and memory service health.
- Do not call ALPHA MEMORY integrated until M1–M4 pass on the built image.

## Resource policy

GitHub Actions is intentionally disabled for this repository while included compute and storage are exhausted. Do not trigger workflows, create test runs, or upload artifacts as part of this work. Static review and source changes may continue on the stabilization branch. The original ISO and `main` remain untouched.
