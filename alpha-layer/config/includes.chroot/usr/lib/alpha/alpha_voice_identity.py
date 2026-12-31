"""ALPHA speaker identity primitives.

This module deliberately contains no microphone capture, model download, biometric
persistence, or authorization side effects. A calibrated embedder and an independent
anti-spoof/liveness verifier must be supplied by the runtime before identity can pass.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable, Sequence


class VoiceIdentityError(ValueError):
    """Raised when a speaker template or verification request is invalid."""


@dataclass(frozen=True)
class IdentityTemplate:
    owner_label: str
    model_id: str
    embedding: tuple[float, ...]
    sample_count: int


@dataclass(frozen=True)
class VerificationResult:
    authenticated: bool
    score: float | None
    liveness_passed: bool
    reason: str


def _normalize(values: Sequence[float]) -> tuple[float, ...]:
    if not values:
        raise VoiceIdentityError("La huella vocal está vacía.")
    vector = tuple(float(value) for value in values)
    if not all(math.isfinite(value) for value in vector):
        raise VoiceIdentityError("La huella vocal contiene valores no finitos.")
    norm = math.sqrt(sum(value * value for value in vector))
    if norm <= 1e-12:
        raise VoiceIdentityError("La huella vocal no contiene señal útil.")
    return tuple(value / norm for value in vector)


def build_template(
    embeddings: Iterable[Sequence[float]],
    *,
    owner_label: str,
    model_id: str,
    minimum_samples: int = 3,
) -> IdentityTemplate:
    """Build a normalized centroid from distinct, consented enrollment utterances."""
    label = str(owner_label).strip()
    model = str(model_id).strip()
    if not label or not model:
        raise VoiceIdentityError("Se requiere el nombre del titular y la versión del modelo.")
    if minimum_samples < 3:
        raise VoiceIdentityError("El enrolamiento exige al menos tres muestras.")
    normalized = [_normalize(sample) for sample in embeddings]
    if len(normalized) < minimum_samples:
        raise VoiceIdentityError(
            f"Enrolamiento incompleto: se requieren al menos {minimum_samples} muestras."
        )
    dimensions = {len(sample) for sample in normalized}
    if len(dimensions) != 1:
        raise VoiceIdentityError("Las muestras no pertenecen al mismo espacio de embeddings.")
    centroid = tuple(
        sum(sample[index] for sample in normalized) / len(normalized)
        for index in range(len(normalized[0]))
    )
    return IdentityTemplate(
        owner_label=label,
        model_id=model,
        embedding=_normalize(centroid),
        sample_count=len(normalized),
    )


def verify_embedding(
    candidate: Sequence[float],
    template: IdentityTemplate | None,
    *,
    model_id: str,
    threshold: float,
    liveness_passed: bool,
) -> VerificationResult:
    """Verify a speaker only after a separate anti-spoof/liveness check has passed."""
    if template is None:
        return VerificationResult(False, None, bool(liveness_passed), "No existe una identidad enrolada.")
    if not math.isfinite(float(threshold)) or not 0.0 < float(threshold) < 1.0:
        raise VoiceIdentityError("El umbral debe calibrarse y estar estrictamente entre 0 y 1.")
    if str(model_id) != template.model_id:
        return VerificationResult(False, None, bool(liveness_passed), "La versión del modelo no coincide.")
    if not liveness_passed:
        return VerificationResult(False, None, False, "La prueba anti-reproducción no fue superada.")
    vector = _normalize(candidate)
    if len(vector) != len(template.embedding):
        raise VoiceIdentityError("La dimensión de la huella no coincide con la identidad enrolada.")
    score = sum(left * right for left, right in zip(vector, template.embedding))
    score = max(-1.0, min(1.0, score))
    accepted = score >= float(threshold)
    return VerificationResult(
        accepted,
        score,
        True,
        "Identidad vocal verificada." if accepted else "La voz no coincide con la identidad enrolada.",
    )


def authorize_sensitive_action(
    verification: VerificationResult,
    *,
    explicit_confirmation: bool,
    second_factor_verified: bool,
) -> tuple[bool, str]:
    """Fail-closed gate for sensitive actions; voice identity is never the sole factor."""
    if not verification.authenticated or not verification.liveness_passed:
        return False, "Acceso denegado: identidad vocal o prueba de presencia no válida."
    if not explicit_confirmation:
        return False, "Acceso denegado: falta la confirmación explícita de la acción."
    if not second_factor_verified:
        return False, "Acceso denegado: falta el segundo factor."
    return True, "Acción sensible autorizada."
