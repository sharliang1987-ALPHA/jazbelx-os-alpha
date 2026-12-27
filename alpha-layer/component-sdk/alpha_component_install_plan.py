"""Create a fail-closed install plan; this module never writes or activates files."""
from __future__ import annotations
import argparse
import hashlib
import json
import platform
import re
from pathlib import Path
from alpha_component_package_inspector import inspect_package, PackageInspectionError
from alpha_component_signature import verify_package_signature, SignatureError
from alpha_component_provenance import verify_build_provenance, ProvenanceError

class InstallPlanError(ValueError):
    pass

TARGETS = {"x86_64": "x86_64-unknown-linux-gnu", "aarch64": "aarch64-unknown-linux-gnu"}

def create_install_plan(*, package_path: str, signature_path: str, package_trust_store: str,
                        attestation_path: str, build_trust_store: str, components_root: str) -> dict:
    package = Path(package_path).expanduser()
    if package.is_symlink() or not package.is_file():
        raise InstallPlanError("Package must be an existing regular non-symlink file.")
    root_input = Path(components_root).expanduser()
    if not root_input.is_absolute() or root_input.is_symlink() or not root_input.is_dir():
        raise InstallPlanError("Components root must be an existing absolute non-symlink directory.")
    root = root_input.resolve(strict=True)
    try:
        inspection = inspect_package(str(package))
        signature = verify_package_signature(str(package), signature_path, package_trust_store)
        provenance = verify_build_provenance(str(package), attestation_path, build_trust_store)
    except (PackageInspectionError, SignatureError, ProvenanceError, OSError, ValueError) as exc:
        raise InstallPlanError("Package, release signature, or BUILD ENGINE provenance verification failed.") from exc
    if signature.get("signature_verified") is not True or signature.get("install_permitted") is not False:
        raise InstallPlanError("Package release signature result is invalid.")
    if provenance.get("provenance_signature_verified") is not True or provenance.get("install_permitted") is not False:
        raise InstallPlanError("BUILD ENGINE provenance result is invalid.")
    manifest = inspection.get("manifest")
    if not isinstance(manifest, dict): raise InstallPlanError("Package manifest is unavailable.")
    component_id, version = manifest.get("component_id"), manifest.get("version")
    if not isinstance(component_id, str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*", component_id):
        raise InstallPlanError("Invalid component identity.")
    if not isinstance(version, str) or not re.fullmatch(r"(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)(?:-[0-9A-Za-z.-]+)?(?:\\+[0-9A-Za-z.-]+)?", version):
        raise InstallPlanError("Component version must be exact semantic version syntax.")
    machine = platform.machine().lower()
    expected_target = TARGETS.get(machine)
    if expected_target is None or manifest.get("target_triple") != expected_target:
        raise InstallPlanError("Package target does not match this host architecture.")
    if manifest.get("permissions_granted") is not False or manifest.get("activation_performed") is not False:
        raise InstallPlanError("Package contains an invalid pre-install permission or activation state.")
    destination = root / component_id / version
    try: destination.relative_to(root)
    except ValueError as exc: raise InstallPlanError("Computed destination escapes component root.") from exc
    if destination.exists() or destination.is_symlink():
        raise InstallPlanError("Exact component version already exists; replacement requires a separate reviewed transaction.")
    plan = {
        "schema_version": 1, "status": "READY_FOR_AUTHORIZED_TRANSACTION_REVIEW",
        "component_id": component_id, "version": version,
        "package_sha256": inspection["package_sha256"],
        "source_sha256": manifest["source_sha256"], "artifact_sha256": manifest["artifact_sha256"],
        "target_triple": manifest["target_triple"], "destination": str(destination),
        "release_key_id": signature["key_id"], "build_id": provenance["build_id"],
        "attestation_key_id": provenance["attestation_key_id"],
        "signature_verified": True, "provenance_verified": True,
        "permissions_requested": [], "permissions_granted": False,
        "activation_performed": False, "filesystem_modified": False,
        "install_permitted": False,
    }
    canonical = json.dumps(plan, sort_keys=True, separators=(",", ":")).encode("utf-8")
    plan["plan_sha256"] = hashlib.sha256(canonical).hexdigest()
    return plan

def main() -> int:
    parser = argparse.ArgumentParser(description="Create a verified ALPHA component install plan; never writes or activates.")
    parser.add_argument("package")
    parser.add_argument("--signature", required=True)
    parser.add_argument("--package-trust-store", required=True)
    parser.add_argument("--attestation", required=True)
    parser.add_argument("--build-trust-store", required=True)
    parser.add_argument("--components-root", required=True)
    args = parser.parse_args()
    try:
        plan = create_install_plan(package_path=args.package, signature_path=args.signature,
            package_trust_store=args.package_trust_store, attestation_path=args.attestation,
            build_trust_store=args.build_trust_store, components_root=args.components_root)
    except (InstallPlanError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    print("Plan only: no files written, permissions granted, component installed, or code activated.")
    return 0

if __name__ == "__main__": raise SystemExit(main())