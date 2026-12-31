# ALPHA TTS Provider Contract

Status: provider-neutral interface and validation types implemented; no synthesis engine or playback adapter is selected.

## Purpose

Keep ALPHA's voice identity independent from a specific TTS model. A provider adapter may synthesize speech, but it must not own Guardian policy, open audio devices, capture microphone input, or start playback. The host owns authorization, output routing, cancellation, and session lifecycle.

## Implemented interface

`tools/alpha-agent/tts_contract.py` defines:

- `SynthesisRequest`: bounded text, request ID, Mexican Spanish locale, and ALPHA voice profile ID.
- `AudioFormat`: sample rate, channel count, encoding, and container validation.
- `SynthesisMetadata`: request correlation, optional duration, codec, provider ID, and audio format.
- `AudioChunk`: request correlation, monotonic sequence number, bounded non-empty bytes, and final-chunk marker.
- `TTSProvider`: provider-neutral synthesis protocol.

Chunk payloads are limited to 256 KiB. Synthesis text is limited to 20,000 characters. Supported sample rates are 8–192 kHz and output is mono or stereo.

## Streaming metadata

A provider may not know the final duration when it emits its first audio chunk. Therefore `duration_ms` accepts `None` while synthesis is in progress. The host must measure emitted PCM frames and calculate the final duration after the final chunk; it must not guess a duration or buffer the complete output solely to populate initial metadata.

The provider contract returns metadata plus an iterable of chunks. The iterable may be lazy. Providers must preserve order, use sequence numbers starting at zero, emit exactly one final chunk for successful non-empty output, and stop promptly when the host closes or cancels iteration. The host must validate these stream invariants; the dataclasses validate individual records, not the complete stream.

## Security and lifecycle boundaries

1. The host must authorize speech through Guardian before accepting output for playback.
2. Device availability is not user consent.
3. A provider adapter must not access the microphone.
4. The host must reject chunks with the wrong request ID, repeated or skipped sequence numbers, oversized payloads, or data after a final chunk.
5. Guardian revocation must cancel synthesis and playback, not merely stop UI animation.
6. Provider work must be cancellable and bounded by timeouts and memory limits.
7. No remote provider may be used unless its network and privacy policy is explicitly enabled by the user.

## Not implemented by this contract

This is a typed interface and validation layer only. It does not synthesize audio, select a model or voice, perform streaming I/O, decode audio, play sound, or prove perceptual voice quality. Those capabilities require a concrete adapter and integration tests.

## Candidate acceptance

Evaluate candidate models using the same `es-MX` script and score naturalness, warmth, pronunciation, latency to first chunk, real-time factor, interruption behavior, offline operation, resource consumption, license, redistribution rights, and long-session voice consistency. Preserve the ALPHA profile ID across providers.
