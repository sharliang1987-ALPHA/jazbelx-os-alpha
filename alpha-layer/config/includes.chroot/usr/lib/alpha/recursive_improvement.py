"""Bounded, evidence-driven recursive improvement engine for ALPHA OS.

The engine observes supplied health data, creates deterministic proposals, validates
proposals through registered in-process validators, and records outcomes. It never
executes model-generated commands, edits system files, or deploys changes.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Mapping, Any


@dataclass(frozen=True)
class ImprovementProposal:
    proposal_id: str
    area: str
    finding: str
    proposed_action: str
    risk: str
    requires_approval: bool = True


@dataclass(frozen=True)
class ImprovementResult:
    proposal: ImprovementProposal
    status: str
    evidence: str
    timestamp: float


class RecursiveImprovement:
    """Run finite observe → propose → validate → learn cycles.

    Validators are trusted code registered by the OS package, never supplied by
    an LLM or loaded dynamically. A validator must be read-only and return
    (passed, evidence). Applying a proposal is deliberately outside this class.
    """

    VERSION = "1.0"

    def __init__(
        self,
        state_path: str | os.PathLike = "/var/lib/alpha/improvement/history.json",
        validators: Mapping[str, Callable[[Mapping[str, Any]], tuple[bool, str]]] | None = None,
        *,
        max_history: int = 200,
    ) -> None:
        self.state_path = Path(state_path)
        self.validators = dict(validators or {})
        self.max_history = max(1, min(int(max_history), 1000))

    @staticmethod
    def observe(snapshot: Mapping[str, Any]) -> list[ImprovementProposal]:
        proposals: list[ImprovementProposal] = []
        memory = snapshot.get("memory_available_percent")
        if isinstance(memory, (int, float)) and memory < 10:
            proposals.append(ImprovementProposal(
                "memory-pressure", "resources",
                f"Memoria disponible baja: {memory:.1f}%.",
                "Analizar procesos de mayor consumo y proponer ajustes de servicios de inicio.",
                "medium",
            ))
        disk = snapshot.get("root_free_percent")
        if isinstance(disk, (int, float)) and disk < 10:
            proposals.append(ImprovementProposal(
                "disk-pressure", "storage",
                f"Espacio libre en raíz bajo: {disk:.1f}%.",
                "Identificar archivos temporales y cachés eliminables; no borrar automáticamente.",
                "medium",
            ))
        failed = snapshot.get("failed_services")
        if isinstance(failed, (list, tuple)) and failed:
            proposals.append(ImprovementProposal(
                "failed-services", "services",
                f"Servicios fallidos detectados: {len(failed)}.",
                "Recopilar journal y dependencias de cada servicio antes de proponer reparación.",
                "high",
            ))
        guardian = snapshot.get("guardian_running")
        if guardian is False:
            proposals.append(ImprovementProposal(
                "guardian-stopped", "desktop",
                "Guardian no está activo.",
                "Solicitar al controlador local que verifique e intente iniciar Guardian; confirmar PID.",
                "medium",
            ))
        if not proposals:
            proposals.append(ImprovementProposal(
                "baseline-review", "system",
                "No se detectaron umbrales críticos en esta observación.",
                "Conservar la línea base y comparar con la siguiente observación.",
                "low",
                requires_approval=False,
            ))
        return proposals

    def _read_history(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _write_history(self, history: list[dict[str, Any]]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".improvement-", dir=self.state_path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(history[-self.max_history:], stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(name, 0o600)
            os.replace(name, self.state_path)
        finally:
            try:
                os.unlink(name)
            except FileNotFoundError:
                pass

    def run_cycle(self, snapshot: Mapping[str, Any]) -> list[ImprovementResult]:
        """Evaluate one observation; unknown validators are reported, not executed."""
        results: list[ImprovementResult] = []
        for proposal in self.observe(snapshot):
            validator = self.validators.get(proposal.proposal_id)
            if validator is None:
                status = "proposal_only"
                evidence = "Sin validador registrado; requiere revisión y aprobación."
            else:
                try:
                    passed, evidence = validator(snapshot)
                    status = "validated" if passed else "validation_failed"
                    evidence = str(evidence)[:2000]
                except Exception as exc:  # validator failure must not stop other proposals
                    status = "validator_error"
                    evidence = f"{type(exc).__name__}: {exc}"[:2000]
            results.append(ImprovementResult(proposal, status, evidence, time.time()))

        history = self._read_history()
        history.extend({
            "version": self.VERSION,
            "proposal": asdict(result.proposal),
            "status": result.status,
            "evidence": result.evidence,
            "timestamp": result.timestamp,
        } for result in results)
        self._write_history(history)
        return results

    def history(self) -> list[dict[str, Any]]:
        return self._read_history()
