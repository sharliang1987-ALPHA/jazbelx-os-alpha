# ALPHA Model Engine — M1.10 Tensor Range Consistency

Status: **source and adversarial fixtures updated; compilation and tests not yet executed**.

## Review scope

Reviewed the parser's treatment of tensor data offsets, alignment, payload lengths, overlap detection, and descriptor ordering.

## Changes

- Added a test for two adjacent payload ranges whose offsets and lengths respect the configured alignment.
- Added a test confirming that aligned gaps between tensor payloads are permitted. GGUF offsets need not imply tightly packed payloads.
- Added a test confirming overlap/range validation is independent of the order in which tensor descriptors appear in the file.
- Existing checks continue to require each relative offset to satisfy the declared alignment, use checked addition for absolute start/end, reject ranges beyond EOF, and reject intersecting non-empty ranges after sorting by start offset.
- Updated the crate README.

## Validation status

- Source contains **46** `#[test]` definitions, verified by retrieving the branch file.
- These are source-level fixtures only; no Rust compiler or Cargo test execution has been reported.
- No GGUF model was loaded and no tensor payload was read.
- No inference, Agent integration, CI run, ISO rebuild, PR, or merge was performed.
- `main` remains unchanged.

## Interpretation

Aligned gaps are accepted intentionally; they are not treated as corruption. Adjacent ranges are accepted when their sizes and offsets satisfy alignment. Descriptor order is preserved in the returned inventory while range validation uses a sorted copy.

## Next gate

Compile and run the suite using `sh ci/validate-alpha-model-engine.sh` with Rust/Cargo 1.77 or newer. If it passes, the next phase is independent GGUF fixture/corpus validation and fuzzing before tokenizer implementation.
