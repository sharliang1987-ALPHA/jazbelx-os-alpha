"""ALPHA voice-authentication evidence coordinator.

This module combines independent evidence; it does not implement an anti-spoof
model or microphone pipeline. The runtime must obtain AntiSpoofAssessment from
a trusted, separately validated detector adapter. A Python dataclass is not a
security boundary against malicious code running in the same process.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import time
from typing import Sequence

try:
    from alpha_voice_identity import (
        IdentityTemplate,
        VerificationResult,
        verify_embedding,
        authorize_sensitive_action,
    )
    from alpha_voice_challenge import ChallengeResult
except ImportError:  # direct file-based test/import
    import importlib.util
    from pathlib import Path
    import sys

    _base = Path(__file__).resolve().parent
    def _load(name: str):
        spec = importlib.util.spec_from_file_location(name, _base / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        assert spec.loader is not None
        spec.loader.exec_module(module)
        return module
    _identity = _load("alpha_voice_identity")
    _challenge = _load("alpha_voice_challenge")
    IdentityTemplate = _identity.IdentityTemplate
    VerificationResult = _identity.VerificationResult
    verify_embedding = _identity.verify_embedding
    authorize_sensitive_action = _identity.authorize_sensitive_action
    ChallengeResult = _challenge.ChallengeResult


@dataclass(frozen=True)
class AntiSpoofAssessment:
    """Result emitted by a trusted anti-spoof adapter, not by challenge-response."""
    provider_id: str
    passed: bool
    score: float
    threshold: float
    assessed_at: float
    max_age_seconds: float = 2.0


@dataclass(frozen=True)
class VoiceAuthDecision:
    authenticated: bool
    reason: str
    identity: VerificationResult | None = None


def _valid_anti_spoof(evidence: AntiSpoofAssessment, now: float) -> tuple[bool, str]:
    if not evidence.provider_id.strip():
        return False, "No se identificó el proveedor anti-suplantación."
    values = (evidence.score, evidence.threshold, evidence.assessed_at, evidence.max_age_seconds)
    if not all(math.isfinite(float(value)) for value in values):
        return False, "La evaluación anti-suplantación contiene valores no finitos."
    if not 0.0 <= evidence.score <= 1.0 or not 0.0 < evidence.threshold <= 1.0:
        return False, "La puntuación anti-suplantación está fuera de rango."
    if not 0.1 <= evidence.max_age_seconds <= 10.0:
        return False, "La vigencia de la evaluación anti-suplantación no es válida."
    age = now - evidence.assessed_at
    if age < 0.0 or age > evidence.max_age_seconds:
        return False, "La evaluación anti-suplantación expiró o tiene una marca temporal inválida."
    if not evidence.passed or evidence.score < evidence.threshold:
        return False, "La evaluación anti-suplantación fue rechazada."
    return True, "Evaluación anti-suplantación vigente."


def authenticate_voice(
    candidate_embedding: Sequence[float],
    template: IdentityTemplate | None,
    *,
    model_id: str,
    similarity_threshold: float,
    challenge: ChallengeResult,
    anti_spoof: AntiSpoofAssessment | None,
    now: float | None = None,
) -> VoiceAuthDecision:
    """Require challenge, fresh anti-spoof evidence, and speaker match independently."""
    if not challenge.passed:
        return VoiceAuthDecision(False, "El desafío hablado no fue superado.")
    if anti_spoof is None:
        return VoiceAuthDecision(False, "No existe evaluación anti-suplantación.")
    current = time.monotonic() if now is None else float(now)
    valid, reason = _valid_anti_spoof(anti_spoof, current)
    if not valid:
        return VoiceAuthDecision(False, reason)
    try:
        identity = verify_embedding(
            candidate_embedding,
            template,
            model_id=model_id,
            threshold=similarity_threshold,
            liveness_passed=True,
        )
    except (TypeError, ValueError) as exc:
        return VoiceAuthDecision(False, f"Huella vocal inválida: {exc}")
    if not identity.authenticated:
        return VoiceAuthDecision(False, identity.reason, identity)
    return VoiceAuthDecision(True, "Identidad, desafío y anti-suplantación verificados.", identity)


def authorize_action(
    decision: VoiceAuthDecision,
    *,
    explicit_confirmation: bool,
    second_factor_verified: bool,
) -> tuple[bool, str]:
    """Keep sensitive operations behind explicit confirmation and a second factor."""
    if not decision.authenticated or decision.identity is None:
        return False, "Acceso denegado: la autenticación vocal no está completa."
    return authorize_sensitive_action(
        decision.identity,
        explicit_confirmation=explicit_confirmation,
        second_factor_verified=second_factor_verified,
    )
