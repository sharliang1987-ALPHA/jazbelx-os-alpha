# ALPHA Model Engine — M1 parser implementation

Status: **source implemented; compilation and tests not yet executed**.

## Scope

This crate provides a dependency-free, read-only GGUF v3 structural parser. It reads the header, bounded metadata, tensor descriptors and validates tensor byte ranges. It retains bounded raw-byte values for `general.architecture` and `general.name`, plus a validated architecture-specific `*.context_length` scalar whose key prefix must exactly match `general.architecture`, regardless of metadata ordering. It does not read tensor payloads, allocate tensor buffers, decode tokenizers, load models, download files, or perform inference.

Supported profile:
- GGUF v3, little-endian.
- Metadata scalar types defined by the pinned GGUF header; arrays of supported scalar/string types.
- F32 and F16 tensor payload descriptors only.
- No nested metadata arrays.
- No big-endian detection or support. GGUF documentation states that endianness cannot currently be reliably inferred from the file alone; ALPHA therefore assumes little-endian and rejects unsupported versions rather than guessing.

## Limits

Defaults are policy limits, not format maxima:
- File: 16 GiB (bounded reads; no whole-file read).
- Metadata and tensor entries: 65,536 each.
- Individual string: 1 MiB.
- Array elements: 1,000,000.
- Aggregate metadata bytes: 64 MiB.
- Tensor rank: 1–4.
- Tensor name: 64 bytes.
- Alignment: power of two, 1–4096; default 32.

All length arithmetic and tensor range calculations use checked arithmetic. Header entry counts are checked against conservative minimum descriptor sizes before loops or tensor-vector allocation, preventing impossible counts in short files from driving large allocations. Metadata arrays are skipped without allocating their full contents. Boolean scalar and array encodings are checked to be 0 or 1.

## Upstream format reference

Reviewed against ggml-org/ggml commit:
`1b7fc2e968acd728a254926a97e673ce375e0942`

- `include/gguf.h`: header field order, wire types, strings, dimensions and alignment.
- `docs/gguf.md`: file layout, alignment, endianness caveat and tensor type table.

This pins the reviewed reference revision; it does not imply compatibility with every later or earlier GGUF variant.

## Source and tests

- `src/lib.rs`: parser, limits, inventory types, selected model metadata extraction, diagnostic wrapper and unit fixtures.
- `GgufInventory` exposes `architecture`, `model_name` and `context_length` as optional fields. String values remain raw bytes; callers must not assume UTF-8.
- Tests cover the minimal F32/F16 paths, invalid magic, truncated payload, unsupported quantized type, file-size limits, duplicate metadata keys, invalid boolean and alignment values, NUL tensor names, zero dimensions, overlapping payloads, misaligned offsets, caller/file length mismatch, dimension-product and offset overflow, empty inventory, diagnostic offsets, selected metadata extraction, invalid selected-metadata values, context-key/architecture consistency, UINT64 context-length extraction, zero and architecture-mismatch rejection for UINT64 context metadata, metadata ordering independence, bounded malformed-input panic smoke checks, exact tensor end-of-file boundaries, out-of-bounds payloads, non-default tensor alignment, aggregate metadata-budget enforcement scoped to metadata records, independent of tensor descriptor accounting, impossible header-count preflight checks before descriptor allocation, adjacent aligned tensor ranges, permitted aligned gaps, and range validation independent of descriptor order.

## Validation status

Source and adversarial fixtures have been added, but they are **not yet compiled or executed**. The M1.6 malformed-input checks are deterministic smoke tests, not a coverage-guided fuzzer. No CI workflow was triggered. No ISO was rebuilt. No runtime or Agent integration is claimed. The suite now contains 50 test functions, but they remain uncompiled and unexecuted. Next gate is compilation and execution in a Rust-capable environment, followed by coverage-guided fuzzing and independent review of format edge cases.
