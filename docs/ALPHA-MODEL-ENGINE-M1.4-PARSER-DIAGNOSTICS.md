# ALPHA MODEL ENGINE — M1.4 Parser diagnostics and edge cases

**Status:** source updated; execution and compilation not verified.
**Branch:** `implementation/alpha-model-engine-contract-v1`
**Scope:** additive diagnostics and deterministic boundary fixtures only.

## Changes

- Added public `ParseFailure` with byte offset, broad field label, and original `ParseError`.
- Added `parse_gguf_diagnostic` as an additive API. The existing `parse_gguf` signature and error enum remain unchanged for compatibility.
- The diagnostic offset is the stream cursor position at failure. It is a structural cursor position, not yet a precise per-field provenance annotation; the field label is intentionally `GGUF structure`.
- Added a fixture for checked addition overflow when converting an aligned relative tensor offset to an absolute file offset.
- Added a valid zero-tensor GGUF v3 inventory fixture.
- Added a diagnostic API assertion for the bad-magic failure position.

## Validation status

- Source was updated on the existing implementation branch.
- Three deterministic unit tests were added to the source.
- Rust compilation and test execution were **not** performed. The previously inspected antiX host did not have `rustc` or `cargo`, and its RAM/CPU constraints make an unplanned toolchain installation inappropriate.
- No ISO rebuild, CI run, deployment, PR, merge, or change to `main` was performed.

## Remaining M1 acceptance gaps

1. Run all parser tests with a compatible Rust 1.77+ toolchain.
2. Add property/fuzz smoke tests and an independent fixture generator.
3. Retain selected bounded metadata fields such as `general.architecture` and `general.name` in the inventory.
4. Improve field-level error context; M1.4 reports the cursor offset and a broad structural label only.
5. Review parser semantics against the pinned upstream GGUF revision and resolve any remaining format ambiguities before declaring M1 accepted.

**Conclusion:** M1.4 source changes are present, but M1 remains implemented-at-source / uncompiled / untested. This is not a runnable model engine.
