# ALPHA Audio Session Clock and Interruption Contract

Status: deterministic in-process policy component; no OS audio integration.

## Purpose
Keep speech visemes synchronized to a monotonic timeline and ensure an audio
session stops producing expression output after clock failure or capability
revocation.

## Session lifecycle
`created -> active <-> paused -> completed`; `stopped` and `failed` are
terminal. A new audio session ID is required after a terminal state.

## Clock mapping
At start or resume, the adapter records a pair of media and monotonic anchors.
For each sample:

`expected_monotonic = anchor_monotonic + (media_time - anchor_media)`

`drift = observed_monotonic - expected_monotonic`

The sample is accepted only when its media and monotonic timestamps are
non-negative, ordered, fresh, and the absolute drift is within the configured
threshold (default 45 ms). A pause/resume establishes a new anchor so paused
wall time does not count as media playback.

## Fail-closed interruptions
Device loss, permission revocation, Guardian revocation, renderer unavailability,
stale samples, backwards timestamps, and excessive drift fail the session and
invoke the cancellation callback at most once. The callback is the integration
point for cancelling viseme plans; this component does not itself access audio
devices or mutate the expression runtime.

## Limits
A host adapter must supply trustworthy monotonic timestamps and authenticated
Guardian/device events. This code does not detect physical device loss, request
permissions, start recording/playback, perform wake-word detection, or prove
real audio/animation synchronization. Those require platform integration and
end-to-end tests.
