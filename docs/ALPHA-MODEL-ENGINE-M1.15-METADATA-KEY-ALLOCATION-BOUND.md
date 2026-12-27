# ALPHA Model Engine — M1.15 metadata-key allocation bound

Status: **source correction and regression test committed; execution pending**.

## Finding

Metadata keys were read using the general string limit (1 MiB by default), then checked against the GGUF key-format limit of 65,535 bytes. The parser therefore allocated a buffer larger than the format permits before rejecting an oversized key.

## Correction

- The metadata-key reader now applies the stricter of the configured string limit and 65,535 bytes before allocation.
- The regression test now expects the bounded reader to reject a 65,536-byte key with `LimitExceeded("metadata key")`.
- Other metadata string values and array strings retain their independent configured string limit.

## Validation

- Updated source committed to `implementation/alpha-model-engine-contract-v1`.
- Test definitions remain at 50; this is a correction to an existing test, not a test-count increase.
- Source has not been compiled and tests have not been executed.
- No CI, model load, inference, Agent integration, ISO rebuild, PR, or merge.
- `main` remains unchanged.

Next gate: run the offline validation script in a Rust-capable environment.
