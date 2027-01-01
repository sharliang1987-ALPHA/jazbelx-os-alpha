# ALPHA Local ASR Adapter — V0.1

## Candidate selection

The first Spanish streaming candidate is `csukuangfj/sherpa-onnx-streaming-zipformer-es-kroko-2025-08-06`, consumed through the Apache-2.0 sherpa-onnx runtime. The model repository contains the four online-transducer assets: `encoder.onnx`, `decoder.onnx`, `joiner.onnx`, and `tokens.txt` (approximately 156 MB in the Hugging Face repository view).

The model's upstream Kroko project identifies community models as CC-BY-SA and commercial/OEM models as separately licensed. The sherpa-onnx engine is Apache-2.0; model weights have independent terms. Before redistribution, preserve attribution and evaluate the CC-BY-SA share-alike conditions. The model is not bundled in the ALPHA image and must be installed as an optional external asset.

## Adapter

`alpha_sherpa_streaming_asr.py` provides a lazy Python adapter around `OnlineRecognizer.from_transducer`. It:
- loads only the four configured model files and the optional sherpa-onnx runtime;
- defaults to CPU inference with a bounded thread count;
- accepts only authenticated mono PCM16LE frames at 16 kHz;
- rejects oversized frames, sequence rollback, and Guardian session/generation changes;
- emits changed partial transcript updates and explicit final utterance updates;
- resets its stream at utterance boundaries and on explicit reset/revocation;
- keeps no transcript persistence or audio-file recording.

The adapter uses a 30-second maximum utterance and 200 ms maximum individual frame by default. These are protective engineering limits, not a claim of measured performance.

## Locale and model caveats

The profile requests `es-MX` for ALPHA's interaction locale while the candidate model is a general Spanish (`es`) model. There is no verified claim of Mexican-accent specialization. Real-world evaluation must include Mexican Spanish, local names, numbers, colloquialisms, background noise, microphone distance, and conversational turn-taking. Compare word error rate (WER), real-time factor (RTF), partial-result latency, CPU, and peak RSS on target hardware.

## Integration status

This is an adapter and test contract, not an operational ASR service. It is not yet connected to `GuardianPCMWorker`, the energy VAD, the desktop app, or a systemd unit. The CI tests use a fake sherpa recognizer and validate lifecycle and input contracts; they do not load model weights or prove transcription quality. Do not claim live microphone transcription until the full Guardian-authorized pipeline and a physical microphone test pass.
