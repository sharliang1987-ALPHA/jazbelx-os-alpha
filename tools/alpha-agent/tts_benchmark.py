"""Offline analyzer for ALPHA TTS benchmark runs.

The tool does not load models or synthesize audio. It validates measurement
records and WAV artifacts produced by separately executed provider adapters.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import wave
from pathlib import Path
from typing import Any


class BenchmarkError(ValueError):
    """Raised when a benchmark record or audio artifact is invalid."""


def _positive_number(value: Any, field: str, *, allow_zero: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BenchmarkError(f"{field} must be numeric")
    if not math.isfinite(value) or value < 0 or (value == 0 and not allow_zero):
        raise BenchmarkError(f"{field} must be finite and positive")
    return float(value)


def inspect_wav(path: Path) -> dict[str, Any]:
    try:
        with wave.open(str(path), "rb") as wav:
            channels = wav.getnchannels()
            sample_width = wav.getsampwidth()
            sample_rate = wav.getframerate()
            frames = wav.getnframes()
            compression = wav.getcomptype()
            if compression != "NONE" or channels not in (1, 2) or sample_width not in (2, 4):
                raise BenchmarkError("WAV must be uncompressed PCM, mono/stereo, 16/32-bit")
            if not 8000 <= sample_rate <= 192000 or frames <= 0:
                raise BenchmarkError("WAV sample rate or frame count is outside supported bounds")
            duration = frames / sample_rate
            raw = wav.readframes(frames)
    except (OSError, EOFError, wave.Error) as exc:
        raise BenchmarkError(f"cannot read WAV artifact {path}: {exc}") from exc

    peak = 0.0
    clipped = 0
    if sample_width == 2:
        import array
        samples = array.array("h")
        samples.frombytes(raw)
        if samples.itemsize != 2:
            raise BenchmarkError("platform does not provide 16-bit signed samples")
        limit = 32767
        peak = max((abs(int(sample)) for sample in samples), default=0) / limit
        clipped = sum(1 for sample in samples if abs(int(sample)) >= limit)
    else:
        import array
        samples = array.array("i")
        samples.frombytes(raw)
        if samples.itemsize != 4:
            raise BenchmarkError("platform does not provide 32-bit signed samples")
        limit = 2147483647
        peak = max((abs(int(sample)) for sample in samples), default=0) / limit
        clipped = sum(1 for sample in samples if abs(int(sample)) >= limit)

    return {
        "duration_ms": round(duration * 1000, 3),
        "sample_rate_hz": sample_rate,
        "channels": channels,
        "sample_width_bytes": sample_width,
        "peak_normalized": round(peak, 6),
        "clipped_samples": clipped,
    }


def analyze_run(payload: dict[str, Any], base_dir: Path) -> dict[str, Any]:
    if not isinstance(payload, dict) or set(payload) != {"schema_version", "provider_id", "model_id", "device", "offline", "measurements"}:
        raise BenchmarkError("run must contain exactly the documented top-level fields")
    if payload["schema_version"] != 1:
        raise BenchmarkError("unsupported benchmark schema_version")
    for field in ("provider_id", "model_id", "device"):
        if not isinstance(payload[field], str) or not payload[field].strip() or len(payload[field]) > 128:
            raise BenchmarkError(f"{field} must be a non-empty string up to 128 characters")
    if type(payload["offline"]) is not bool:
        raise BenchmarkError("offline must be boolean")
    rows = payload["measurements"]
    if not isinstance(rows, list) or not rows:
        raise BenchmarkError("measurements must be a non-empty list")

    results = []
    seen = set()
    for row in rows:
        required = {"utterance_id", "audio_file", "first_chunk_ms", "synthesis_ms", "peak_ram_mb", "peak_vram_mb"}
        if not isinstance(row, dict) or set(row) != required:
            raise BenchmarkError("each measurement must contain exactly the documented fields")
        uid = row["utterance_id"]
        if not isinstance(uid, str) or not uid or uid in seen:
            raise BenchmarkError("utterance_id must be unique and non-empty")
        seen.add(uid)
        audio_file = row["audio_file"]
        if not isinstance(audio_file, str) or not audio_file or Path(audio_file).is_absolute() or ".." in Path(audio_file).parts:
            raise BenchmarkError("audio_file must be a safe relative path")
        first = _positive_number(row["first_chunk_ms"], "first_chunk_ms", allow_zero=True)
        synthesis = _positive_number(row["synthesis_ms"], "synthesis_ms")
        ram = _positive_number(row["peak_ram_mb"], "peak_ram_mb")
        vram = _positive_number(row["peak_vram_mb"], "peak_vram_mb", allow_zero=True)
        artifact = (base_dir / audio_file).resolve()
        if not artifact.is_relative_to(base_dir.resolve()):
            raise BenchmarkError("audio_file escapes benchmark directory")
        audio = inspect_wav(artifact)
        rtf = (synthesis / 1000) / (audio["duration_ms"] / 1000)
        results.append({
            "utterance_id": uid,
            **audio,
            "first_chunk_ms": round(first, 3),
            "synthesis_ms": round(synthesis, 3),
            "real_time_factor": round(rtf, 4),
            "peak_ram_mb": round(ram, 2),
            "peak_vram_mb": round(vram, 2),
        })

    latencies = [item["first_chunk_ms"] for item in results]
    rtfs = [item["real_time_factor"] for item in results]
    return {
        "schema_version": 1,
        "provider_id": payload["provider_id"],
        "model_id": payload["model_id"],
        "device": payload["device"],
        "offline": payload["offline"],
        "sample_count": len(results),
        "summary": {
            "median_first_chunk_ms": round(statistics.median(latencies), 3),
            "max_first_chunk_ms": round(max(latencies), 3),
            "median_real_time_factor": round(statistics.median(rtfs), 4),
            "max_peak_ram_mb": round(max(item["peak_ram_mb"] for item in results), 2),
            "max_peak_vram_mb": round(max(item["peak_vram_mb"] for item in results), 2),
            "clipped_samples": sum(item["clipped_samples"] for item in results),
        },
        "measurements": results,
        "perceptual_review": {
            "status": "required",
            "dimensions": ["naturalness", "warmth", "es-MX pronunciation", "prosody", "voice consistency"],
            "note": "No objective metric in this report substitutes for blind human listening.",
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_json", type=Path, help="measurement manifest JSON")
    parser.add_argument("--output", type=Path, help="write report JSON (default: stdout)")
    args = parser.parse_args()
    try:
        payload = json.loads(args.run_json.read_text(encoding="utf-8"))
        report = analyze_run(payload, args.run_json.parent)
    except (OSError, json.JSONDecodeError, BenchmarkError) as exc:
        parser.error(str(exc))
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
