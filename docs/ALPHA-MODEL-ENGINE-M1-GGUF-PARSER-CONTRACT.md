# ALPHA MODEL ENGINE — M1 GGUF Parser Contract

**Status:** implementation contract and test design; parser source not yet written.  
**Date:** 2026-12-26  
**Branch:** `implementation/alpha-model-engine-contract-v1`  
**Normative reference:** ggml-org/ggml, `docs/gguf.md` and the corresponding GGUF definitions in `include/gguf.h`. The upstream format is evolving; pin the reviewed specification revision when implementation begins.

## 1. Objective

Implement a read-only, bounded GGUF v3 structural parser that can safely inventory a model file without allocating tensor payloads or executing model data.

M1 does not implement tokenization, tensor decoding, inference, model execution, network downloads, or model installation.

## 2. File layout and byte order

The parser must read the GGUF header in this order:

1. Magic: four bytes, ASCII `GGUF`.
2. Version: unsigned 32-bit integer.
3. Tensor count: unsigned 64-bit integer.
4. Metadata key/value count: unsigned 64-bit integer.
5. Metadata entries.
6. Tensor information entries.
7. Padding to the data alignment.
8. Tensor data region.

The parser's first supported profile is GGUF version 3, little-endian. Unsupported versions and byte-order profiles must fail explicitly; do not guess byte order from arbitrary values. Upstream documentation describes v3 and big-endian data, but notes limitations in identifying big-endian files. The implementation must pin an unambiguous detection rule from the reviewed upstream source before claiming big-endian support.

All reads must be exact and checked. No unchecked casts from u64 to usize, no unchecked arithmetic, and no allocation derived directly from an untrusted count.

## 3. Bounded parser profile

Initial conservative limits (compile-time constants, adjustable only with explicit review):

| Field | Initial maximum |
|---|---:|
| File size | 16 GiB (streamed file; never read wholesale) |
| Metadata entries | 65,536 |
| Tensor entries | 65,536 |
| String byte length | 1 MiB |
| Array element count | 1,000,000 |
| Tensor dimensions | 4 |
| Tensor name bytes | 64 |
| Alignment | power of two, 1–4096 bytes |
| Total metadata bytes | 64 MiB |

These are ALPHA safety policy limits, not GGUF format maxima. Reject values above them before allocating memory or iterating over attacker-controlled counts.

Use checked addition/multiplication for every length, offset, dimension product, and alignment operation. Arithmetic overflow is a hard parse failure.

## 4. Metadata representation

Support the GGUF metadata value types:

- UINT8, INT8
- UINT16, INT16
- UINT32, INT32
- FLOAT32
- BOOL
- STRING
- ARRAY (with an element type and count)
- UINT64, INT64
- FLOAT64

Unknown metadata type IDs fail closed in M1. Arrays must be homogeneous. Nested arrays are not part of the supported profile unless the pinned upstream specification explicitly permits them; reject them rather than recursively parsing without a depth budget.

Preserve string payloads as raw bytes. Do not require every string value to be valid UTF-8. Metadata keys and tensor names must be validated according to the format's key/name restrictions and bounded byte lengths.

Reject duplicate metadata keys in M1 rather than silently choosing first/last. Validate boolean encodings as 0 or 1. Reject truncated scalar values, truncated strings, and arrays whose declared count cannot fit in the remaining file or configured budget.

Record only a bounded metadata inventory. Do not print or log full tokenizer vocabularies or arbitrary metadata values.

## 5. Alignment and tensor metadata

- Use `general.alignment` when present and valid; otherwise use the format default of 32 bytes.
- Validate the alignment value before using it.
- Compute the tensor data section start by checked alignment of the end of the tensor-info table.
- Each tensor's relative data offset must satisfy the alignment rule.
- Tensor dimensions must be nonzero and within the configured rank and per-dimension limits.
- Tensor names must be unique.
- Tensor type IDs must be recognized by the pinned type table before calculating payload sizes.
- Compute element counts and byte sizes with checked arithmetic using the authoritative block-size/type-size definitions for each supported tensor type.
- Validate every tensor range against file length and the data section start.
- Reject overlapping tensor byte ranges.
- Reject any range that overflows, begins outside the data section, or extends beyond end-of-file.

Important distinction: GGUF offsets are relative to the tensor data section, not absolute file offsets. Convert them to absolute offsets only with checked addition.

## 6. Initial tensor type policy

M1 separates format recognition from tensor decoding. The first parser profile may inventory tensor type IDs but must not claim it can validate a payload extent for an unknown type.

For the first strict profile, accept only types whose exact block size and byte size are included in the pinned, reviewed type table. Begin with F32 and F16 only. Other types (including quantized formats) are reported as unsupported and cause strict validation to fail until their block geometry is implemented and tested.

Do not infer quantization layouts from names or numeric type IDs alone. The authoritative GGML type definitions can change over time.

## 7. I/O and resource model

- Parse through bounded reads from a regular file; do not load the entire model into RAM.
- Do not memory-map model files in M1.
- Do not allocate tensor payloads.
- Do not decompress, execute, deserialize code, or follow embedded paths/URLs.
- Avoid following symlinks when opening a model file; the later model-store integration must use descriptor-relative safe opening.
- Do not run as root.
- Keep parser CPU work bounded by the count/size limits.
- Return structured errors with byte offset and field context; do not include raw file contents.

## 8. Parser output

A successful parse returns a structural inventory only:

- format version and byte order profile
- file length
- metadata count and bounded key/type summaries
- architecture/name fields when present and valid
- alignment and absolute data-section offset
- tensor count
- per-tensor name, rank, dimensions, type ID/name, relative offset, validated byte length
- total validated tensor bytes
- warnings for optional or unrecognized non-executable metadata

The parser does not declare a model runnable. Architecture support, tokenizer compatibility, tensor decoding, and inference are later gates.

## 9. Adversarial test matrix

Every case must be a deterministic fixture or generated byte sequence. Tests must assert a structured rejection and must not panic, hang, or attempt large allocations.

### Header and framing
- empty file and truncated magic
- incorrect magic
- truncated version/count fields
- unsupported versions
- maximal u64 counts
- counts exceeding policy limits
- header fields causing arithmetic overflow

### Metadata
- truncated key, type, scalar, string, and array payload
- invalid/unknown metadata type
- array count overflow and count above limit
- unsupported nested array
- invalid boolean value
- duplicate key
- invalid key encoding / forbidden NUL
- raw string bytes that are not UTF-8
- total metadata budget exceeded

### Tensor table and alignment
- zero dimensions and excessive rank
- dimension multiplication overflow
- duplicate tensor names
- unsupported tensor type
- invalid alignment: zero, non-power-of-two, or above maximum
- misaligned tensor data offset
- alignment-rounding overflow
- tensor range outside file
- relative-to-absolute offset overflow
- overlapping tensor ranges
- truncated tensor payload
- metadata table that leaves no room for required alignment/data

### Robustness
- random bounded byte corpus
- repeated parse of the same fixture gives identical inventory
- parser never allocates proportional to tensor payload size
- parser never panics on malformed input
- fuzz targets for header, metadata values, and tensor table

## 10. Required test fixtures

Start with tiny hand-authored files, not downloaded production models:

1. Minimal valid GGUF v3 with zero tensors and no metadata.
2. Minimal valid GGUF v3 with one scalar metadata entry.
3. Valid string metadata with non-UTF-8 raw value bytes.
4. Valid array metadata.
5. Valid single F32 tensor with aligned data.
6. Valid single F16 tensor with aligned data.
7. Valid multiple non-overlapping tensors.
8. One malformed fixture for each adversarial class above.

The fixture generator must be independent from the parser implementation so that parser and fixture do not share the same bug.

## 11. M1 acceptance criteria

M1 is complete only when:

- The parser source is implemented in the standalone model-engine package.
- The pinned upstream GGUF specification/type-table revision is recorded.
- Every structural read is bounds-checked and every arithmetic operation is checked.
- All valid fixtures parse to expected inventories.
- All adversarial fixtures fail safely.
- Unit tests and fuzz smoke tests execute successfully in a compatible environment.
- No tensor payload is loaded or allocated.
- The test report records toolchain version, commands, results, and resource use.

Static review or a written contract alone does not satisfy implementation or test acceptance.

## 12. References

- `https://github.com/ggml-org/ggml/blob/master/docs/gguf.md`
- `https://github.com/ggml-org/llama.cpp/blob/master/ggml/include/gguf.h`
- `https://github.com/ggml-org/llama.cpp/blob/master/ggml/src/gguf.cpp`

No parser source, compilation, test execution, ISO rebuild, deployment, PR, merge, or modification to `main` is included in this document.
