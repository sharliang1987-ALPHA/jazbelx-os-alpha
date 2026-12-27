# ALPHA Model Engine — M1.7 tensor-range and budget validation

Status: **additional source tests committed; no compilation or test execution**.

## Scope
M1.7 adds adversarial fixtures around the parser's existing tensor-range and resource-budget rules. It does not add tensor decoding or inference functionality.

## Added tests
- Accept a tensor whose payload ends exactly at the file boundary.
- Reject a tensor whose payload extends beyond the file boundary.
- Honor a non-default 64-byte tensor-data alignment and verify the computed data start and absolute tensor offset.
- Reject metadata when its aggregate byte budget is exceeded.

The source now contains 40 unit-test functions in total. These are test definitions only; they have not been compiled or run.

## Review notes
- The parser continues to use checked arithmetic for dimension products, tensor byte lengths, relative-to-absolute offsets, and range ends.
- Tensor payloads remain unread; only descriptors and bounded metadata are parsed.
- F32/F16 are the only accepted tensor types. Quantized tensor layouts remain explicitly unsupported.
- The deterministic malformed-input smoke test is not a coverage-guided fuzzer.

## Validation boundary
No local Rust compiler or Cargo execution, CI, ISO rebuild, model loading, inference, Agent integration, PR, or merge was performed. The user's antiX host remains unchanged.

## Next gate
Run `cargo test --manifest-path alpha-layer/model-engine/Cargo.toml` in a Rust 1.77+ environment. Resolve compiler/test failures before implementing tokenizer or tensor decoding. Then run a bounded coverage-guided fuzz target on parser input.
