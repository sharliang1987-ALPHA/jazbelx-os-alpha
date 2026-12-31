"""ALPHA fault-isolation policy: optional capabilities never gate the core.

This module is deliberately dependency-free and side-effect-free. It evaluates
health snapshots; it does not start, stop, or restart services.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Mapping


class Health(str, Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class CapabilityHealth:
    state: Health
    detail: str = ""

    @classmethod
    def healthy(cls, detail: str = "") -> "CapabilityHealth":
        return cls(Health.HEALTHY, detail)

    @classmethod
    def degraded(cls, detail: str = "") -> "CapabilityHealth":
        return cls(Health.DEGRADED, detail)

    @classmethod
    def unavailable(cls, detail: str = "") -> "CapabilityHealth":
        return cls(Health.UNAVAILABLE, detail)


@dataclass(frozen=True)
class CapabilityDecision:
    allowed: bool
    reason: str


def _health(snapshot: Mapping[str, CapabilityHealth], name: str) -> Health:
    item = snapshot.get(name)
    return item.state if isinstance(item, CapabilityHealth) else Health.UNAVAILABLE


def system_operational(snapshot: Mapping[str, CapabilityHealth]) -> bool:
    """The core alone determines whether ALPHA can remain operational."""
    return _health(snapshot, "core") is Health.HEALTHY


def can_handle_text(snapshot: Mapping[str, CapabilityHealth]) -> CapabilityDecision:
    if not system_operational(snapshot):
        return CapabilityDecision(False, "Núcleo no disponible; entrada de texto suspendida.")
    return CapabilityDecision(True, "Núcleo disponible; entrada de texto permitida.")


def can_handle_voice(snapshot: Mapping[str, CapabilityHealth]) -> CapabilityDecision:
    core = can_handle_text(snapshot)
    if not core.allowed:
        return core
    if _health(snapshot, "voice") is not Health.HEALTHY:
        return CapabilityDecision(False, "Voz no disponible; utiliza la entrada de texto.")
    return CapabilityDecision(True, "Núcleo y servicio de voz disponibles.")


def can_execute_sensitive(snapshot: Mapping[str, CapabilityHealth]) -> CapabilityDecision:
    core = can_handle_text(snapshot)
    if not core.allowed:
        return core
    # Sensitive operations require all security-critical components to be healthy.
    for name in ("authorization", "guardian"):
        if _health(snapshot, name) is not Health.HEALTHY:
            return CapabilityDecision(False, f"Operación sensible bloqueada: {name} no está saludable.")
    return CapabilityDecision(True, "Controles de seguridad disponibles; aplicar además confirmación y segundo factor.")


def capability_summary(snapshot: Mapping[str, CapabilityHealth]) -> dict[str, str]:
    """Return a stable, serializable view without mutating the supplied snapshot."""
    names = ("core", "voice", "authorization", "guardian", "memory", "network")
    return {
        name: _health(snapshot, name).value
        for name in names
    }
