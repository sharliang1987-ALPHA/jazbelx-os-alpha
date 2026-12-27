# ALPHA Native Storage Contract 0.1.0

This crate introduces the first native storage contract for ALPHA Runtime.
It has no external dependencies and uses only the local ALPHA component ABI
crate. It contains no filesystem driver, database engine,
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

The grant registry is shared across Runtime handles. Revocation therefore
blocks new HostApi requests immediately after the registry update; an operation
already in flight may finish with its already-issued scoped view, so Runtime
lifecycle management must drain active calls before treating revocation as
complete. The registry is currently in-memory and is not yet wired to the
host ABI or component activation lifecycle. Nine Rust capability tests are
defined but have not been compiled or executed.

## ABI HostApi storage bridge

The crate now depends only on the local `alpha-component-abi` crate and exports
`StorageHost`. The Runtime constructs one host object per authenticated
component instance, fixing its component ID before supplying the resulting
`HostApiV1`. A request may name a namespace, but it can reach only an exact
namespace grant registered for that authenticated component; it cannot
change identity or permissions. One component can therefore use multiple
separately granted namespaces.

The request callback supports four bounded opcodes:

| Opcode | Operation | Payload |
|---|---|---|
| `0x1001` | Read | Raw key bytes |
| `0x1002` | Prefix scan | Raw prefix bytes; result capped by storage limits |
| `0x1003` | Put | 2-byte big-endian key length, 4-byte big-endian value length, key, value |
| `0x1004` | Delete | Raw key bytes |

Every opcode payload begins with a 2-byte big-endian namespace length and
that many UTF-8 namespace bytes. The operation-specific payload follows.
Read responses are one byte `0` for absent, or `1` followed by a 4-byte
big-endian value length and value. Scan responses start with a 4-byte row
count, followed by repeated 2-byte key length, 4-byte value length, key and
value. Mutations return an empty response on success. Unsupported opcodes,
malformed payloads, permission failures and storage failures return explicit
ABI status codes. Request and response sizes are bounded.

Host-owned output allocations are tracked by pointer and exact capacity.
The release callback invalidates a buffer but retains its allocation until
component teardown, preventing stale/double-release address reuse. Cumulative
host output allocations are capped at 64 MiB per component instance; forged,
double, or mismatched release requests are ignored. `StorageHost::shutdown()` now revokes every grant for the authenticated component,
closes the callback admission gate, and waits on a condition variable until all
callbacks admitted before closure have returned. New request and buffer-release
callbacks fail closed once shutdown begins. `HostLifecycleError` reports a
poisoned lifecycle gate or a closed session. `Drop` performs best-effort shutdown.

This gate does not itself stop component code. The Runtime must first stop/destroy
the component and establish that no future callback can begin, then call
`shutdown()`, and only then drop the host context. The host must remain alive
through this sequence. Foreign pointers still require a fault-contained ABI
boundary: Rust cannot validate arbitrary foreign memory by inspecting a raw pointer.

## Transport-neutral Storage IPC broker

The crate now exports `StorageIpcBroker` and a bounded binary frame codec.
The protocol uses a fixed 28-byte big-endian header:

| Offset | Size | Field |
|---|---:|---|
| 0 | 4 | Magic: ASCII `ALPH` |
| 4 | 2 | Protocol version (currently 1) |
| 6 | 2 | Message kind: 1 request, 2 response |
| 8 | 4 | Storage opcode |
| 12 | 8 | Request correlation ID |
| 20 | 4 | ABI status (requests must send zero) |
| 24 | 4 | Payload length |
| 28 | variable | Existing storage opcode payload |

The decoder rejects truncated headers, bad magic, unsupported versions or
message kinds, oversized payloads, and any length mismatch (including trailing
bytes). The broker accepts request frames only and returns response frames
with the same opcode and correlation ID. Permission and storage failures are
returned as ABI status codes, not as transport-level parser failures.

Peer authentication is intentionally outside this codec. A trusted transport
adapter must authenticate a local process/session and pass its verified
component ID as the separate `authenticated_component_id` argument. The
identity is never accepted from frame bytes. The broker serializes access to
its backend and applies the same exact namespace grants and operation checks
as the native HostApi adapter. `open_authenticated_session()` pins the
verified identity to one connection-scoped session; subsequent frames cannot
switch identity, and a closed logical session rejects further requests.

## Linux Unix-domain socket transport

The Linux-only `unix` module adds `UnixStorageIpcServer`. It binds a local
Unix-domain socket, restricts the socket node to mode `0600`, obtains peer
PID/UID/GID through Linux `SO_PEERCRED`, and delegates the verified credentials
to a Runtime-owned resolver. Only the resolver may map an OS identity to an
ALPHA component ID. The resulting ID is pinned to a connection-scoped
`StorageIpcSession`; request frames cannot override it.

The server reads a fixed header before allocating the bounded payload, applies
read/write timeouts, rejects malformed frames, and serves one client per
`serve_one()` call. The Runtime can call it repeatedly from its event loop.
The socket's parent directory must already exist and be controlled by the
Runtime; this implementation does not create directories or remove stale
socket paths automatically. The resolver must enforce the deployment's
UID/GID/PID policy; mapping every local user to a privileged component would
defeat peer authentication.

The transport is Linux-specific and uses the kernel `SO_PEERCRED` interface.
It is local IPC, not an Internet listener. No multi-client worker pool,
process supervisor, seccomp policy, namespace isolation, or end-to-end Runtime
lifecycle integration is implemented yet. Three Linux transport tests are
defined but have not been compiled or executed.

This is a transport-neutral broker core, not a socket server, process launcher,
or sandbox. The Unix-domain socket and peer-credential transport exists, but process
supervision, seccomp policy, namespace isolation, OS-level fault containment,
and end-to-end Runtime lifecycle integration remain outstanding. Do not expose
this broker over an unauthenticated network transport. Nine Rust protocol, session, and broker tests
are defined but have not been compiled or executed.

This is the ABI adapter implementation, not yet a complete component loader
or process supervisor. No existing loader currently constructs `StorageHost`
or passes it to a running component. Runtime lifecycle wiring, authenticated
instance creation, OS-level fault containment, Unix-domain socket transport,
peer-credential verification, and end-to-end integration tests remain outstanding. Five Rust host-dispatch tests cover granted namespaces, denial of ungranted namespaces, live grant revocation, malformed requests and unsupported opcodes; three additional lifecycle tests cover callback draining, rejection after closure, and host shutdown revocation/idempotence. The bridge source and tests have not been compiled or executed.
