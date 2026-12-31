#!/usr/bin/env python3
"""Static integration contract: voice faults must not gate the text/core path."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/alpha_native_assistant.py"
source = SOURCE.read_text(encoding="utf-8")
tree = ast.parse(source, filename=str(SOURCE))

checks = {
    "Assistant imports the independent degradation policy": "from alpha_degraded_mode import" in source,
    "Assistant initializes capability health independently": '"core": CapabilityHealth.unavailable' in source and '"voice": CapabilityHealth.unavailable' in source,
    "Text path is gated only by core readiness policy": "can_handle_text(self.capability_health).allowed" in source,
    "Voice command path has its own voice capability gate": "can_handle_voice(self.capability_health).allowed" in source,
    "Voice startup failure marks voice unavailable": 'self._set_capability("voice", CapabilityHealth.unavailable, error)' in source,
    "Voice recovery success restores voice health": 'self._set_capability("voice", CapabilityHealth.healthy, "voice recovery completed")' in source,
    "Voice failure does not change core readiness": "def _voice_status(self, status):" in source and 'self._set_capability("voice", CapabilityHealth.unavailable, status)' in source,
    "Sensitive operations expose a separate fail-closed decision": "def sensitive_action_decision(self):" in source and "return can_execute_sensitive(self.capability_health)" in source,
    "Assistant uses the bounded capability supervisor": "from alpha_capability_supervisor import CapabilitySupervisor, RecoveryPolicy, SupervisorState" in source,
    "Voice recovery policy is bounded to three attempts": "RecoveryPolicy(max_attempts=3, cooldown_seconds=30.0, retry_delays=(2.0, 5.0, 10.0))" in source,
    "Voice recovery prevents duplicate scheduled or active attempts": "self.voice_recovery_scheduled or self.voice_recovery_in_progress" in source,
    "Voice recovery must acquire an explicit supervisor attempt": 'self.capability_supervisor.begin_attempt("voice")' in source,
    "Voice recovery success resets supervisor state": 'self.capability_supervisor.report_success("voice", "voice recovery completed")' in source,
    "Open recovery circuit disables voice without blocking core": "def _voice_recovery_exhausted(self, reason):" in source and 'self._set_capability("voice", CapabilityHealth.unavailable' in source,
    "Legacy independent retry counter is removed": "voice_recovery_attempts" not in source,
}
for label, ok in checks.items():
    print(f"[{'PASS' if ok else 'FAIL'}] {label}")
if not all(checks.values()):
    raise SystemExit(1)

# Ensure the text send method does not depend on voice state.
klass = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "AlphaNativeAssistant")
methods = {n.name: n for n in klass.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
send_source = ast.get_source_segment(source, methods["send"])
assert "can_handle_text(self.capability_health)" in send_source
assert "voice_enabled" not in send_source
print("[PASS] Text submission has no voice dependency")
