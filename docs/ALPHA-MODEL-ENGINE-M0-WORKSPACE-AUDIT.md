# ALPHA MODEL ENGINE — M0 Rust Workspace Audit

**Status:** static repository audit; no compilation or dependency resolution performed.  
**Date:** 2026-12-26  
**Scope:** `jazbelx-os-alpha`, `alpha-os-lab`, and `AlPHA-RUNTIME/alpha-runtime`.  
**Target branch:** `implementation/alpha-model-engine-contract-v1`.

## Executive result

No native model-inference engine, GGUF implementation, tokenizer implementation, tensor kernel, or inference backend was found in the audited Rust source trees. The existing Rust code belongs to ALPHA MEMORY and isolation/process-runtime responsibilities. It must not be repurposed as model inference.

There is no repository-wide Rust workspace in the ALPHA OS tree. Rust projects are separate package roots. The model engine should begin as its own isolated package/workspace and integrate through a narrow local API after its inference path is validated.

## Repository inventory

### 1. jazbelx-os-alpha — branch implementation/alpha-model-engine-contract-v1

The recursive Git tree contains two Rust package roots:

| Package path | Package | Edition | rust-version | License |
|---|---|---:|---:|---|
| `alpha-layer/alpha-memory` | `alpha-memory-policy` | 2021 | 1.77 | MIT |
| `alpha-layer/isolation-runtime` | `alpha-isolation-runtime` | 2021 | 1.77 | UNLICENSED |

There is no root `Cargo.toml`, root `Cargo.lock`, Rust toolchain pin, or shared Cargo workspace in this repository tree.

#### ALPHA MEMORY dependencies

Declared in `alpha-layer/alpha-memory/Cargo.toml`:

- `ignore = 0.4`
- `libc = 0.2`
- `rusqlite = 0.32` with `bundled`
- `syn = 2` with `full, visit`
- `proc-macro2 = 1` with `span-locations`
- `quote = 1`
- `sha2 = 0.10`
- `serde = 1` with `derive`
- `serde_json = 1`

This crate implements memory/policy/storage and source-analysis functionality. The presence of `sha2`, `serde`, or parsing dependencies does not make it an inference engine. Do not couple model tensor execution to its database or policy crate.

#### ALPHA isolation runtime dependencies

Declared in `alpha-layer/isolation-runtime/Cargo.toml`:

- `serde = 1` with `derive`
- `serde_json = 1`

A package-local `Cargo.lock` exists. Its recorded graph includes the above and their transitive serialization/proc-macro dependencies. This crate is a narrow preflight/protocol component, not a model runtime.

### 2. alpha-os-lab — main

The audited Rust tree contains the same ALPHA MEMORY package and source family. It has no root Cargo workspace manifest in the repository tree and no separate inference crate. The MEMORY package's `store.rs` differs in size from the OS branch, so the two repository copies must not be assumed identical or interchangeable without a deliberate source-of-truth decision.

### 3. AlPHA-RUNTIME/alpha-runtime — branch implementation/runtime-capability-gate-v1

The repository has a root Cargo workspace:

```toml
[workspace]
members = ["alpha-runtime"]
resolver = "2"

[workspace.package]
edition = "2021"
license = "UNLICENSED"
version = "0.1.0"
```

The member package `alpha-runtime` inherits edition, license, and version from the workspace. It has no dependencies declared in its package manifest and no `Cargo.lock` was found in the audited branch tree. No `rust-version` or `rust-toolchain.toml` was found in the tree.

The CI workflow uses the stable Rust toolchain and runs formatting, workspace check, Clippy, and tests. This is workflow configuration, not evidence that this audit executed those checks.

Runtime owns process supervision and isolation. It is not a model-inference backend and should remain a separate subsystem.

## Dependency and licensing conclusions

1. Existing manifests show Rust 2021 and MSRV 1.77 for MEMORY and OS isolation. Runtime uses Rust 2021 but does not currently declare an MSRV. This audit does not prove that every dependency or source file builds with 1.77.
2. Existing shared dependencies include `serde` and `serde_json`; MEMORY additionally declares `sha2`. These can be considered for reuse only after independent version, license, security, and offline-availability review.
3. No existing declarations for `half`, `rayon`, `memmap2`, GGUF parsers, tokenizer libraries, BLAS, CUDA, or Vulkan bindings were found in the audited manifests/tree.
4. The MEMORY crate is MIT; the OS isolation crate and Runtime workspace are marked UNLICENSED. Do not copy or link source across these package boundaries as though the entire ecosystem had one permissive license. Resolve repository-level licensing before extracting shared crates.
5. Do not add a heavyweight tensor/BLAS/GPU dependency for the first CPU-only proof. The initial parser and reference path should minimize dependencies and have deterministic, bounded behavior.

## M0 architecture decision

Create a standalone model-engine package under:

```text
alpha-layer/
  model-engine/
    Cargo.toml
    Cargo.lock
    src/
      lib.rs
      format/
      tokenizer/
      tensor/
      inference/
      api/
    tests/
      fixtures/
```

This is a proposed location, not an existing package. Keep it independent from MEMORY and RUNTIME at first. Do not add it to a cross-repository or OS-wide workspace yet.

### Initial package policy

- Rust edition: 2021.
- Initial MSRV target: 1.77, matching existing OS Rust packages, subject to an actual toolchain/build check before it becomes a supported guarantee.
- Keep the first crate dependency-light. Use standard-library bounded byte parsing for the first GGUF reader; add a hashing dependency only after selecting and reviewing its exact version/license and confirming offline availability.
- Do not add `rayon`, memory mapping, BLAS, GPU bindings, or third-party tokenizer frameworks in M0.
- Keep tokenizer and tensor interfaces internal until the first supported model architecture and fixtures are selected and tested.
- Pin all resolved dependencies in the package-local lockfile once the package is initialized.
- Treat third-party model files and tokenizer metadata as untrusted data; no dynamic code loading or executable deserialization.

## M0 completion status

| Check | Result |
|---|---|
| Rust package roots inventoried | Complete — static tree audit |
| Editions and declared MSRV recorded | Complete where declared |
| Existing dependency manifests reviewed | Complete |
| Existing inference implementation found | No |
| Shared workspace across ALPHA OS | No |
| Model-engine workspace created | Not yet |
| Dependency licenses/security reviewed | Not yet |
| Rust compilation/tests | Not run |

## Next implementation gate: M1

Before writing parser code, establish the exact GGUF v3 fields and supported tensor type subset from the public format specification, then write a parser contract and adversarial fixture matrix. Keep parsing independent of tokenizer and inference. Reject malformed lengths, integer overflow, invalid alignment, out-of-file offsets, overlapping tensor ranges, unsupported tensor types, and excessive metadata/counts. No model loading or allocation proportional to untrusted dimensions should occur before validation.

No source implementation, compilation, test run, ISO rebuild, deployment, PR, merge, or change to `main` is included in this M0 audit.
