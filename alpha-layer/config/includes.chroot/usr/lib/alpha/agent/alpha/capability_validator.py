"""Bounded static validator for Python capability source; never executes submitted code."""
from __future__ import annotations
import ast
import hashlib
from dataclasses import dataclass

MAX_SOURCE_BYTES = 256 * 1024
MAX_AST_NODES = 20_000
MAX_SOURCE_LINES = 8_000

ALLOWED_IMPORT_ROOTS = {
    "abc", "argparse", "base64", "collections", "csv", "dataclasses",
    "datetime", "decimal", "enum", "fnmatch", "hashlib", "html",
    "itertools", "json", "math", "operator", "pathlib", "re",
    "statistics", "string", "textwrap", "typing", "unicodedata",
}
FORBIDDEN_CALLS = {
    "eval", "exec", "compile", "__import__", "open", "input",
    "breakpoint", "system", "popen", "spawn", "fork", "run", "Popen",
    "connect", "urlopen", "socket", "remove", "unlink", "rmdir",
    "chmod", "chown", "write_text", "write_bytes",
}
FORBIDDEN_NAMES = {
    "os", "sys", "subprocess", "socket", "ctypes", "multiprocessing",
    "importlib", "pickle", "marshal", "pty", "shutil", "requests",
    "httpx", "urllib", "builtins",
}

@dataclass(frozen=True)
class StaticValidationReport:
    source_sha256: str
    passed: bool
    language: str
    checks: tuple[tuple[str, str], ...]
    findings: tuple[str, ...]
    report_sha256: str

def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def validate_python_source(source: str, *, expected_sha256: str) -> StaticValidationReport:
    if not isinstance(source, str):
        raise ValueError("Source must be UTF-8 text.")
    try:
        raw = source.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise ValueError("Source is not valid UTF-8 text.") from exc
    if not raw or len(raw) > MAX_SOURCE_BYTES:
        raise ValueError("Source must be between 1 byte and 256 KiB.")
    source_digest = _digest(raw)
    if not isinstance(expected_sha256, str) or source_digest != expected_sha256:
        raise ValueError("Source does not match the manifest SHA-256.")
    if len(source.splitlines()) > MAX_SOURCE_LINES:
        raise ValueError("Source exceeds the line limit.")

    findings: list[str] = []
    checks: list[tuple[str, str]] = [("source_digest", "passed"), ("source_size", "passed")]
    try:
        tree = ast.parse(source, filename="<capability-source>", mode="exec")
    except SyntaxError as exc:
        findings.append(f"syntax_error:{exc.lineno or 0}")
        tree = None
    if tree is not None:
        nodes = list(ast.walk(tree))
        if len(nodes) > MAX_AST_NODES:
            findings.append("ast_node_limit_exceeded")
        else:
            checks.append(("ast_node_limit", "passed"))
            for node in nodes:
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    roots = [alias.name.split(".", 1)[0] for alias in node.names] if isinstance(node, ast.Import) else [(node.module or "").split(".", 1)[0]]
                    for root in roots:
                        if root in FORBIDDEN_NAMES or root not in ALLOWED_IMPORT_ROOTS:
                            findings.append(f"import_not_allowed:{root or chr(63)}")
                if isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
                    findings.append(f"forbidden_name:{node.id}")
                if isinstance(node, ast.Call):
                    name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
                    if name in FORBIDDEN_CALLS:
                        findings.append(f"forbidden_call:{name}")
                if isinstance(node, (ast.Global, ast.Nonlocal)):
                    findings.append("global_state_mutation")
            checks.append(("syntax_parse", "passed"))
    unique_findings = tuple(sorted(set(findings)))
    checks.append(("dangerous_construct_scan", "failed" if unique_findings else "passed"))
    checks.append(("execution", "not_performed"))
    checks.append(("sandbox", "not_performed"))
    passed = not unique_findings and tree is not None
    report_payload = "\n".join([source_digest, str(passed), *[f"{k}={v}" for k,v in checks], *unique_findings]).encode("utf-8")
    return StaticValidationReport(source_digest, passed, "python", tuple(checks), unique_findings, _digest(report_payload))
