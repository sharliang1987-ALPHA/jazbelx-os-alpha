# ALPHA Model Engine — M1.9 Header Count and Allocation Hardening

Status: **source updated; compilation and tests not yet executed**.

## Finding

The parser exposes configurable `Limits`. Although the default entry limits are conservative, callers can raise them. Before this change, a hostile GGUF header could claim a large tensor count while providing too few descriptor bytes. The parser could attempt `Vec::with_capacity(tensor_count)` before discovering that the file was truncated.

## Changes

- Added a conservative minimum-size preflight for metadata entries and tensor descriptors immediately after reading the header.
- Added a second tensor-descriptor feasibility check immediately before allocating the tensor inventory. This is necessary because parsing metadata can consume bytes after the initial header preflight.
- The lower bounds are intentionally conservative: at least 12 bytes per metadata entry and 32 bytes per tensor descriptor. They are allocation guards, not complete format validation.
- Added three adversarial unit tests covering impossible metadata counts, impossible tensor counts, and tensor counts that become impossible after metadata parsing.
- Updated the crate README.

## Validation status

- Source contains **43** `#[test]` definitions, verified by retrieving the branch file.
- Tests have not been compiled or run because the available development host previously reported no `rustc` or `cargo`.
- No CI workflow, cloud build, ISO rebuild, model load, inference, Agent integration, PR, or merge was performed.
- `main` remains unchanged.

## Next gate

Run `sh ci/validate-alpha-model-engine.sh` in an environment with Rust/Cargo 1.77 or newer. Only after compilation and tests pass should M1 move to an independent GGUF corpus and coverage-guided fuzzing. The parser remains structural inspection only; it is not yet an inference engine.
