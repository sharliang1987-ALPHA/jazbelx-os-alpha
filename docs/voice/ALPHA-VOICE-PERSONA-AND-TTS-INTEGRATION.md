# ALPHA Voice Persona and TTS Integration Contract

Status: voice direction and provider-neutral profile defined; no TTS engine is integrated yet.

## Product objective

ALPHA must sound warm and close, with a natural adult feminine presentation in Mexican Spanish. The voice should communicate calm intelligence, confidence, attentiveness, and respectful familiarity. It must not sound like a call-center prompt, a navigation system, a child, or an exaggerated character performance.

The machine-readable baseline is `config/alpha-voice-profile.json`.

## Vocal direction

- Locale: Mexican Spanish (`es-MX`), broadly intelligible and without forced regional caricature.
- Register: medium feminine register; natural rather than artificially high.
- Timbre: warm and velvety, with subtle breathiness and controlled sibilance.
- Articulation: clear, relaxed consonants and natural vowel length.
- Rate: moderate conversational pace; slower for complex technical explanations and safety warnings.
- Prosody: phrase-level pitch variation and semantic pauses; no fixed robotic cadence.
- Emotion: contextual and restrained. Greetings can be warm; explanations measured; warnings calm and unambiguous; empathy soft but not theatrical.
- Default delivery must not whisper, flirt, sing-song, or overuse end-of-sentence rises.

## Runtime behavior

The speech pipeline must separate:
1. Text normalization and pronunciation preparation.
2. Voice synthesis (TTS provider adapter).
3. Audio output stream and session clock.
4. Viseme and body-motion synchronization.
5. Guardian authorization and immediate cancellation.

A provider adapter must return audio metadata including sample rate, channel count, duration, codec/container, and a stable request/session identifier. The host must reject malformed or oversized output before playback.

## Candidate evaluation

Do not bind the profile to a specific model until candidates have been tested with the same Spanish evaluation script. Score:
- naturalness and prosody in Mexican Spanish;
- warmth and perceived conversational closeness;
- pronunciation of names, technical vocabulary, and numbers;
- latency to first audio and real-time factor;
- streaming/chunk support and interruption latency;
- voice consistency across long sessions;
- CPU/GPU/RAM/VRAM requirements;
- license, model-weight terms, redistribution, and offline deployment rights.

A model that sounds warm but cannot be interrupted safely or run within the target hardware envelope is not acceptable.

## Acceptance tests

1. The same short greeting should sound conversational, not like a recorded announcement.
2. Technical instructions must remain precise and intelligible without becoming cold.
3. A warning must sound calm and direct, not alarmist.
4. A long response must preserve timbre and speaking rate without audible drift.
5. Guardian revocation must stop output promptly and invalidate the session.
6. Device availability alone must never start microphone capture.
7. The configured voice profile must not contain a real person's identity or claim to clone one.

## Current limitations

This profile is descriptive configuration, not an audio model or voice sample. No TTS backend, microphone capture, speaker playback, streaming synthesis, or perceptual listening test is implemented by this change. The provider and voice ID intentionally remain unset.
