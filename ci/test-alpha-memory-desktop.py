#!/usr/bin/env python3
"""Static integration checks for the explicit-consent ALPHA MEMORY desktop flow."""
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "alpha-layer/config/includes.chroot"
client = (OVERLAY / "usr/lib/alpha/memory_client.py").read_text(encoding="utf-8")
window = (OVERLAY / "usr/lib/alpha/memory_window.py").read_text(encoding="utf-8")
assistant = (OVERLAY / "usr/lib/alpha/assistant_app.py").read_text(encoding="utf-8")
engine = (ROOT / "alpha-layer/alpha-memory/src/bin/alpha-memory.rs").read_text(encoding="utf-8")
checks = {
    "desktop client pins executable path": 'Path("/usr/bin/alpha-memory")' in client,
    "desktop client restricts actions": 'if action not in {"init_project", "save", "search", "delete"}' in client,
    "desktop client uses shell=False": "shell=False" in client,
    "desktop client requires exactly one response frame": "len(lines) != 1" in client,
    "desktop client validates protocol correlation": "request_id" in client and "protocol_version" in client,
    "memory UI requires explicit save": "Guardar recuerdo explícitamente" in window,
    "memory UI scopes operations to personal project": 'PROJECT_ID = "personal"' in window and 'project_id=PROJECT_ID' in window,
    "delete operation is project-scoped": 'request("delete", project_id=PROJECT_ID, record_id=record_id)' in window,
    "assistant exposes memory window": "from memory_window import MemoryWindow" in assistant and "def open_memory(self)" in assistant,
    "Rust delete operation requires project scope": "Delete {" in engine and "project_id: String" in engine.split("Delete {", 1)[1].split("}", 1)[0] and "record_id: String" in engine.split("Delete {", 1)[1].split("}", 1)[0],
}
for label, ok in checks.items():
    print(f"[{'PASS' if ok else 'FAIL'}] {label}")
if not all(checks.values()):
    raise SystemExit(1)
