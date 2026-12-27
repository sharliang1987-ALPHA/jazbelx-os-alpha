# ALPHA MODEL ENGINE — M1.2 Source Audit

**Status:** static source audit completed; parser remains uncompiled and untested.
**Date:** 2026-12-26
**Repository:** `sharliang1987-ALPHA/jazbelx-os-alpha`
**Branch:** `implementation/alpha-model-engine-contract-v1`
**Reviewed parser blob:** `ebe26d2e4e40484d36cfd77db78f2fe9754f3036`
**Pinned upstream source:** `ggml-org/llama.cpp`, commit `3bc92c8914db251f1eab3c01feddd2162ec3a71c`.

## 1. Wire integer widths resolved

The current upstream sources are not perfectly consistent in their descriptive/schema representations:

- `ggml/include/gguf.h` documents the header tensor and KV counts as signed `int64_t`, and tensor dimensions as signed `int64_t`.
- `ggml/src/gguf.cpp` reads both header counts into `int64_t`, rejects negative values, reads dimensions into signed `int64_t` storage, and rejects negative dimensions.
- The prose/schema in `ggml/docs/gguf.md` describes header counts and dimensions as `uint64`.

For the parser's pinned compatibility profile, the implementation follows the executable upstream reader and public header: signed 64-bit header counts and dimensions, rejecting negative values. This is not an unreviewed parser bug. The upstream docs/schema discrepancy is recorded and must be revisited when the pin changes.

## 2. Confirmed implementation alignment

- GGUF v3 little-endian only.
- Header counts are read as signed 64-bit and checked non-negative before conversion.
- Tensor dimensions are read as signed 64-bit and checked before conversion.
- Tensor offsets are unsigned 64-bit and relative to the tensor-data section.
- Metadata type IDs 0–12 and scalar widths match the upstream enum.
- Tensor type IDs 0 and 1 map to F32 and F16; other types fail closed.
- Default alignment is 32; `general.alignment` is accepted only as UINT32 and must be a bounded power of two.
- Zero-tensor files do not force an alignment padding step, matching `gguf_get_data_offset` semantics in the public header.
- Payload data is not read or allocated.

## 3. Gaps before M1 acceptance

1. Metadata keys are checked for empty/NUL but not yet for the format's ASCII-key restriction.
2. The parser's configurable string limit (1 MiB) is looser than the upstream metadata-key maximum (65,535 bytes); enforce the smaller limit for keys specifically.
3. Test coverage is missing explicit fixtures for F16, duplicate tensor names, invalid BOOL arrays, valid arrays, raw non-UTF-8 string values, and extreme header counts.
4. The parser currently returns tensor inventory but does not retain selected model identity/architecture metadata. That is acceptable for structural M1.2 review, but must be added before model registration/tokenizer work.
5. Error values do not yet include byte offsets/field context as required by the contract.
6. No Rust compiler is available in the user's current antiX environment; no compilation or test execution is claimed.

## 4. Next implementation step

M1.3 should make the metadata-key validation stricter and add the missing deterministic fixtures. Keep the crate dependency-free. Do not download a model, add a heavyweight dependency, run CI, rebuild the ISO, or change `main` for this step.

## 5. Validation boundary

This audit is a static comparison of the current parser source against the pinned upstream reader/header. It does not establish successful compilation, passing tests, compatibility with arbitrary GGUF files, tokenizer support, tensor decoding, or inference readiness.
