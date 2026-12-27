# ALPHA Model Engine — M1.11 adjacent tensor test correction

Status: **source-level test correction committed; compilation and execution remain pending**.

## Finding

The M1.10 fixture `accepts_adjacent_tensor_payload_ranges` constructs:
- First tensor: 8 F32 elements = 32 bytes, relative offset 0.
- Second tensor: relative offset 32.
- Both payload ranges are adjacent and non-overlapping.

The previous assertion compared the second tensor start with the first tensor start plus 8 bytes. That was inconsistent with the fixture's 32-byte first payload.

## Correction

The assertion now compares the second tensor's absolute offset with:

```rust
parsed.tensors[0].absolute_offset + parsed.tensors[0].byte_len
```

This checks the intended adjacency boundary using the parser's computed byte length rather than a hard-coded value.

## Scope

- Only the test assertion changed.
- Parser behavior and public APIs are unchanged.
- Test count remains 46.
- No dependencies added.
- No CI workflow, ISO rebuild, model load, inference, Agent integration, PR, or merge performed.
- `main` remains unchanged.

## Validation status

This correction is verified as a committed source change only. The test has **not** been compiled or executed because the available development machine previously lacked `rustc` and `cargo`. The repository validation script remains the prescribed low-resource, offline test entry point:
`sh ci/validate-alpha-model-engine.sh`.

The next meaningful gate is to obtain a Rust toolchain in an isolated or otherwise suitable build environment and run the complete offline test suite before adding more parser features.
