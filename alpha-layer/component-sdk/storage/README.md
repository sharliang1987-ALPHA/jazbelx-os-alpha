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

The contract intentionally does not claim crash recovery, fsync durability,
encryption-at-rest, quotas across processes, or filesystem safety: those are
backend responsibilities and remain unimplemented until the Runtime adapter
exists. The in-memory backend in unit tests is only a contract test double.

## Project Manager integration

The Project Manager will use a dedicated namespace:
`org.jazbelx.project-manager`.
Its record schema and ID allocator must be persisted in the same transaction
as CRUD mutations. This crate is the host-side contract; native components
must reach it through ALPHA's ABI request channel, not by opening files.

## Build

```sh
cargo test --locked --offline --manifest-path alpha-layer/component-sdk/storage/Cargo.toml
```

Compilation and execution have not been performed as part of repository authoring.
