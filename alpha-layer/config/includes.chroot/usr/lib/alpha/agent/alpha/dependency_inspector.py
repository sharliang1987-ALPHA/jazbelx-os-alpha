"""Non-executing dependency inventory for Python capability source."""
from __future__ import annotations
import ast
import hashlib
import json
import sys
from dataclasses import dataclass

MAX_SOURCE_BYTES = 256 * 1024
MAX_AST_NODES = 20_000

@dataclass(frozen=True)
class DependencyReport:
    source_sha256: str
    standard_library: tuple[str, ...]
    local_modules: tuple[str, ...]
    external_modules: tuple[str, ...]
    dynamic_imports_detected: bool
    report_sha256: str

def inspect_python_dependencies(source: str, *, expected_sha256: str, local_modules: tuple[str, ...] = ()) -> DependencyReport:
    if not isinstance(source, str):
        raise ValueError("Source must be text.")
    try:
        raw = source.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise ValueError("Source is not valid UTF-8.") from exc
    if not raw or len(raw) > MAX_SOURCE_BYTES:
        raise ValueError("Source exceeds the bounded inspection size.")
    digest = hashlib.sha256(raw).hexdigest()
    if not isinstance(expected_sha256, str) or digest != expected_sha256:
        raise ValueError("Source digest mismatch.")
    try:
        tree = ast.parse(source, filename="<capability-dependencies>", mode="exec")
    except SyntaxError as exc:
        raise ValueError(f"Invalid Python syntax at line {exc.lineno or 0}.") from exc
    nodes = list(ast.walk(tree))
    if len(nodes) > MAX_AST_NODES:
        raise ValueError("AST exceeds the bounded inspection limit.")
    stdlib_names = getattr(sys, "stdlib_module_names", frozenset())
    local_roots = {name.split(".", 1)[0] for name in local_modules}
    imports: set[str] = set()
    dynamic = False
    for node in nodes:
        if isinstance(node, ast.Import):
            imports.update(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imports.add(node.module.split(".", 1)[0])
        elif isinstance(node, ast.Call):
            name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
            if name in {"__import__", "import_module"}:
                dynamic = True
    standard = tuple(sorted(name for name in imports if name in stdlib_names))
    local = tuple(sorted(name for name in imports if name in local_roots))
    external = tuple(sorted(imports - set(standard) - set(local)))
    payload = {
        "source_sha256": digest,
        "standard_library": standard,
        "local_modules": local,
        "external_modules": external,
        "dynamic_imports_detected": dynamic,
    }
    report_digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return DependencyReport(digest, standard, local, external, dynamic, report_digest)
