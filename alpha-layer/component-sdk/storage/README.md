# ALPHA Native Storage Contract 0.1.0

This crate introduces the first native storage contract for ALPHA Runtime.
It is dependency-free and contains no filesystem driver, database engine,
network access, process execution, or automatic permission grant.

## Contract

- Namespaced key/value records with bounded identifiers and values.
- Snapshot-generation reads and prefix scans.
- Read-your-own-writes transaction staging.
- Atomic batch commit guarded by an expected namespace generation.
- Optimistic concurrency conflict reporting.
- Dropping an uncommitted transaction discards its staged mutations.
- Commit receipts are checked for generation and mutation-count consistency.

## Runtime backend obligations

A trusted Runtime adapter must implement `StorageBackend`. Its implementation
must enforce the caller's granted namespace on every operation, provide
consistent reads at the requested snapshot generation, compare-and-commit
atomically, and return success only after durable persistence. It must recover
and validate its journal before reporting readiness.

The contract itself does not implement filesystem access. The trusted Runtime journal adapter provides append-only durable commits, replay, and MVCC snapshots. Encryption-at-rest, authenticated integrity, quotas across processes, cross-process locking, compaction, and hardened no-follow path traversal remain unimplemented. The in-memory backend in unit tests is only a contract test double.

## Project Manager integration

The Project Manager uses the dedicated namespace:
`org.jazbelx.project-manager`.
Its repository adapter runs schema v1 validation on open and persists its
record schema and ID allocator. CRUD record updates and ID allocation share
one transaction. Native components must reach storage through ALPHA's ABI
request channel, not by opening files.

## Build

```sh
cargo test --locked --offline --manifest-path alpha-layer/component-sdk/storage/Cargo.toml
```

Compilation and execution have not been performed as part of repository authoring.

## Journal backend (trusted Runtime only)

The crate now exports `JournalStorageBackend`. It uses an append-only,
length-prefixed journal with per-frame CRC-32, one complete frame per namespace
commit, durable `sync_all` before success, and in-memory MVCC snapshots rebuilt
during replay. A clearly incomplete final frame is truncated during recovery;
bad magic, invalid records, or a checksum mismatch fail closed.

The backend uses an exclusive `.alpha-storage.lock` created with
`create_new`. A lock left by a crash is intentionally not deleted
automatically: an operator must establish that no Runtime owns it before
removing it. This is a single-writer, single-process implementation; it does
not yet provide cross-process advisory locking, compaction, snapshot pruning,
encryption, authenticated integrity, or a hardened openat/no-follow path walk.
The Runtime must own and protect the storage root. CRC-32 detects accidental
corruption and is not a security boundary.

The journal backend has source-level tests for frame replay and CRC. They have
not been compiled or executed in this authoring session.

## Schema migration engine

The crate exports MigrationEngine, SchemaMigration, and MigrationContext.
Each migration moves one namespace from an exact source version to a higher
version. Its data mutations and reserved schema-version marker are committed
in the same storage transaction. A sequence is therefore resumable: after an
interruption, the next run starts from the last committed version. Downgrades,
duplicate source versions, missing steps, non-monotonic steps, and malformed
version markers fail closed.

Migration implementations are trusted code. They must be deterministic,
bounded by storage transaction limits, and must not perform external side
effects. The engine does not automatically invent or transform application
schemas; each component supplies and reviews its own migration steps.
Six Rust migration tests are defined but have not been compiled or executed.

## Component-scoped storage capabilities

The crate exports `StorageGrantRegistry`, `StorageGrant`, and
`AuthorizedStorageBackend` for trusted Runtime adapters. A grant binds one
authenticated component ID to one exact namespace and independent read,
scan, put, and delete permissions. There are no wildcard namespaces or
implicit prefix grants. Unknown components, namespace mismatches, undeclared
operations, duplicate grants, and revoked grants fail closed.

The Runtime must derive the component ID from its verified execution identity;
it must never trust an ID supplied by a component request. The component
receives only the scoped backend view, never the registry, journal root, or
underlying backend. Schema migrations remain a trusted Runtime operation and
are not included in the component grant surface.

Revocation prevents issuance of new scoped views. A view already issued is
a snapshot of the grant and is not asynchronously revoked; Runtime lifecycle
management must stop or drain that component before treating revocation as
complete. The registry is currently in-memory and is not yet wired to the
host ABI or component activation lifecycle. Seven Rust capability tests are
defined but have not been compiled or executed.
