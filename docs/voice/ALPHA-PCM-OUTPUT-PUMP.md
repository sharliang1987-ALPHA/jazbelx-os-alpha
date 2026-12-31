# ALPHA PCM output pump — V0.1

## Scope
AudioOutputPump is a provider-neutral playback boundary between an authorized VoiceSynthesisSession and a platform PCM sink. It does not discover devices, open ALSA/PulseAudio/PipeWire, or claim to play through physical speakers.

## Format
V0.1 accepts raw signed 16-bit little-endian PCM, mono or stereo, at 8–48 kHz. The host must configure this format to match the actual provider output; no resampling or channel conversion is performed. Every chunk must end on a complete PCM frame (2 bytes per channel).

## Authorization and bounds
The host supplies authorize_output(session_id), which must obtain a fresh trusted Guardian decision. It is called before each chunk and again before drain. Output is bounded by a configurable total byte budget (128 MiB default). Session identity, chunk sequence and PCM frame alignment are checked before writes.

## Cancellation
stop() signals cancellation and calls sink.abort() without acquiring the playback loop's lock. A concrete sink must implement abort() as a thread-safe operation that unblocks any active write or drain. This property is a required backend contract, not proven by the fake sink beyond the test harness.

## Integration
The desktop/audio host must construct a real platform sink, supply a trusted Guardian authorization callback, and pass the VoiceSynthesisSession to play(). This pump is single-use. A fresh instance is required for each playback session. Audio output is not yet installed into the desktop package or connected to a physical audio device.

## Tests and limitations
Unit tests use an in-memory fake sink and fake session. They cover format alignment, identity, sequence, byte limits, authorization denial, normal drain, and stop while a fake sink write is blocked. They do not verify sound hardware, latency, underruns, device enumeration, resampling, or real-time scheduling.
