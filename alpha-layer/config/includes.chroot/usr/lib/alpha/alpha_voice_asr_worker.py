"""Isolated ALPHA streaming ASR worker entry point.

This process never opens a microphone device. It consumes Guardian-authenticated
PCM from the desktop broker and reads current Guardian authority through the
read-only snapshot query socket. Transcript output is ephemeral JSONL on stdout.
"""
from __future__ import annotations

import argparse
import grp
import json
import os
import sys
import time
from pathlib import Path

from alpha_energy_vad import AlphaEnergyVAD
from alpha_guardian_pcm_input_runtime import AlphaGuardianPCMInputRuntime
from alpha_sherpa_streaming_asr import SherpaOnnxStreamingASR
from alpha_voice_input_pipeline import AlphaVoiceInputPipeline
from guardian_snapshot_query_ipc import GuardianSnapshotUnixQueryClient
from guardian_voice_gate import GuardianVoiceGate


class AlphaASRWorkerError(RuntimeError):
    pass


def validate_worker_identity(*, expected_uid: int, transport_gid: int) -> None:
    if type(expected_uid) is not int or expected_uid < 1:
        raise ValueError("expected_uid must be a positive system UID")
    if type(transport_gid) is not int or transport_gid < 1:
        raise ValueError("transport_gid must be a positive system GID")
    if os.geteuid() != expected_uid:
        raise AlphaASRWorkerError("ASR worker is not running under the alpha-voice UID")
    if transport_gid not in set(os.getgroups()):
        raise AlphaASRWorkerError("ASR worker lacks the alpha-voice-transport supplementary group")
    try:
        forbidden = {grp.getgrnam("audio").gr_gid, grp.getgrnam("alpha-guardian").gr_gid}
    except KeyError as exc:
        raise AlphaASRWorkerError("required isolation groups cannot be resolved") from exc
    if forbidden.intersection(os.getgroups()) or os.getegid() in forbidden:
        raise AlphaASRWorkerError("ASR worker has a forbidden audio or Guardian group")


def load_profile(path: str | Path) -> dict:
    profile_path = Path(path)
    if not profile_path.is_absolute() or not profile_path.is_file():
        raise AlphaASRWorkerError("ASR profile must be an existing absolute file")
    try:
        profile = json.loads(profile_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AlphaASRWorkerError("ASR profile is unreadable or invalid JSON") from exc
    if not isinstance(profile, dict) or profile.get("profile_id") != "alpha-asr-es-mx-streaming-v0.1":
        raise AlphaASRWorkerError("unsupported ALPHA ASR profile")
    runtime, model, limits = profile.get("runtime"), profile.get("model"), profile.get("limits")
    if not all(isinstance(value, dict) for value in (runtime, model, limits)):
        raise AlphaASRWorkerError("ASR profile sections are incomplete")
    if (runtime.get("engine") != "sherpa-onnx"
            or runtime.get("api") != "OnlineRecognizer.from_transducer"
            or runtime.get("sample_rate_hz") != 16000
            or runtime.get("channels") != 1
            or runtime.get("provider") not in ("cpu", "cuda", "coreml")
            or type(runtime.get("num_threads")) is not int
            or not 1 <= runtime["num_threads"] <= 64):
        raise AlphaASRWorkerError("ASR runtime profile is unsupported")
    if model.get("distribution") != "optional-download-not-bundled":
        raise AlphaASRWorkerError("ASR model distribution policy is unsupported")
    if limits.get("transcript_persistence") is not False:
        raise AlphaASRWorkerError("transcript persistence must remain disabled")
    return profile


def build_worker(*, pcm_socket: str, snapshot_socket: str, broker_uid: int,
                 desktop_uid: int, worker_uid: int, transport_gid: int,
                 session_id: str, generation: int, model_dir: str,
                 profile_path: str = "/etc/alpha/alpha-asr-profile.json",
                 clock_ms=None, asr_factory=None, transcript_sink=None):
    validate_worker_identity(expected_uid=worker_uid, transport_gid=transport_gid)
    if not isinstance(session_id, str) or not session_id or type(generation) is not int or generation < 1:
        raise ValueError("a bound Guardian session and positive generation are required")
    profile = load_profile(profile_path)
    runtime = profile["runtime"]
    model_path = Path(model_dir)
    if not model_path.is_absolute():
        raise AlphaASRWorkerError("ASR model directory must be absolute")
    now = clock_ms or (lambda: time.monotonic_ns() // 1_000_000)
    snapshot_provider = GuardianSnapshotUnixQueryClient(
        snapshot_socket, expected_peer_uid=desktop_uid, clock_ms=now,
        max_age_ms=500, timeout_seconds=0.25)
    gate = GuardianVoiceGate(clock_ms=now, max_snapshot_age_ms=500)
    factory = asr_factory or SherpaOnnxStreamingASR
    asr = factory(
        model_path, provider=runtime["provider"], num_threads=runtime["num_threads"],
        max_utterance_ms=profile["limits"].get("max_utterance_ms", 30000),
        max_frame_ms=profile["limits"].get("max_frame_ms", 200))
    sink = transcript_sink or _write_transcript
    pipeline = AlphaVoiceInputPipeline(
        asr,
        vad=AlphaEnergyVAD(),
        on_transcript=sink,
    )
    return AlphaGuardianPCMInputRuntime(
        socket_path=pcm_socket, expected_broker_uid=broker_uid,
        session_id=session_id, generation=generation,
        snapshot_provider=snapshot_provider, gate=gate, pipeline=pipeline,
        clock_ms=now, max_age_ms=500, read_timeout_seconds=0.25)


def _write_transcript(update):
    record = {
        "type": "alpha.transcript",
        "session_id": update.session_id,
        "generation": update.generation,
        "text": update.text,
        "final": update.is_final,
        "audio_duration_ms": update.audio_duration_ms,
    }
    sys.stdout.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="ALPHA isolated Guardian-gated streaming ASR worker")
    parser.add_argument("--pcm-socket", required=True)
    parser.add_argument("--snapshot-socket", required=True)
    parser.add_argument("--broker-uid", required=True, type=int)
    parser.add_argument("--desktop-uid", required=True, type=int)
    parser.add_argument("--worker-uid", required=True, type=int)
    parser.add_argument("--transport-gid", required=True, type=int)
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--generation", required=True, type=int)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--profile", default="/etc/alpha/alpha-asr-profile.json")
    args = parser.parse_args(argv)
    worker = None
    try:
        worker = build_worker(
            pcm_socket=args.pcm_socket, snapshot_socket=args.snapshot_socket,
            broker_uid=args.broker_uid, desktop_uid=args.desktop_uid,
            worker_uid=args.worker_uid, transport_gid=args.transport_gid,
            session_id=args.session_id, generation=args.generation,
            model_dir=args.model_dir, profile_path=args.profile)
        worker.run()
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        sys.stderr.write("ALPHA ASR worker stopped safely: " + str(exc) + "\n")
        return 1
    finally:
        if worker is not None:
            worker.close()


if __name__ == "__main__":
    raise SystemExit(main())
