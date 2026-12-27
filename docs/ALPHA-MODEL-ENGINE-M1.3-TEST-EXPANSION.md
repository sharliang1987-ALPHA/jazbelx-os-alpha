# ALPHA MODEL ENGINE — M1.3 Adversarial Test Expansion

**Status:** test source expanded; compilation and execution pending.
**Date:** 2026-12-26
**Branch:** `implementation/alpha-model-engine-contract-v1`
**Parser blob:** `ed2b88eba84f27e631695e3401cecfb01b988acd`

## Changes

Added deterministic fixtures covering:

- Valid minimal F16 tensor inventory.
- Duplicate tensor names.
- Invalid BOOL array element.
- Valid BOOL array.
- Raw non-UTF-8 bytes in a metadata string value.
- Negative header counts.
- Header metadata and tensor counts above ALPHA limits.
- Metadata array count above the configured limit.
- Nested metadata array rejection.
- Truncated metadata array payload.
- Earlier M1.2 additions: non-ASCII key and key length above 65,535 bytes.

The source now contains 26 unit tests. This is a source count only, not a test pass count.

## Important validation notes

- F16 fixture uses a small in-memory byte vector; no production model is downloaded.
- Metadata string values remain raw bytes; metadata keys are ASCII-only and bounded.
- Array element counts are rejected before iterating or allocating.
- Negative counts are rejected before conversion to unsigned values.
- No external dependencies were added.

## Outstanding before M1 acceptance

1. Compile and execute all tests with the declared Rust 1.77 minimum or a compatible pinned toolchain.
2. Add deterministic valid array fixture(s) for numeric/string arrays, plus malformed tensor table and alignment-overflow fixtures.
3. Improve parser errors with byte offsets and field context.
4. Expose only bounded selected metadata needed for model identity and architecture; do not retain tokenizer vocabularies wholesale.
5. Add fuzz smoke testing in a controlled low-resource environment.
6. Record exact command, toolchain version, test results, and peak resource use.

No inference engine, tokenizer, tensor decoder, model download, ISO rebuild, CI run, PR, merge, or change to `main` is included.
