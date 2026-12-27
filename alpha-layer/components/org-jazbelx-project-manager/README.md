# ALPHA Project Manager 0.1.0

First native ALPHA domain component. This is a dependency-free Rust library implementing project metadata operations over an injected repository abstraction.

## Implemented

- Create, read, list, update, state transition and delete.
- Bounded project count, name and description lengths.
- Stable ID-ordered listing.
- Optimistic revision checks for update, state transition and deletion.
- Repository trait separates domain behavior from storage technology.
- In-memory BTreeMap repository for the first implementation.
- Nine Rust unit tests are defined in src/lib.rs.

## Explicit limitations

- The current repository is memory-only. Data is lost when the process exits.
- No SQLite, filesystem, network, process, service, or host access is implemented.
- No concurrent/shared repository implementation is included.
- No component ABI entry points or dynamic loading are implemented.
- No build, test, registration, installation or activation has been performed.

## Next integration boundary

A persistent repository must implement ProjectRepository behind a separately reviewed storage adapter. It must use an approved ALPHA-owned storage capability, bounded transactions, atomic durability, migration/version policy, corruption handling and recovery tests. The domain component must not choose arbitrary host paths or open files itself.
