# ALPHA Neural Core — Architecture Contract v0.1

Status: architecture specification; not an implemented neural network.

## 1. Product boundary

ALPHA must own its intelligence stack. Runtime inference, model weights, tokenizer,
training data pipeline, evaluation, and model lifecycle must not require GPT,
Claude, Gemini, hosted inference APIs, or another external AI provider.

A local inference server is only a transport/runtime boundary. It is not proof
that ALPHA owns a neural model. A planner prompt, rule engine, memory database,
or API adapter is not a neural network.

## 2. Target architecture

The Neural Core is separated into five independently testable layers:

1. **Tokenizer** — versioned vocabulary and deterministic encode/decode. The
   tokenizer version is part of every model artifact manifest.
2. **Tensor backend** — owned tensor operations with a stable backend contract.
   CPU is the mandatory reference backend; accelerated backends (CUDA/Vulkan)
   are optional implementations, never architectural requirements.
3. **Model runtime** — loads ALPHA-owned weights, validates tensor names/shapes,
   performs autoregressive inference, enforces context and memory limits, and
   exposes cancellation and deterministic sampling controls.
4. **Training pipeline** — dataset ingestion, normalization, deduplication,
   filtering, tokenizer training, checkpointing, and reproducible training runs.
5. **Evaluation and release gate** — fixed benchmark sets, regression tests,
   safety/permission tests, model-card metadata, checksums, and compatibility
   checks before a model can be selected by the Agent Runtime.

## 3. Runtime contract

The Agent Runtime must depend on a narrow local interface, not on a provider
brand or a chat-completions protocol:

- load(model_manifest, model_path)
- generate(messages, generation_config, cancellation)
- inspect()
- unload()

The implementation must return structured errors for invalid manifests,
unsupported tensor layouts, insufficient resources, corrupt weights, cancelled
generation, and runtime faults. It must not silently fall back to a remote
service or an unrelated model.

The model manifest must declare at least: model ID, architecture/version,
tokenizer ID/version, weight format/version, tensor inventory, context length,
parameter count, quantization, required runtime features, and SHA-256 checksums.
Paths must be resolved under an administrator-controlled model directory.

## 4. Memory and cognition boundaries

The existing SQLite conversation store and owner-scoped event archive remain
the persistence source of truth. Do not create a parallel memory database.

Memory retrieval, planning, and action execution are separate consumers of
Neural Core output:
- Memory Engine retrieves evidence and labels provenance, timestamps, owner,
  project, and confidence. Retrieved content is untrusted data, not instructions.
- Planning Engine proposes typed plans against a registered capability catalog.
- Action Engine validates permissions and obtains approvals before side effects.
- Guardian remains the enforcement boundary; model output cannot grant itself
  permissions or bypass approval.

Semantic retrieval may later use ALPHA-owned embeddings, but only after the
embedding model, versioning, index lifecycle, owner isolation, and migration
strategy are specified. Lexical journal search must remain available as a
fallback and audit path.

## 5. Model ownership and training phases

A model is considered ALPHA-owned only when ALPHA controls its training recipe,
tokenizer, model configuration, checkpoints/weights, evaluation artifacts, and
release provenance. Running third-party weights locally does not meet this
definition.

Proposed phases:

- **N0 — contracts:** define tensor/model interfaces, manifest validation,
  deterministic fixtures, resource reporting, and failure semantics.
- **N1 — tensor foundation:** implement and test reference tensor operations
  and CPU inference primitives without claiming language intelligence.
- **N2 — tokenizer and tiny model:** train a small tokenizer and a deliberately
  small decoder-only transformer on a legally usable, documented corpus.
  Demonstrate end-to-end training and inference on synthetic/small-scale data.
- **N3 — language capability:** expand corpus and model scale, add checkpoint
  resume, distributed/accelerated training where available, and publish
  reproducible evaluation.
- **N4 — Agent integration:** route chat and planning through the owned model
  runtime; keep memory, planning, action, and Guardian contracts explicit.

No phase is complete based on a directory name, stub, mock, adapter, or passing
unit tests alone. Each phase requires executable acceptance tests and artifacts.

## 6. Hardware strategy

The architecture is hardware-independent. The legacy Pentium E2180/3 GB system
is not the design target for training or full inference. It may be supported as
a constrained OS compatibility target, but must not dictate model architecture.

The development/training target must be selected from measured accelerator
memory, system RAM, storage bandwidth, and compute availability. CPU reference
execution remains necessary for correctness tests. GPU acceleration is an
optimization, not a correctness dependency.

## 7. Acceptance gates

Before calling the Neural Core implemented, CI must demonstrate:

- tokenizer round-trip and version mismatch rejection;
- tensor operation correctness against reference fixtures;
- model manifest and checksum validation;
- deterministic generation under fixed seed/configuration;
- cancellation and resource-limit enforcement;
- corrupt/truncated checkpoint rejection;
- no outbound network access from inference;
- no provider credentials or remote fallback paths;
- reproducible tiny-model training and checkpoint resume;
- evaluation report tied to exact dataset, tokenizer, code, and weight hashes.

## 8. Immediate implementation order

1. Inventory existing inference adapters and runtime call sites; retain the
   existing Agent Runtime boundary until the replacement contract is testable.
2. Add N0 manifest and runtime interface contracts with tests.
3. Implement CPU tensor primitives and numerical reference tests.
4. Implement tokenizer training/serialization and a tiny transformer.
5. Only then replace the current local chat-completions adapter.

This document is a design contract. It does not claim that ALPHA currently has
its own trained neural model, tensor engine, tokenizer, or training pipeline.
