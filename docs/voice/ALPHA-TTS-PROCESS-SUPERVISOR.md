# ALPHA TTS Process Supervisor — V0.1

## Scope
One synthesis request runs in one child process. The host selects only configured provider IDs and trusted absolute model paths. A fixed worker entry point is launched with a private Unix socketpair; no shell is used and no client field can choose an executable or filesystem path.

## Process controls
The worker starts in a new process session. The host applies POSIX resource ceilings for CPU time, address space, file size, process count and open descriptors. Wall-clock deadline is enforced by the host. Cancellation and `revoke()` terminate the worker process group (TERM, then KILL after a short grace period). Output is checked for request ID, sequence continuity, frame validity and final marker.

## Provider lifecycle
Piper and VoxCPM2 load only inside the child process. A fresh process is launched per synthesis request, so model load cost is paid per request. Audio is streamed as bounded PCM chunks. The worker has no playback or microphone access.

## Security boundary and limitations
This is process separation plus POSIX resource limits, not a complete security sandbox. It does not yet apply bubblewrap namespaces, network isolation, seccomp, cgroups, or Guardian transport authentication. The `revoke()` method is a synchronous hook for trusted Guardian integration; it is not connected to Guardian events yet. Model and worker paths must come from trusted system configuration, never conversational input.

## Validation
Tests use a temporary fake worker to validate real subprocess startup, socketpair streaming, allowlist rejection, model-path validation and request limits. They do not load Piper/VoxCPM2 weights or validate synthesis quality.
