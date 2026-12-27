# ALPHA Model Engine — M1.6 metadata consistency and parser robustness

Status: **source updated; compilation and tests not executed**.

## Changes
- Record the architecture prefix from the single metadata key ending in `.context_length`.
- Validate the prefix against the raw-byte value of `general.architecture` after all metadata entries are read. This permits either metadata ordering.
- Reject a context-length key with an empty prefix, a missing `general.architecture`, or a mismatched architecture.
- Add tests for matching metadata when the context key appears first, mismatched architecture, and missing architecture.
- Add a bounded malformed-input smoke test that parses every prefix of a minimal valid fixture and applies deterministic single-byte mutations to its first 96 bytes under `catch_unwind`. This checks panic resistance for those cases; it is not a substitute for fuzzing.

## Validation boundary
- Four test functions were added; none have been compiled or executed in this environment.
- No Rust toolchain was installed or invoked on the user's antiX machine.
- No CI workflow, ISO rebuild, model loading, tokenizer, tensor backend, inference, Agent integration, PR, or merge was performed.
- The existing parser remains limited to GGUF v3 little-endian and F32/F16 tensor descriptors.

## Next gate
Compile the crate and run its complete unit-test suite in a Rust-capable environment. Then review metadata type semantics and tensor layout against the pinned upstream GGUF revision before adding quantized tensor support.
