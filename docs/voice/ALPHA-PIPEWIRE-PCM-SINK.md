# ALPHA PipeWire PCM sink — V0.1

## Scope
PipeWirePCMSink adapts AudioOutputPump's PCMOutputSink port to the system's pw-cat utility. It starts one child process per sink, streams raw signed 16-bit PCM to stdin, closes stdin to drain playback, and terminates the child on abort.

## Runtime command
The adapter uses an absolute executable path and a fixed argument vector (no shell): pw-cat --playback --raw --format s16 --rate RATE --channels CHANNELS -. RATE and CHANNELS come only from validated PCMOutputFormat. Output is routed by PipeWire's default playback policy; this component does not select or enumerate physical devices.

## Security and lifecycle
Guardian authorization remains in AudioOutputPump and must be rechecked before each chunk and before drain. This sink is not an authorization service. It starts lazily on the first PCM write. Process stdout and stderr are discarded to prevent pipe backpressure. Drain and termination waits are bounded. abort() marks the sink permanently unavailable and terminates the child; a fresh sink is required for another session.

## Packaging
ALPHA OS already includes PipeWire, pipewire-pulse and WirePlumber. The live image must additionally include pipewire-bin to provide pw-cat. The Python adapter is currently in the agent source/test tree and is not yet installed or wired into the desktop application.

## Limitations
Unit tests use a fake subprocess and do not prove that pw-cat is available on the target image, that a PipeWire user session is active, that a default sink exists, or that audio reaches physical speakers. No resampling, device selection, latency measurement, or hardware test is included. The host must match the provider's actual PCM format to PCMOutputFormat before playback.
