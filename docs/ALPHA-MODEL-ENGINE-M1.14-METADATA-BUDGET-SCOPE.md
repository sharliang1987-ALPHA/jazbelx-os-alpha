# ALPHA Model Engine — M1.14 metadata budget scope

Status: **parser accounting correction and regression fixture committed; execution pending**.

## Finding

The reader's aggregate metadata-byte counter was also charged for tensor descriptor fields (tensor names, ranks, dimensions, type and offsets). This conflated the metadata-section budget with descriptor parsing and could reject a file based on bytes that are not metadata entries.

## Correction

- Added a bounded tensor-name reader that applies the existing per-name size limit but does not charge the metadata-section byte budget.
- Removed metadata-budget accounting from tensor descriptor rank, dimensions, type and offset fields.
- Metadata keys, metadata types and metadata values continue to count toward `max_total_metadata_bytes`.
- Tensor descriptor memory remains bounded by tensor-entry count, name length and tensor-rank limits.

## Regression test

Added `tensor_descriptors_do_not_consume_metadata_byte_budget`. It parses a one-tensor fixture with zero metadata entries and a zero-byte metadata budget, and asserts that the tensor is still inventoried.

The source now contains 50 test functions. README inventory updated.

## Validation and scope

- Source-level change and test fixture committed to `implementation/alpha-model-engine-contract-v1`.
- Test has **not** been compiled or executed.
- No dependencies, CI, model loading, inference, Agent integration, ISO rebuild, PR, or merge.
- `main` remains unchanged.

Next gate: execute `sh ci/validate-alpha-model-engine.sh` offline in a Rust-capable environment.
