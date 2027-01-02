"""Strict, dependency-free model manifest and artifact integrity contract.

This module validates metadata and hashes only. It does not load tensors or run a model.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Mapping

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_ALLOWED_DTYPES = {"f16", "f32", "bf16", "i8", "u8", "i16", "i32", "i64"}


class ModelManifestError(ValueError):
    """Raised when a model manifest or its artifacts are invalid."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ModelManifestError(message)


def validate_manifest(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return a normalized copy of a strict Neural Core v1 manifest."""
    _require(isinstance(data, Mapping), "manifest must be an object")
    required = {
        "schema_version", "model_id", "architecture", "architecture_version",
        "tokenizer_id", "tokenizer_version", "weight_format",
        "weight_format_version", "tensor_inventory", "context_length",
        "parameter_count", "quantization", "runtime_features", "files",
    }
    _require(set(data) == required, "manifest fields do not match the v1 contract")
    _require(data["schema_version"] == "alpha.model-manifest.v1", "unsupported manifest schema")

    for key in ("model_id", "architecture", "architecture_version", "tokenizer_id",
                "tokenizer_version", "weight_format", "weight_format_version", "quantization"):
        value = data[key]
        _require(isinstance(value, str) and bool(_ID.fullmatch(value)),
                 f"{key} must be a valid non-empty identifier")

    for key in ("context_length", "parameter_count"):
        value = data[key]
        _require(type(value) is int and value > 0, f"{key} must be a positive integer")

    features = data["runtime_features"]
    _require(isinstance(features, list) and all(
        isinstance(item, str) and bool(_ID.fullmatch(item)) for item in features
    ), "runtime_features must be a list of identifiers")
    _require(len(features) == len(set(features)), "runtime_features must not contain duplicates")

    tensors = data["tensor_inventory"]
    _require(isinstance(tensors, list) and tensors, "tensor_inventory must be a non-empty list")
    seen = set()
    for tensor in tensors:
        _require(isinstance(tensor, Mapping) and set(tensor) == {"name", "shape", "dtype"},
                 "each tensor must contain exactly name, shape, and dtype")
        name, shape, dtype = tensor["name"], tensor["shape"], tensor["dtype"]
        _require(isinstance(name, str) and name and len(name) <= 256, "invalid tensor name")
        _require(name not in seen, "duplicate tensor name")
        seen.add(name)
        _require(isinstance(shape, list) and shape and all(
            type(dim) is int and dim > 0 for dim in shape
        ), f"invalid shape for tensor {name}")
        _require(dtype in _ALLOWED_DTYPES, f"unsupported dtype for tensor {name}")

    files = data["files"]
    _require(isinstance(files, Mapping) and files, "files must be a non-empty object")
    normalized_files = {}
    for relative, digest in files.items():
        _require(isinstance(relative, str) and relative and not relative.startswith("/")
                 and "\\" not in relative, "artifact paths must be relative POSIX paths")
        parts = relative.split("/")
        _require(all(part not in {"", ".", ".."} for part in parts),
                 "artifact path contains an unsafe component")
        _require(isinstance(digest, str) and bool(_SHA256.fullmatch(digest)),
                 f"invalid SHA-256 for artifact {relative}")
        normalized_files[relative] = digest

    return {
        **dict(data),
        "tensor_inventory": [dict(item) for item in tensors],
        "runtime_features": list(features),
        "files": normalized_files,
    }


def verify_artifacts(manifest: Mapping[str, Any], model_dir: str | Path) -> dict[str, str]:
    """Verify declared SHA-256 hashes without following symlinks outside model_dir."""
    normalized = validate_manifest(manifest)
    root = Path(model_dir).resolve(strict=True)
    verified: dict[str, str] = {}
    for relative, expected in normalized["files"].items():
        candidate = root.joinpath(*relative.split("/"))
        try:
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(root)
        except (OSError, ValueError) as exc:
            raise ModelManifestError(f"artifact path is missing or escapes model directory: {relative}") from exc
        _require(resolved.is_file(), f"artifact is not a regular file: {relative}")
        digest = hashlib.sha256()
        with resolved.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        actual = digest.hexdigest()
        _require(actual == expected, f"SHA-256 mismatch for artifact: {relative}")
        verified[relative] = actual
    return verified
