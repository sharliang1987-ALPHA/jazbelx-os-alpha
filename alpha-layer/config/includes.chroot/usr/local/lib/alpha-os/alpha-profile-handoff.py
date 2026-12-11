#!/usr/bin/env python3
"""Persist an explicitly approved ALPHA hardware profile into an install target.

This is an installation handoff only: it does not apply runtime policies,
change services, install drivers, partition disks, or execute profile actions.
"""
from __future__ import annotations

import argparse
import json
import os
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any

CONTRACT = Path(__file__).with_name("alpha-profile-contract.py")
DESTINATION = Path("etc/alpha-os/hardware-profile.json")


class HandoffError(ValueError):
    """Raised when a profile cannot be safely handed to the target system."""


def load_contract():
    import importlib.util
    spec = importlib.util.spec_from_file_location("alpha_profile_contract", CONTRACT)
    if spec is None or spec.loader is None:
        raise HandoffError("No se pudo cargar el validador del contrato.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ensure_real_directory(path: Path) -> None:
    if path.is_symlink():
        raise HandoffError("Se rechazó una ruta de destino que contiene un enlace simbólico.")
    if path.exists() and not path.is_dir():
        raise HandoffError("Un componente de la ruta de destino no es un directorio.")
    if not path.exists():
        path.mkdir(mode=0o755)


def safe_target_file(target_root: Path) -> Path:
    if not target_root.is_absolute():
        raise HandoffError("--target-root debe ser una ruta absoluta.")
    if target_root.is_symlink() or not target_root.is_dir():
        raise HandoffError("La raíz destino debe existir y ser un directorio real, no un enlace.")
    current = target_root
    for part in DESTINATION.parts[:-1]:
        current = current / part
        ensure_real_directory(current)
    destination = target_root / DESTINATION
    if destination.is_symlink():
        raise HandoffError("Se rechazó el archivo destino porque es un enlace simbólico.")
    return destination


def prepare_profile(document: dict[str, Any]) -> dict[str, Any]:
    contract = load_contract()
    profile = contract.normalize(document)
    profile["approval_status"] = "approved-for-installation"
    profile["application_status"] = "pending-first-boot"
    profile["execution_allowed"] = False
    profile["installation_handoff"] = {
        "approved_by_explicit_installer_confirmation": True,
        "policies_applied_during_installation": False,
        "runtime_policy_execution": "not-implemented",
    }
    return profile


def persist(document: dict[str, Any], target_root: Path, *, confirm: bool,
            replace_existing: bool = False) -> Path:
    if not confirm:
        raise HandoffError("Se requiere confirmación explícita (--confirm).")
    # Validate the complete profile before creating any directory in the target root.
    profile = prepare_profile(document)
    destination = safe_target_file(target_root)
    if destination.exists() and not replace_existing:
        raise HandoffError("Ya existe un perfil destino; no se sobrescribió.")
    payload = (json.dumps(profile, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    fd, temporary_name = tempfile.mkstemp(prefix=".hardware-profile.", dir=str(destination.parent))
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o644)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
        dir_fd = os.open(destination.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
    return destination


def rollback(target_root: Path, *, confirm: bool) -> Path:
    if not confirm:
        raise HandoffError("Se requiere confirmación explícita (--confirm-rollback).")
    destination = safe_target_file(target_root)
    if not destination.exists():
        raise HandoffError("No existe un perfil ALPHA que retirar.")
    if not stat.S_ISREG(destination.lstat().st_mode):
        raise HandoffError("El destino no es un archivo regular.")
    try:
        existing = json.loads(destination.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HandoffError("El archivo existente no es un perfil JSON válido; no se eliminó.") from exc
    if existing.get("product") != "ALPHA OS" or existing.get("schema_version") != 1:
        raise HandoffError("El archivo no pertenece al contrato ALPHA esperado; no se eliminó.")
    destination.unlink()
    return destination


def main() -> int:
    parser = argparse.ArgumentParser(description="Persistir el perfil aprobado en la raíz destino, sin aplicar políticas.")
    parser.add_argument("document", nargs="?", help="JSON del plan; lee stdin si se omite.")
    parser.add_argument("--target-root", required=True, help="Raíz del sistema destino ya montada.")
    parser.add_argument("--confirm", action="store_true", help="Confirma guardar el perfil en el sistema destino.")
    parser.add_argument("--replace-existing", action="store_true", help="Permite reemplazar un perfil ALPHA existente.")
    parser.add_argument("--rollback", action="store_true", help="Retira el perfil ALPHA del destino.")
    parser.add_argument("--confirm-rollback", action="store_true", help="Confirma retirar el perfil del destino.")
    args = parser.parse_args()
    try:
        target = Path(args.target_root)
        if args.rollback:
            result = rollback(target, confirm=args.confirm_rollback)
            print(json.dumps({"ok": True, "operation": "profile-removed", "path": str(result)}))
            return 0
        raw = Path(args.document).read_text(encoding="utf-8") if args.document else sys.stdin.read()
        document = json.loads(raw)
        result = persist(document, target, confirm=args.confirm, replace_existing=args.replace_existing)
    except (OSError, json.JSONDecodeError, HandoffError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps({
        "ok": True,
        "operation": "profile-stored-for-first-boot",
        "path": str(result),
        "policies_applied": False,
        "execution_allowed": False,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
