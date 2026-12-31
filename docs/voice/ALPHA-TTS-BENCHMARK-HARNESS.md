# ALPHA TTS Benchmark Harness

Status: analyzer, tests, and fixed es-MX corpus implemented. No model adapter has been installed or benchmarked.

## Scope

The harness analyzes WAV files and measurements produced by an external provider runner. It does not download weights, invoke a TTS model, access audio devices, or synthesize speech.

## Fixed corpus

Use `tools/alpha-agent/tts-benchmark-corpus-es-MX.json` unchanged across candidate runs. Preserve utterance IDs and text so measurements remain comparable. The corpus is evaluation text, not model training data.

## Measurement manifest

Each run JSON contains exactly:

- `schema_version`: integer 1.
- `provider_id`, `model_id`, `device`: bounded identifying strings.
- `offline`: boolean indicating whether inference completed without network access.
- `measurements`: one record per corpus utterance, containing `utterance_id`, relative `audio_file`, `first_chunk_ms`, `synthesis_ms`, `peak_ram_mb`, and `peak_vram_mb`.

Audio paths must remain inside the run directory. WAV artifacts must be uncompressed PCM, mono/stereo, 16/32-bit, and 8–192 kHz.

## Run

From the repository root:

```bash
PYTHONPATH=tools/alpha-agent python tools/alpha-agent/tts_benchmark.py path/to/run.json --output path/to/report.json
```

The report includes per-utterance duration, sample format, normalized peak, clipped sample count, latency, synthesis time, real-time factor, and memory observations, plus aggregate medians/maxima.

## Measurement protocol

1. Use the same machine, OS image, power mode, and thermal conditions for each candidate.
2. Record cold-start and warm-run results separately; do not mix them in one run.
3. Measure first-chunk latency from request submission to first decodable audio chunk.
4. Measure synthesis wall time through the final chunk; record peak process RAM and accelerator VRAM from the operating system/runtime.
5. Save the exact WAV output for every utterance. Do not normalize or post-process it before analysis.
6. Repeat at least three times per candidate and report each run separately.
7. Perform blinded human listening for naturalness, warmth, Mexican Spanish pronunciation, prosody, and consistency. Numeric metrics cannot score these reliably.

## Candidate constraints known before testing

- Piper's current Open Home Foundation engine repository is GPL-3.0; it lists `es_MX` voices, and each voice's model card/license must be checked individually. The engine license must be assessed separately from each voice license before bundling or redistribution. <https://github.com/OHF-Voice/piper1-gpl> <https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/VOICES.md>
- Kokoro has Spanish voices, but its documented Spanish inventory does not establish a Mexican Spanish voice. Its upstream model card lists Apache-2.0 weights. <https://huggingface.co/hexgrad/Kokoro-82M>
- VoxCPM2 lists Spanish among 30 languages and publishes code/weights under Apache-2.0. Its upstream quick start requires Python 3.10–3.12, PyTorch 2.5+, and CUDA 12+; the upstream table reports a 2B model and roughly 8 GB VRAM on RTX 4090. <https://github.com/OpenBMB/VoxCPM>
- XTTS-v2 supports Spanish and streaming, but its model is under Coqui Public Model License, which restricts commercial use. Exclude it from any commercial product path unless licensing terms are independently resolved. <https://huggingface.co/coqui/XTTS-v2>

These are candidate facts, not benchmark results or endorsements. Confirm upstream version and model-card terms again before packaging or redistribution.
