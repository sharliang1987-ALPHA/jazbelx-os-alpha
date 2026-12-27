# ALPHA Project Manager 0.1.0

First native ALPHA domain component. This Rust library implements project metadata operations over an injected repository abstraction and includes a trusted Runtime adapter for ALPHA Native Storage.

## Implemented

- Create, read, list, update, state transition and delete.
- Bounded project count, name and description lengths.
- Stable ID-ordered listing.
- Optimistic revision checks for update, state transition and deletion.
- Repository trait separates domain behavior from storage technology.
- In-memory BTreeMap repository for isolated domain tests.
- Journal-backed repository using ALPHA Native Storage, with atomic project record + next-ID updates.
- Persistent ID allocation is recovered during ProjectManager initialization.
- Three adapter/schema tests are defined in src/storage.rs; nine domain tests remain in src/lib.rs. Five static Python checks are defined in ci/test-alpha-project-manager-storage-static.py.

## Explicit limitations

- MemoryProjectRepository remains volatile; persistence requires explicitly constructing JournalProjectRepository in trusted Runtime code.
- The journal backend is single-process/single-writer and still lacks compaction, snapshot pruning, authenticated integrity and cross-process locking.
- No SQLite, network, process, service, component ABI entry points or dynamic loading are implemented.
- No concurrent/shared repository implementation is included.
- No component ABI entry points or dynamic loading are implemented.
- No build, test, registration, installation or activation has been performed.

## Next integration boundary

The JournalProjectRepository implements ProjectRepository through the trusted ALPHA Native Storage backend. The Runtime supplies and protects the storage root; the domain component does not choose arbitrary host paths or open files. Project Manager schema v1 is validated and recorded through ALPHA MigrationEngine on repository open. Future schema changes must add reviewed forward migrations. A verified cross-process concurrency model remains future work. The adapter tests are authored but have not been compiled or executed.
