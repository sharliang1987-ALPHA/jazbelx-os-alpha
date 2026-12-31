# ALPHA PipeWire capability probe — V0.1

## Purpose
`PipeWireCapabilityProbe` performs read-only discovery through the packaged `pw-dump` utility. It counts PipeWire Node objects whose `media.class` is exactly `Audio/Source` or `Audio/Sink`, returning separate microphone and speaker availability observations.

## Security boundary
This probe does not grant microphone or speaker permission, collect consent, inspect privacy settings, or publish Guardian snapshots. Node presence is only an observation that PipeWire exposes an audio endpoint. It is not proof that a physical device is connected, unmuted, usable, or authorized for ALPHA. Virtual nodes are deliberately excluded by exact media-class matching.

The Guardian authority must combine this observation with independently obtained user consent and operating-system permission state. On any probe error, the caller must mark the corresponding capability unavailable and must not reuse an older successful observation beyond the Guardian snapshot freshness window.

## Execution
The probe invokes `/usr/bin/pw-dump` with a fixed argument vector, no shell, no stdin, discarded stderr, a bounded timeout, and a bounded JSON output size. It rejects missing tools, nonzero exit status, invalid JSON, malformed root/object shapes, and oversized output.

The executable is supplied by Debian's `pipewire-bin` package, already listed in `alpha-core.list.chroot`.

## Tests and limitations
Unit tests cover node classification, missing devices, malformed output, timeouts, process failure, and size bounds. Tests use synthetic PipeWire JSON and do not prove the target user's PipeWire session is running or that physical audio hardware works. A real session test remains required.

## Integration status
This is a reusable observation adapter only. It is not a Guardian daemon, consent broker, snapshot publisher, systemd service, or production voice bootstrap.
