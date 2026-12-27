# ALPHA MODEL ENGINE — M1.5 Selected Metadata Extraction

**Status:** source updated; compilation and tests not executed.
**Branch:** `implementation/alpha-model-engine-contract-v1`

## Implemented

The GGUF inventory now retains a bounded subset of model identity metadata without retaining the complete metadata table:

- `general.architecture` as raw bytes.
- `general.name` as raw bytes.
- An architecture-specific `*.context_length` value, accepting UINT32 or UINT64.
- Empty architecture identifiers and zero context lengths are rejected.
- Selected string fields must use the GGUF STRING wire type.
- Multiple architecture-specific context-length fields are rejected as ambiguous.
- Existing alignment handling remains intact.
- String values remain raw bytes; no implicit UTF-8 conversion is performed.

The parser still skips all other metadata values under the existing limits. It does not retain tokenizer vocabulary or arbitrary metadata.

## Tests added

Three deterministic unit fixtures were added:
1. Extract architecture, model name and context length.
2. Reject a non-STRING architecture field.
3. Reject zero context length.

The existing diagnostic and overflow tests remain in place.

## Review notes

- The context-length selector currently recognizes keys ending in `.context_length`; it does not yet verify that the prefix matches the extracted `general.architecture`. That cross-field consistency check is a follow-up requirement.
- Selected metadata strings are bounded by the existing per-string limit and aggregate metadata budget.
- The public inventory stores bytes, not UTF-8 strings, to preserve source bytes.

## Validation

- GitHub source update confirmed on the implementation branch.
- Rust compilation and unit-test execution remain unverified. The antiX host previously inspected has no Rust toolchain, and no toolchain installation or cloud CI was initiated.
- No ISO rebuild, runtime integration, deployment, PR, merge, or `main` modification occurred.

## Remaining M1 work

1. Verify selected context-length key prefix against `general.architecture`.
2. Add property-based/fuzz smoke tests and independent fixture generation.
3. Review tensor geometry against the pinned upstream type definitions.
4. Compile and execute the complete test suite in a compatible environment.
5. Only after those gates pass, declare M1 accepted.

**Conclusion:** M1.5 improves metadata inventory, but this is still a structural parser foundation—not a tokenizer, inference engine, or runnable ALPHA model runtime.
