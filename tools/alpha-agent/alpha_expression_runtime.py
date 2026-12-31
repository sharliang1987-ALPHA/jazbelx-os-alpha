"""Deterministic, side-effect-free expression-plan runtime for ALPHA.

This module validates and schedules expression intent only. It does not access
microphones, speakers, operating-system services, neural models, or renderers.
Every plan must pass an injected Guardian authorization callback.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable, Mapping, Any


class RuntimeState(str, Enum):
    STOPPED = "stopped"
    INITIALIZING = "initializing"
    READY = "ready"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    DEGRADED = "degraded"


class PlanRejected(ValueError):
    """Raised when a plan violates the runtime contract or Guardian policy."""


_ALLOWED_TRANSITIONS = {
    RuntimeState.STOPPED: {RuntimeState.INITIALIZING},
    RuntimeState.INITIALIZING: {RuntimeState.READY, RuntimeState.DEGRADED, RuntimeState.STOPPED},
    RuntimeState.READY: {
        RuntimeState.LISTENING, RuntimeState.THINKING, RuntimeState.SPEAKING,
        RuntimeState.DEGRADED, RuntimeState.STOPPED,
    },
    RuntimeState.LISTENING: {
        RuntimeState.READY, RuntimeState.THINKING, RuntimeState.SPEAKING,
        RuntimeState.DEGRADED, RuntimeState.STOPPED,
    },
    RuntimeState.THINKING: {
        RuntimeState.READY, RuntimeState.LISTENING, RuntimeState.SPEAKING,
        RuntimeState.DEGRADED, RuntimeState.STOPPED,
    },
    RuntimeState.SPEAKING: {
        RuntimeState.READY, RuntimeState.LISTENING, RuntimeState.THINKING,
        RuntimeState.DEGRADED, RuntimeState.STOPPED,
    },
    RuntimeState.DEGRADED: {RuntimeState.INITIALIZING, RuntimeState.STOPPED},
}

_MODE_STATE = {
    "idle": RuntimeState.READY,
    "listening": RuntimeState.LISTENING,
    "thinking": RuntimeState.THINKING,
    "speaking": RuntimeState.SPEAKING,
    "degraded": RuntimeState.DEGRADED,
    "stop": RuntimeState.STOPPED,
}
_EMOTIONS = {"neutral", "warm", "focused", "concerned", "curious", "joyful", "surprised"}
_GAZES = {"forward", "user", "display", "down", "neutral"}
_GESTURES = {"none", "small_nod", "open_hand", "subtle_shrug"}
_VISEMES = {"sil", "PP", "FF", "TH", "DD", "kk", "CH", "SS", "nn", "RR", "aa", "E", "I", "O", "U"}


@dataclass(frozen=True)
class AcceptedPlan:
    plan_id: str
    turn_id: str
    mode: str
    expires_monotonic_ms: int
    payload: Mapping[str, Any]


class AlphaExpressionRuntime:
    """In-memory plan gate with explicit Guardian authorization."""

    def __init__(
        self,
        guardian_authorize: Callable[[Mapping[str, Any]], bool],
        *,
        clock_ms: Callable[[], int],
        max_plan_lifetime_ms: int = 30_000,
        max_clock_skew_ms: int = 250,
    ):
        if not callable(guardian_authorize) or not callable(clock_ms):
            raise TypeError("guardian_authorize and clock_ms must be callable")
        if max_plan_lifetime_ms <= 0 or max_clock_skew_ms < 0:
            raise ValueError("invalid runtime timing limits")
        self._guardian = guardian_authorize
        self._clock = clock_ms
        self._max_lifetime = max_plan_lifetime_ms
        self._max_skew = max_clock_skew_ms
        self._state = RuntimeState.STOPPED
        self._plans: dict[str, AcceptedPlan] = {}
        self._latest_by_turn: dict[str, int] = {}
        self._cancelled: set[str] = set()

    @property
    def state(self) -> RuntimeState:
        return self._state

    @property
    def active_plans(self) -> tuple[AcceptedPlan, ...]:
        self.expire()
        return tuple(self._plans.values())

    def transition(self, target: RuntimeState | str) -> RuntimeState:
        target = RuntimeState(target)
        if target not in _ALLOWED_TRANSITIONS[self._state]:
            raise PlanRejected(f"illegal lifecycle transition: {self._state.value} -> {target.value}")
        self._state = target
        return self._state

    def accept(self, plan: Mapping[str, Any]) -> AcceptedPlan:
        if not isinstance(plan, Mapping):
            raise PlanRejected("plan must be a mapping")
        now = self._clock()
        required = {
            "schema_version", "plan_id", "turn_id", "created_monotonic_ms",
            "expires_monotonic_ms", "mode",
        }
        if not required.issubset(plan):
            raise PlanRejected("missing required plan fields")
        allowed = required | {"emotion", "gaze", "gesture", "speech", "confidence"}
        if set(plan) - allowed:
            raise PlanRejected("unknown plan fields")
        if plan["schema_version"] != "0.1":
            raise PlanRejected("unsupported schema version")
        plan_id, turn_id = plan["plan_id"], plan["turn_id"]
        if not isinstance(plan_id, str) or not plan_id or len(plan_id) > 96:
            raise PlanRejected("invalid plan_id")
        if not isinstance(turn_id, str) or not turn_id or len(turn_id) > 96:
            raise PlanRejected("invalid turn_id")
        if plan_id in self._plans or plan_id in self._cancelled:
            raise PlanRejected("duplicate or cancelled plan_id")
        created, expires = plan["created_monotonic_ms"], plan["expires_monotonic_ms"]
        if type(created) is not int or type(expires) is not int or created < 0:
            raise PlanRejected("timestamps must be non-negative integers")
        if created > now + self._max_skew or expires <= now or expires <= created:
            raise PlanRejected("plan is expired or has invalid clock bounds")
        if expires - created > self._max_lifetime:
            raise PlanRejected("plan lifetime exceeds runtime limit")
        mode = plan["mode"]
        if mode not in _MODE_STATE:
            raise PlanRejected("unsupported plan mode")
        if mode == "speaking":
            speech = plan.get("speech")
            if not isinstance(speech, Mapping) or set(speech) - {"audio_session_id", "visemes"}:
                raise PlanRejected("speaking plan requires a bounded speech payload")
            if not isinstance(speech.get("audio_session_id"), str) or not speech["audio_session_id"]:
                raise PlanRejected("invalid audio session id")
            visemes = speech.get("visemes", [])
            if not isinstance(visemes, list) or len(visemes) > 2048:
                raise PlanRejected("invalid viseme sequence")
            last_at = -1
            for item in visemes:
                if not isinstance(item, Mapping) or set(item) != {"at_ms", "value"}:
                    raise PlanRejected("invalid viseme item")
                at = item["at_ms"]
                if type(at) is not int or at < 0 or at < last_at or item["value"] not in _VISEMES:
                    raise PlanRejected("visemes must be valid and time ordered")
                last_at = at
        elif "speech" in plan:
            raise PlanRejected("speech payload is only valid in speaking mode")
        for field, values in (("emotion", _EMOTIONS), ("gaze", _GAZES), ("gesture", _GESTURES)):
            if field in plan and plan[field] not in values:
                raise PlanRejected(f"unsupported {field}")
        if "confidence" in plan:
            confidence = plan["confidence"]
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
                raise PlanRejected("confidence must be between 0 and 1")
        if created < self._latest_by_turn.get(turn_id, -1):
            raise PlanRejected("stale plan cannot override a newer plan for this turn")
        try:
            authorized = self._guardian(dict(plan))
        except Exception as exc:
            raise PlanRejected("Guardian authorization failed closed") from exc
        if authorized is not True:
            raise PlanRejected("Guardian denied expression plan")
        target = _MODE_STATE[mode]
        if target != self._state:
            self.transition(target)
        accepted = AcceptedPlan(plan_id, turn_id, mode, expires, dict(plan))
        if mode == "stop":
            for active_id in self._plans:
                self._cancelled.add(active_id)
            self._plans.clear()
            self._cancelled.add(plan_id)
            return accepted
        self._plans[plan_id] = accepted
        self._latest_by_turn[turn_id] = created
        return accepted

    def cancel(self, plan_id: str) -> bool:
        """Cancel idempotently; return True only when an active plan was removed."""
        removed = self._plans.pop(plan_id, None) is not None
        self._cancelled.add(plan_id)
        return removed

    def cancel_audio_session(self, session_id: str, *, degraded: bool = False) -> tuple[str, ...]:
        """Cancel all speech plans bound to a session; optionally fail closed."""
        if not isinstance(session_id, str) or not session_id:
            raise PlanRejected("invalid audio session id")
        matched = tuple(
            plan_id for plan_id, plan in self._plans.items()
            if isinstance(plan.payload.get("speech"), Mapping)
            and plan.payload["speech"].get("audio_session_id") == session_id
        )
        for plan_id in matched:
            self._plans.pop(plan_id, None)
            self._cancelled.add(plan_id)
        if degraded and self._state is not RuntimeState.DEGRADED:
            self.transition(RuntimeState.DEGRADED)
        elif matched and not self._plans and self._state in {
            RuntimeState.LISTENING, RuntimeState.THINKING, RuntimeState.SPEAKING
        }:
            self.transition(RuntimeState.READY)
        return matched

    def expire(self) -> tuple[str, ...]:
        now = self._clock()
        expired = tuple(
            plan_id for plan_id, plan in self._plans.items()
            if plan.expires_monotonic_ms <= now
        )
        for plan_id in expired:
            self._plans.pop(plan_id, None)
            self._cancelled.add(plan_id)
        if self._state in {RuntimeState.LISTENING, RuntimeState.THINKING, RuntimeState.SPEAKING} and not self._plans:
            self._state = RuntimeState.READY
        return expired
