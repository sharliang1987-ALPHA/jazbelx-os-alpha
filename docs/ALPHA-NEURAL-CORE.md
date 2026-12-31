# ALPHA Neural Core 0.1

This is the first ALPHA-owned neural architecture, implemented from scratch:
a causal byte-level Transformer with a deterministic UTF-8 byte tokenizer (256 byte values plus one BOS token).
It does not download, wrap, or reuse pretrained model weights.

## State and boundaries

- Architecture and tokenizer: implemented in `alpha/neural_core.py`.
- Initialization: random initialization from the ALPHA architecture.
- Training: accepts an explicit local UTF-8 corpus and writes an ALPHA-identified checkpoint.
- Checkpoint loading: validates the ALPHA model ID, format, configuration and state-dict shape.
- Generation: runs only from loaded ALPHA weights; there is no provider fallback.
- Evaluation: reports held-out next-byte cross-entropy and perplexity when given a separate evaluation corpus.
- Pretrained weights: none.
- Useful language capability: not established. A smoke-trained toy corpus only verifies the training pipeline, not useful general intelligence.
- Runtime integration: not enabled in the desktop assistant or API yet. The symbolic core remains the default until neural evaluation and resource tests pass.

## Optional training environment

Install `requirements-neural-train.txt` in a separate development environment. Do not add PyTorch to the minimal ISO package set. On low-memory hardware, use the symbolic runtime; training even this small Transformer may be impractical on a 3 GB machine.

## Smoke test

Run from the repository root:

```sh
PYTHONPATH=alpha-layer/config/includes.chroot/usr/lib/alpha/agent python3 -m unittest ci/test-alpha-neural-core.py -v
```

The PyTorch-specific tests skip when the optional dependency is absent. A skipped test is not evidence that training or inference passed.
