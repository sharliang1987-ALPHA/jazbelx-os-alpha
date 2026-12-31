# ALPHA Guardian Voice Capability Aggregator

## Purpose

`GuardianVoiceCapabilityAggregator` composes the existing
`GuardianVoiceSnapshot` contract from two distinct inputs:

1. `GuardianVoiceAuthorityState`: policy facts supplied by the authenticated
   Guardian service, including user consent and OS permission decisions.
2. `PipeWireCapabilityState`: read-only device availability observations from
   `PipeWireCapabilityProbe`.

## Security boundary

This component is a deterministic mapper, not an authority. It does not obtain
consent, request OS permissions, authenticate a process, inspect hardware, or
publish snapshots. Its caller MUST construct the authority state only from a
trusted Guardian source. The existing authenticated Unix socket and snapshot
store remain responsible for transport peer verification, anti-replay checks,
and freshness. The existing `GuardianVoiceGate` remains the final policy
decision point.

PipeWire discovery affects only `microphone_available` and
`speaker_available`. It never sets permission or consent fields. Missing,
untrusted, malformed, or inconsistent inputs raise an error; callers must not
publish a replacement snapshot on that basis.

## Not yet implemented

There is still no verified production Guardian authority provider in this
repository that obtains user consent and effective microphone, speaker, and
renderer permissions. Therefore this aggregator is not a production producer
and must not be wired into desktop startup or used to mark voice I/O ready.

## Tests

Run:

```sh
python -m unittest discover -s tests -p 'test_guardian_voice_capability_aggregator.py' -v
```
