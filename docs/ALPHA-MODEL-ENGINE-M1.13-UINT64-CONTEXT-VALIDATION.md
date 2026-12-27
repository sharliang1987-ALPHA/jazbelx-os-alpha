# ALPHA Model Engine — M1.13 UINT64 context metadata validation

Status: **two additional adversarial test fixtures committed; compilation and execution remain pending**.

## Coverage added

The parser already rejects zero context lengths and requires the architecture prefix in `*.context_length` to match `general.architecture`. M1.13 adds explicit coverage for both rules on the UINT64 wire-type path:

1. `rejects_zero_uint64_context_length`: a zero UINT64 context length must return `InvalidValue("context_length")`.
2. `rejects_uint64_context_length_with_wrong_architecture`: `mistral.context_length` paired with `general.architecture = "llama"` must return the architecture-mismatch error.

The existing positive UINT64 fixture remains in place.

## Scope and status

- Parser behavior and public API unchanged.
- Two tests added; source now contains 49 test functions.
- README test inventory updated.
- No dependencies added.
- No CI, model loading, inference, Agent integration, ISO rebuild, PR, or merge.
- `main` remains unchanged.
- Tests are source fixtures only; they have **not** been compiled or executed.

Next validation gate remains a local offline run using `sh ci/validate-alpha-model-engine.sh` in a Rust-capable environment.
