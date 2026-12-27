# ALPHA MEMORY — canonical source and integration gate (V1)

**Status:** source reconciliation staged; runtime integration is not yet certified.  
**Canonical Rust source candidate:** `alpha-layer/alpha-memory/` in this repository, synchronized from `sharliang1987-ALPHA/alpha-os-lab` at the audited `main` snapshot.

## Decision

The six-migration Rust implementation is the canonical candidate for ALPHA MEMORY V1. The OS repository must not retain a second, reduced schema as an independently evolving implementation.

This branch synchronizes the following files from the lab snapshot:

- `src/store.rs`
- `src/bin/alpha-memory.rs`
- `migrations/0002_alpha_memory_identity.sql`
- `migrations/0003_alpha_memory_project_events.sql`
- `migrations/0004_alpha_memory_ownership_transfers.sql`
- `migrations/0005_alpha_memory_local_only_legacy_claims.sql`
- `migrations/0006_alpha_memory_membership_grants.sql`

The existing migration `0001_alpha_memory.sql`, crate manifest, library modules, and existing tests were already byte-identical between the audited OS and lab snapshots.

## Compatibility boundaries

The Rust store, Python gateway ACL registry, desktop conversation history, and agent task database remain distinct data domains. Do not merge their SQLite files or infer that Rust project membership automatically authorizes a Python gateway request.

The current Python gateway uses `AuthorizationRegistry` and a separate authorization database. The Rust store has its own principals and project-membership tables. A future adapter must define one authoritative identity mapping and enforce authorization at the gateway and engine boundary. Until then, the two authorization systems must be treated as separate and cross-layer access must fail closed.

The Rust stdio protocol currently exposes only `init_project`, `save`, `search`, and `delete`. Do not claim that the new membership APIs are exposed through that protocol.

## Required validation before integration

1. Generate and review a genuine crate-level `Cargo.lock` using the approved Rust toolchain. Do not fabricate or hand-edit the lockfile.
2. Run `cargo fmt --check`, `cargo test --locked --offline`, and `cargo build --locked --offline --release` on Linux x86_64; retain logs and toolchain versions.
3. Run the SQLite migration/schema tests against a fresh database and an existing V1 database backup. Verify upgrade, rollback-on-failure, foreign keys, audit immutability, and preservation of existing records.
4. Add migration-specific regression tests for versions 2–6 and membership/ownership invariants.
5. Verify CLI protocol compatibility with the Python adapter, including malformed frames, oversized frames, timeouts, and non-zero exits.
6. Resolve the documented SQLite secure-open race before promoting the engine.
7. Wire the validated binary into the ISO overlay only after the lockfile and tests pass. Then verify the installed binary and systemd/desktop service paths in a clean ISO build and boot.

## Deployment policy

This source synchronization does not activate new services, change production data, run CI, build an ISO, or enable automatic updates. The branch must be reviewed and validated before merging. Existing databases must be backed up and migrated in a controlled, tested upgrade; never replace a live database with a fresh file.

## Repository ownership

- `jazbelx-os-alpha`: canonical distribution tree and release integration.
- `alpha-os-lab`: experimental source and validation environment; changes promoted by reviewed synchronization.
- `alpha-agent-lab`: agent/memory gateway contracts and supporting Python modules; not a second Rust memory implementation.
