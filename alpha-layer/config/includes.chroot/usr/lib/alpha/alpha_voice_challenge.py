"""Short-lived spoken challenge for ALPHA voice-presence checks.

This blocks simple fixed-recording replay, but is NOT a deepfake detector or
biometric proof. Production authorization must still require an independently
validated anti-spoof model and a second factor for sensitive operations.
"""
from __future__ import annotations

from dataclasses import dataclass
import secrets
import threading
import time
import unicodedata
from typing import Callable


class VoiceChallengeError(ValueError):
    """Raised for invalid challenge configuration or requests."""


@dataclass(frozen=True)
class VoiceChallenge:
    challenge_id: str
    phrase: str
    expires_at: float


@dataclass(frozen=True)
class ChallengeResult:
    passed: bool
    reason: str


_DEFAULT_PHRASES = (
    "luna azul siete",
    "rio claro cuatro",
    "nube verde nueve",
    "sol dorado dos",
    "brisa roja seis",
    "piedra blanca ocho",
    "bosque quieto tres",
    "estrella nueva cinco",
)


def _normalize_transcript(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value).casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join("".join(char if char.isalnum() else " " for char in text).split())


class VoiceChallengeManager:
    """One active, expiring, one-use phrase challenge; no audio is stored."""

    def __init__(
        self,
        *,
        ttl_seconds: float = 8.0,
        max_attempts: int = 2,
        phrases: tuple[str, ...] = _DEFAULT_PHRASES,
        clock: Callable[[], float] = time.monotonic,
        chooser: Callable[[tuple[str, ...]], str] = secrets.choice,
    ):
        if not 2.0 <= float(ttl_seconds) <= 30.0:
            raise VoiceChallengeError("La vigencia debe estar entre 2 y 30 segundos.")
        if not 1 <= int(max_attempts) <= 3:
            raise VoiceChallengeError("Se permiten entre 1 y 3 intentos.")
        clean = tuple(_normalize_transcript(phrase) for phrase in phrases)
        if len(clean) < 4 or any(not phrase for phrase in clean) or len(set(clean)) != len(clean):
            raise VoiceChallengeError("Se requieren al menos cuatro frases distintas y válidas.")
        self.ttl_seconds = float(ttl_seconds)
        self.max_attempts = int(max_attempts)
        self.phrases = clean
        self._clock = clock
        self._chooser = chooser
        self._lock = threading.Lock()
        self._active: VoiceChallenge | None = None
        self._attempts_left = 0

    def begin(self) -> VoiceChallenge:
        """Create a fresh unpredictable phrase and invalidate any previous challenge."""
        with self._lock:
            now = self._clock()
            phrase = self._chooser(self.phrases)
            if phrase not in self.phrases:
                raise VoiceChallengeError("El selector produjo una frase no permitida.")
            challenge = VoiceChallenge(
                challenge_id=secrets.token_urlsafe(18),
                phrase=phrase,
                expires_at=now + self.ttl_seconds,
            )
            self._active = challenge
            self._attempts_left = self.max_attempts
            return challenge

    def verify(self, challenge_id: str, transcript: str) -> ChallengeResult:
        """Consume a challenge on success; expire it or exhaust it on repeated failure."""
        with self._lock:
            challenge = self._active
            if challenge is None or not secrets.compare_digest(str(challenge_id), challenge.challenge_id):
                return ChallengeResult(False, "El desafío no existe o ya fue consumido.")
            if self._clock() > challenge.expires_at:
                self._active = None
                self._attempts_left = 0
                return ChallengeResult(False, "El desafío expiró.")
            if _normalize_transcript(transcript) == challenge.phrase:
                self._active = None
                self._attempts_left = 0
                return ChallengeResult(True, "Frase dinámica confirmada.")
            self._attempts_left -= 1
            if self._attempts_left <= 0:
                self._active = None
                return ChallengeResult(False, "Desafío bloqueado: se agotaron los intentos.")
            return ChallengeResult(False, f"Frase incorrecta; quedan {self._attempts_left} intentos.")

    def cancel(self) -> None:
        """Invalidate the active challenge without retaining its phrase."""
        with self._lock:
            self._active = None
            self._attempts_left = 0
