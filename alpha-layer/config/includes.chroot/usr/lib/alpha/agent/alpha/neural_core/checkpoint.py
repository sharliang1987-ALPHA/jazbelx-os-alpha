"""Safe inference-weight extraction from integrity-checked ALPHA training checkpoints."""
from __future__ import annotations

import hashlib
import hmac
import json
import math
from pathlib import Path
from typing import Mapping, Sequence

from .tensor import Tensor


class CheckpointLoadError(ValueError):
    """Raised when a training checkpoint cannot safely provide inference weights."""


def _canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def load_inference_weights(
    path: str | Path,
    expected_shapes: Mapping[str, Sequence[int]],
    *,
    corpus_fingerprint: str | None = None,
) -> dict[str, Tensor]:
    """Load named tensors after verifying checkpoint digest and exact model inventory.

    The caller supplies the architecture's expected parameter names and shapes.
    Optimizer state is deliberately ignored; this function never executes model code.
    """
    if not isinstance(expected_shapes, Mapping) or not expected_shapes:
        raise CheckpointLoadError("expected_shapes must be a non-empty mapping")
    normalized_shapes: dict[str, tuple[int, ...]] = {}
    for name, shape in expected_shapes.items():
        if not isinstance(name, str) or not name:
            raise CheckpointLoadError("expected parameter names must be non-empty strings")
        try:
            dims = tuple(shape)
        except TypeError as exc:
            raise CheckpointLoadError(f"invalid expected shape for {name}") from exc
        if not dims or any(type(dim) is not int or dim <= 0 for dim in dims):
            raise CheckpointLoadError(f"invalid expected shape for {name}")
        normalized_shapes[name] = dims

    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CheckpointLoadError("checkpoint cannot be read as valid JSON") from exc
    if not isinstance(document, dict) or document.get("schema") != "alpha.training-checkpoint.v1":
        raise CheckpointLoadError("unsupported checkpoint schema")
    digest = document.get("sha256")
    payload = {key: value for key, value in document.items() if key != "sha256"}
    try:
        actual_digest = hashlib.sha256(_canonical_json(payload)).hexdigest()
    except (TypeError, ValueError) as exc:
        raise CheckpointLoadError("checkpoint contains non-canonical JSON values") from exc
    if not isinstance(digest, str) or not hmac.compare_digest(actual_digest, digest):
        raise CheckpointLoadError("checkpoint integrity hash mismatch")
    fingerprint = payload.get("corpus_fingerprint")
    if not isinstance(fingerprint, str) or not fingerprint:
        raise CheckpointLoadError("checkpoint corpus fingerprint is missing")
    if corpus_fingerprint is not None and fingerprint != corpus_fingerprint:
        raise CheckpointLoadError("checkpoint corpus fingerprint does not match")

    stored = payload.get("parameters")
    if not isinstance(stored, list) or len(stored) != len(normalized_shapes):
        raise CheckpointLoadError("checkpoint parameter inventory mismatch")
    result: dict[str, Tensor] = {}
    for item in stored:
        if not isinstance(item, dict) or set(item) != {"name", "shape", "data"}:
            raise CheckpointLoadError("invalid checkpoint parameter entry")
        name = item["name"]
        if not isinstance(name, str) or name not in normalized_shapes or name in result:
            raise CheckpointLoadError("unknown or duplicate checkpoint parameter")
        shape = item["shape"]
        if not isinstance(shape, list) or tuple(shape) != normalized_shapes[name]:
            raise CheckpointLoadError(f"checkpoint shape mismatch for {name}")
        data = item["data"]
        if not isinstance(data, list):
            raise CheckpointLoadError(f"checkpoint data is invalid for {name}")
        expected_count = math.prod(normalized_shapes[name])
        if len(data) != expected_count:
            raise CheckpointLoadError(f"checkpoint data length mismatch for {name}")
        values = []
        for value in data:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise CheckpointLoadError(f"checkpoint contains non-finite data for {name}")
            values.append(float(value))
        result[name] = Tensor(normalized_shapes[name], tuple(values))
    if set(result) != set(normalized_shapes):
        raise CheckpointLoadError("checkpoint is missing expected parameters")
    return result
