# ALPHA Experimental TTS Provider Adapters

Status: isolated adapter layer implemented; provider packages, weights, inference hardware, playback, and perceptual quality have not been validated.

## Providers

- `PiperTTSProvider`: Piper 1.9+ Python API (`piper_tts.PiperVoice`), local ONNX voice file, sentence streaming, PCM16 chunks.
- `VoxCPM2TTSProvider`: VoxCPM2 Python API (`voxcpm.VoxCPM`), local model directory, `generate_streaming`, float waveform conversion to PCM16.

Both implement the provider-neutral `TTSProvider` contract. Metadata duration remains unknown until a downstream consumer counts emitted PCM frames. Chunk sequence and final marker are validated by the shared stream validator.

## Isolation and safety

- Provider imports are lazy; importing this module does not import PyTorch, ONNX Runtime, Piper, or VoxCPM.
- Model loading requires an existing local asset path. These adapters do not download weights or access the network.
- Adapters do not access microphone/audio devices, open playback, call Guardian, or start at application boot.
- The host remains responsible for authorization, cancellation, bounded execution, audio routing, and Guardian revocation.
- VoxCPM2 output is accepted only as finite mono floating-point samples in [-1, 1]. Piper output must be mono/stereo PCM16 with stable format metadata.
- PCM chunks are split at sample boundaries to remain within the 256 KiB contract limit.
- No voice cloning/reference-audio input is wired. ALPHA's voice identity profile remains provider-neutral.

## Licensing and runtime constraints

Piper engine is GPL-3.0; each voice model has its own license and must be reviewed separately before bundling or redistribution. VoxCPM2 code and weights are published under Apache-2.0; upstream installation currently documents Python 3.10–3.12, PyTorch 2.5+, and CUDA 12+ for the standard setup. This repository adds no provider dependency to the base ALPHA environment.

## Validation boundary

Automated tests use fake provider objects and validate conversion, ordering, final markers, chunk bounds, malformed output rejection, and local-path gates. They do not prove either engine imports, loads weights, synthesizes speech, runs offline, meets latency/RAM/VRAM targets, or sounds like ALPHA. Those claims require separate provider environments and benchmark artifacts from the fixed es-MX corpus.
