"""Deterministic, offline source-tree checks. This is not a full SAST engine."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Iterable

MAX_FILE_BYTES = 1_048_576
DEFAULT_EXTENSIONS = {".py", ".rs", ".toml", ".yaml", ".yml", ".json", ".sh", ".env", ".ini", ".cfg", ".md"}
RULES = (
    ("SSE001", "critical", "private-key-material", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("SSE002", "high", "cloud-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("SSE003", "high", "credential-assignment", re.compile(r"(?i)\b(?:password|passwd|api[_-]?key|secret|access[_-]?token)\s*[:=]\s*['\"]?[A-Za-z0-9_+/=-]{12,}")),
)

@dataclass(frozen=True)
class Finding:
    rule_id: str
    severity: str
    rule: str
    path: str
    line: int
    file_sha256: str
    message: str

@dataclass(frozen=True)
class ScanReport:
    schema_version: int
    files_scanned: int
    files_skipped: int
    findings: tuple[Finding, ...]

    def to_json(self) -> str:
        return json.dumps({"schema_version": self.schema_version, "files_scanned": self.files_scanned,
                           "files_skipped": self.files_skipped,
                           "findings": [asdict(f) for f in self.findings]}, sort_keys=True, indent=2)

def _safe_files(root: Path, extensions: set[str]) -> Iterable[Path]:
    # Do not follow directory symlinks; reject any candidate whose resolved path escapes root.
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not (Path(current) / d).is_symlink())
        for name in sorted(files):
            candidate = Path(current) / name
            if candidate.is_symlink() or candidate.suffix.lower() not in extensions:
                continue
            try:
                resolved = candidate.resolve(strict=True)
                resolved.relative_to(root)
            except (OSError, ValueError):
                continue
            if resolved.is_file():
                yield resolved

def scan_tree(root: str | Path, *, max_file_bytes: int = MAX_FILE_BYTES,
              extensions: set[str] | None = None) -> ScanReport:
    base = Path(root).resolve(strict=True)
    if not base.is_dir():
        raise ValueError("scan root must be a directory")
    if max_file_bytes < 1:
        raise ValueError("max_file_bytes must be positive")
    allowed = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in (extensions or DEFAULT_EXTENSIONS)}
    findings: list[Finding] = []
    scanned = skipped = 0
    for path in _safe_files(base, allowed):
        try:
            if path.stat().st_size > max_file_bytes:
                skipped += 1
                continue
            data = path.read_bytes()
            if len(data) > max_file_bytes:
                skipped += 1
                continue
            content = data.decode("utf-8", errors="strict")
        except (OSError, UnicodeError):
            skipped += 1
            continue
        scanned += 1
        digest = hashlib.sha256(data).hexdigest()
        rel = path.relative_to(base).as_posix()
        for number, line in enumerate(content.splitlines(), 1):
            for rule_id, severity, rule, pattern in RULES:
                if pattern.search(line):
                    findings.append(Finding(rule_id, severity, rule, rel, number, digest,
                                            f"Potential {rule.replace('-', ' ')}; manual review required."))
    findings.sort(key=lambda f: (f.path, f.line, f.rule_id))
    return ScanReport(1, scanned, skipped, tuple(findings))
