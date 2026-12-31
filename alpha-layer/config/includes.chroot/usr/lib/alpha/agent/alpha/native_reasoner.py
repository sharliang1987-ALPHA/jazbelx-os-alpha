"""ALPHA native symbolic reasoning core.

This is an intentionally bounded, deterministic reasoning engine. It does not
pretend to be a neural language model. It interprets a small capability grammar,
produces validated task plans, and answers capability/status questions without
network access or third-party model runtimes.
"""
from __future__ import annotations

import json
import re
from pathlib import PurePosixPath
from typing import Iterable


_ENGINE_ID = "alpha-symbolic-0.1"
_PATH = re.compile(r"(?<![A-Za-z0-9])(?:\./|[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.(?:txt|md|rst|json|ya?ml|toml|py|rs|log|csv)(?![A-Za-z0-9])", re.I)
_LIST_WORDS = ("lista", "listar", "muestra los archivos", "mostrar archivos", "list files", "list the files", "show files")
_READ_WORDS = ("lee ", "leer ", "abre ", "abrir ", "read ", "open ")
_ANALYZE_WORDS = ("analiza ", "analizar ", "estructura de ", "analyze ", "analyse ")
_PLANNING_MARKERS = ("planning component", "multi-step planning component")


def _latest_user(messages: Iterable[dict]) -> str:
    for item in reversed(list(messages)):
        if isinstance(item, dict) and item.get("role") == "user":
            value = item.get("content")
            if isinstance(value, str):
                return value.strip()
    return ""


def _relative_path(instruction: str) -> str:
    match = _PATH.search(instruction)
    if not match:
        return "."
    value = match.group(0).removeprefix("./")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"..", ""} for part in path.parts):
        return "."
    return str(path)


def _task_type(instruction: str) -> str | None:
    text = instruction.casefold()
    if any(word in text for word in _LIST_WORDS):
        return "workspace_list"
    if any(word in text for word in _ANALYZE_WORDS):
        return "workspace_analyze_text"
    if any(word in text for word in _READ_WORDS):
        return "workspace_read_file"
    return None


def _plan(messages: list[dict], workflow: bool) -> str:
    instruction = _latest_user(messages)
    if not instruction:
        return json.dumps({"error": "empty_instruction"})
    task_type = _task_type(instruction)
    if workflow:
        if task_type is None:
            return json.dumps({
                "objective": instruction[:1000],
                "summary": "La solicitud no coincide con una capacidad nativa registrada.",
                "steps": [],
            }, ensure_ascii=False)
        return json.dumps({
            "objective": instruction[:1000],
            "summary": "Plan simbólico de un paso; requiere aprobación antes de ejecutarse.",
            "steps": [{
                "step_id": 1,
                "task_type": task_type,
                "path": _relative_path(instruction),
                "explanation": "Ejecutar únicamente la capacidad de lectura registrada.",
                "depends_on": [],
            }],
        }, ensure_ascii=False)
    if task_type is None:
        return json.dumps({
            "task_type": "unsupported",
            "path": ".",
            "explanation": "La solicitud no coincide con las capacidades nativas disponibles.",
        }, ensure_ascii=False)
    return json.dumps({
        "task_type": task_type,
        "path": _relative_path(instruction),
        "explanation": "Operación de lectura limitada al espacio de trabajo y sujeta a aprobación.",
    }, ensure_ascii=False)


def _answer(messages: list[dict]) -> str:
    instruction = _latest_user(messages)
    text = instruction.casefold()
    if not instruction:
        return "No recibí una instrucción. Escribe qué necesitas que haga."
    if any(word in text for word in ("hola", "buenos días", "buenas tardes", "buenas noches", "hello", "hi")):
        return ("Hola. Soy ALPHA, ejecutando el núcleo simbólico nativo. "
                "Puedo interpretar solicitudes acotadas de lectura y análisis de archivos del espacio de trabajo. "
                "Todavía no soy un modelo neuronal generativo.")
    if any(word in text for word in ("qué puedes hacer", "que puedes hacer", "capacidades", "what can you do")):
        return ("Capacidades nativas disponibles: listar archivos del espacio de trabajo, leer archivos de texto UTF-8 "
                "y extraer estructura de documentos de texto o Markdown. Las tareas requieren aprobación. "
                "No ejecuto comandos arbitrarios, no navego la web y no tengo todavía un modelo neuronal propio.")
    if any(word in text for word in ("eres una ia", "eres inteligente", "modelo neuronal", "llm", "quién eres", "quien eres")):
        return ("Soy ALPHA AGENT con un núcleo simbólico determinista. Puedo clasificar ciertas intenciones, "
                "validar planes limitados y coordinar capacidades autorizadas. No debo presentarme como un LLM: "
                "este repositorio todavía no contiene pesos ni un motor neuronal propio.")
    if _task_type(instruction):
        task = _task_type(instruction)
        path = _relative_path(instruction)
        labels = {
            "workspace_list": "listar el contenido",
            "workspace_read_file": "leer el archivo",
            "workspace_analyze_text": "analizar la estructura del documento",
        }
        return (f"He identificado una solicitud para {labels[task]} en «{path}». "
                "Puedo preparar un plan limitado; la ejecución requiere aprobación explícita. "
                "Usa la vista de planificación para revisar la operación antes de autorizarla.")
    return ("He recibido tu mensaje y lo he conservado en el historial de conversación. "
            "Mi núcleo nativo actual no puede razonar libremente sobre cualquier tema: "
            "solo admite las intenciones y capacidades registradas. No inventaré una respuesta ni afirmaré "
            "que realicé una acción que no puedo ejecutar. Esta limitación se ampliará con módulos propios "
            "y pruebas verificables.")


async def complete(messages: list[dict], settings=None) -> tuple[str, str]:
    """Provider-compatible native entry point; performs no network requests."""
    system_text = " ".join(
        item.get("content", "") for item in messages
        if isinstance(item, dict) and item.get("role") == "system"
        and isinstance(item.get("content"), str)
    ).casefold()
    if any(marker in system_text for marker in _PLANNING_MARKERS):
        return _plan(messages, workflow="multi-step planning component" in system_text), _ENGINE_ID
    return _answer(messages), _ENGINE_ID
