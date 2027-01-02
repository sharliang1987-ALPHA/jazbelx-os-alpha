"""Immutable candidate records and guarded champion selection for ALPHA models."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
from typing import Mapping

from .architecture import expected_parameter_shapes, validate_architecture
from .checkpoint import load_inference_weights


class ModelRegistryError(ValueError):
    """Raised when model artifacts or registry state are invalid."""


_SCHEMA = "alpha.model-registry.v1"


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path, label: str) -> dict[str, object]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ModelRegistryError(f"{label} cannot be read as valid JSON") from exc
    if not isinstance(value, dict):
        raise ModelRegistryError(f"{label} must contain a JSON object")
    return value


class ModelRegistry:
    """Track verified model candidates and promote only comparable improvements.

    The registry references existing local artifact paths; it does not copy,
    execute, or modify model artifacts. Candidate records are content-addressed.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def _load(self) -> dict[str, object]:
        if not self.path.exists():
            return {"schema": _SCHEMA, "champion": None, "models": []}
        document = _read_json(self.path, "model registry")
        if document.get("schema") != _SCHEMA:
            raise ModelRegistryError("unsupported model registry schema")
        models = document.get("models")
        champion = document.get("champion")
        if not isinstance(models, list):
            raise ModelRegistryError("registry models must be a list")
        versions = set()
        for item in models:
            if not isinstance(item, dict) or not isinstance(item.get("version"), str):
                raise ModelRegistryError("invalid model registry record")
            if item["version"] in versions:
                raise ModelRegistryError("duplicate model registry version")
            versions.add(item["version"])
        if champion is not None and champion not in versions:
            raise ModelRegistryError("champion does not reference a registered model")
        return document

    def _write(self, document: Mapping[str, object]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        encoded = _canonical(document)
        fd, temporary = tempfile.mkstemp(
            prefix=f".{self.path.name}.", suffix=".tmp", dir=str(self.path.parent)
        )
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            try:
                directory_fd = os.open(self.path.parent, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            except OSError:
                pass
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise

    def register_candidate(
        self, *, architecture_path: str | Path, checkpoint_path: str | Path,
        corpus_fingerprint: str, validation_loss: float, epoch: int,
        parent_version: str | None = None,
    ) -> str:
        """Verify artifacts and append an immutable, content-addressed candidate."""
        if not isinstance(corpus_fingerprint, str) or len(corpus_fingerprint) != 64:
            raise ModelRegistryError("corpus_fingerprint must be a SHA-256 hex digest")
        try:
            int(corpus_fingerprint, 16)
        except ValueError as exc:
            raise ModelRegistryError("corpus_fingerprint must be hexadecimal") from exc
        if isinstance(validation_loss, bool) or not isinstance(validation_loss, (int, float)) or not math.isfinite(validation_loss) or validation_loss < 0:
            raise ModelRegistryError("validation_loss must be finite and non-negative")
        if type(epoch) is not int or epoch <= 0:
            raise ModelRegistryError("epoch must be a positive integer")
        if parent_version is not None and (not isinstance(parent_version, str) or not parent_version):
            raise ModelRegistryError("parent_version must be a non-empty string or None")

        architecture_file = Path(architecture_path).resolve()
        checkpoint_file = Path(checkpoint_path).resolve()
        architecture = validate_architecture(_read_json(architecture_file, "architecture"))
        checkpoint = _read_json(checkpoint_file, "checkpoint")
        if checkpoint.get("corpus_fingerprint") != corpus_fingerprint:
            raise ModelRegistryError("checkpoint corpus fingerprint does not match")
        if checkpoint.get("epoch") != epoch:
            raise ModelRegistryError("checkpoint epoch does not match candidate metadata")
        try:
            load_inference_weights(
                checkpoint_file, expected_parameter_shapes(architecture),
                corpus_fingerprint=corpus_fingerprint,
            )
        except (ValueError, TypeError) as exc:
            raise ModelRegistryError("checkpoint weights failed integrity or shape validation") from exc

        architecture_digest = _sha256(architecture_file)
        checkpoint_digest = _sha256(checkpoint_file)
        identity = {
            "model_id": architecture["model_id"],
            "architecture_sha256": architecture_digest,
            "checkpoint_sha256": checkpoint_digest,
            "corpus_fingerprint": corpus_fingerprint,
            "validation_loss": float(validation_loss),
            "epoch": epoch,
            "parent_version": parent_version,
        }
        version = "sha256:" + hashlib.sha256(_canonical(identity)).hexdigest()
        document = self._load()
        existing = next((item for item in document["models"] if item["version"] == version), None)
        if existing is not None:
            return version
        if parent_version is not None and not any(
            item["version"] == parent_version for item in document["models"]
        ):
            raise ModelRegistryError("parent_version is not registered")
        record = {
            "version": version,
            **identity,
            "architecture_path": str(architecture_file),
            "checkpoint_path": str(checkpoint_file),
        }
        document["models"].append(record)
        self._write(document)
        return version

    def promote(self, version: str, *, max_validation_loss: float | None = None) -> str:
        """Promote a candidate only when it improves the comparable champion."""
        if not isinstance(version, str) or not version:
            raise ModelRegistryError("version must be a non-empty string")
        if max_validation_loss is not None and (
            isinstance(max_validation_loss, bool)
            or not isinstance(max_validation_loss, (int, float))
            or not math.isfinite(max_validation_loss)
            or max_validation_loss < 0
        ):
            raise ModelRegistryError("max_validation_loss must be finite and non-negative")
        document = self._load()
        candidate = next((item for item in document["models"] if item["version"] == version), None)
        if candidate is None:
            raise ModelRegistryError("candidate is not registered")
        loss = candidate["validation_loss"]
        if max_validation_loss is not None and loss > max_validation_loss:
            raise ModelRegistryError("candidate exceeds the validation-loss threshold")
        champion_version = document["champion"]
        if champion_version is not None:
            champion = next(item for item in document["models"]
                            if item["version"] == champion_version)
            if candidate["architecture_sha256"] != champion["architecture_sha256"]:
                raise ModelRegistryError("cannot compare candidates with different architectures")
            if candidate["corpus_fingerprint"] != champion["corpus_fingerprint"]:
                raise ModelRegistryError("cannot compare candidates trained on different corpora")
            if loss >= champion["validation_loss"]:
                raise ModelRegistryError("candidate does not improve champion validation loss")
        document["champion"] = version
        self._write(document)
        return version

    def snapshot(self) -> dict[str, object]:
        """Return a detached JSON-compatible view of the registry."""
        return json.loads(_canonical(self._load()).decode("utf-8"))
