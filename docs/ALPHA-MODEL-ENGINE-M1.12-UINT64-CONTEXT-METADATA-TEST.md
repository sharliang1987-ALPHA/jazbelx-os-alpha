# ALPHA Model Engine — M1.12 UINT64 context metadata test

Status: **test fixture added and committed; compilation and execution remain pending**.

## Change

Added `extracts_uint64_context_length` to exercise the GGUF metadata path where an architecture-specific `*.context_length` value is encoded as UINT64 (wire type 10).

The fixture includes:
- `general.architecture = "llama"`
- `llama.context_length = 131072` encoded as little-endian UINT64

The test asserts that the parser exposes `Some(131072)` as the context length.

## Scope

- Parser implementation and public API unchanged.
- One test added; source now contains 47 test functions.
- README coverage inventory updated.
- No dependencies added.
- No CI, model loading, inference, Agent integration, ISO rebuild, PR, or merge.
- `main` remains unchanged.

## Validation status

The source and README changes are committed to `implementation/alpha-model-engine-contract-v1`. The test is **not yet compiled or executed**. Source-level presence is not a passing test result. Run `sh ci/validate-alpha-model-engine.sh` in a Rust-capable environment to compile and execute the offline suite.
