"""Verify independently signed BUILD ENGINE provenance for ALPHA packages.

This module verifies evidence; it never installs, activates, or executes components.
"""
from __future__ import annotations
import argparse
import base64
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
from pathlib import Path
import zipfile
from alpha_component_package_inspector import inspect_package, PackageInspectionError

DOMAIN = b"ALPHA-BUILD-PROVENANCE-V1\\n"
MAX_RECORD_BYTES = 1024 * 1024
MAX_TRUST_BYTES = 256 * 1024
MAX_SIGNATURE_BYTES = 16 * 1024
REQUIRED_BUILD_FIELDS = {
    "schema_version", "component_id", "version", "source_sha256",
    "artifact_sha256", "target_triple", "abi_profile_sha256",
    "toolchain_sha256", "build_executed", "isolation_verified",
    "toolchain_verified", "build_id", "builder_id", "runtime_sha256",
    "isolation_profile_id", "network_policy", "dependency_lock_sha256",
    "started_at", "finished_at", "exit_code", "tests_passed", "tests_failed",
}

class ProvenanceError(ValueError):
    pass

def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result: raise ProvenanceError("Duplicate JSON key: " + key)
        result[key] = value
    return result

def _load_json_bytes(raw, label):
    try: value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc: raise ProvenanceError("Invalid " + label + " JSON.") from exc
    if not isinstance(value, dict): raise ProvenanceError(label + " must be a JSON object.")
    return value

def _read_file(path, limit):
    p = Path(path).expanduser()
    if p.is_symlink() or not p.is_file() or p.stat().st_size > limit:
        raise ProvenanceError("Expected bounded regular non-symlink file: " + p.name)
    return p.read_bytes()

def _openssl(args):
    try:
        result = subprocess.run(["openssl", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            check=False, timeout=15, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired) as exc: raise ProvenanceError("OpenSSL unavailable or timed out.") from exc
    if result.returncode != 0: raise ProvenanceError("BUILD ENGINE provenance signature rejected.")
    return result.stdout

def _fingerprint(key_path):
    der = _openssl(["pkey", "-pubin", "-in", str(key_path), "-outform", "DER"])
    if not der or len(der) > 16 * 1024: raise ProvenanceError("Invalid attestation public key.")
    return hashlib.sha256(der).hexdigest()

def _sha(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ProvenanceError("Invalid " + label + " SHA-256.")
    return value

def verify_build_provenance(package_path, attestation_path, trust_store_path):
    try: inspection = inspect_package(str(package_path))
    except (PackageInspectionError, OSError, ValueError) as exc: raise ProvenanceError("Package failed structural inspection.") from exc
    package_manifest = inspection["manifest"]
    with zipfile.ZipFile(package_path, "r") as archive:
        record_raw = archive.read("evidence/build_record.json")
    if len(record_raw) > MAX_RECORD_BYTES: raise ProvenanceError("Build record exceeds size limit.")
    record = _load_json_bytes(record_raw, "build record")
    if not REQUIRED_BUILD_FIELDS.issubset(record):
        raise ProvenanceError("Build record is legacy or incomplete; authenticated provenance is required.")
    for key in ("component_id", "version", "source_sha256", "artifact_sha256", "target_triple", "abi_profile_sha256", "toolchain_sha256"):
        if record.get(key) != package_manifest.get(key): raise ProvenanceError("Build record does not match package: " + key)
    for key in ("runtime_sha256", "dependency_lock_sha256"): _sha(record.get(key), key)
    if type(record["schema_version"]) is not int or record["schema_version"] != 2 or record["build_executed"] is not True or record["isolation_verified"] is not True or record["toolchain_verified"] is not True:
        raise ProvenanceError("Build record does not prove an isolated successful build.")
    if record["network_policy"] != "deny" or type(record["exit_code"]) is not int or record["exit_code"] != 0:
        raise ProvenanceError("Build network policy or exit status is unacceptable.")
    if type(record["tests_passed"]) is not int or record["tests_passed"] < 0 or type(record["tests_failed"]) is not int or record["tests_failed"] != 0:
        raise ProvenanceError("Build test results are invalid or include failures.")
    if not isinstance(record["build_id"], str) or not re.fullmatch(r"[A-Za-z0-9._-]{8,128}", record["build_id"]):
        raise ProvenanceError("Invalid build ID.")
    if not isinstance(record["builder_id"], str) or not re.fullmatch(r"[A-Za-z0-9._-]{2,64}", record["builder_id"]):
        raise ProvenanceError("Invalid builder identity.")
    if not isinstance(record["isolation_profile_id"], str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,63}", record["isolation_profile_id"]):
        raise ProvenanceError("Invalid isolation profile ID.")
    if type(record["started_at"]) is not int or type(record["finished_at"]) is not int or record["started_at"] <= 0 or record["finished_at"] < record["started_at"]:
        raise ProvenanceError("Invalid build timestamps.")
    attestation = _load_json_bytes(_read_file(attestation_path, MAX_SIGNATURE_BYTES), "attestation")
    expected = {"schema_version", "algorithm", "key_id", "build_record_sha256", "signature_base64"}
    if set(attestation) != expected or attestation.get("schema_version") != 1 or attestation.get("algorithm") != "Ed25519":
        raise ProvenanceError("Unsupported or malformed build attestation.")
    record_digest = hashlib.sha256(record_raw).hexdigest()
    if attestation["build_record_sha256"] != record_digest: raise ProvenanceError("Attestation does not bind exact build record bytes.")
    key_id = attestation["key_id"]
    if not isinstance(key_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", key_id):
        raise ProvenanceError("Invalid attestation key ID.")
    trust = _load_json_bytes(_read_file(trust_store_path, MAX_TRUST_BYTES), "trust store")
    if type(trust.get("schema_version")) is not int or trust.get("schema_version") != 1 or not isinstance(trust.get("keys"), list): raise ProvenanceError("Invalid trust store.")
    trust_path = Path(trust_store_path).expanduser()
    trust_stat = trust_path.stat()
    if trust_stat.st_uid not in {0, os.getuid()} or trust_stat.st_mode & 0o022:
        raise ProvenanceError("Trust store ownership or permissions are unsafe.")
    matches = [entry for entry in trust["keys"] if isinstance(entry, dict) and entry.get("key_id") == key_id]
    if len(matches) != 1: raise ProvenanceError("Attestation key is absent or ambiguous.")
    entry = matches[0]
    if entry.get("status") != "trusted" or entry.get("usage") != "build-attestation":
        raise ProvenanceError("Key is not trusted specifically for BUILD ENGINE attestations.")
    key_value, root_value = entry.get("public_key_path"), trust.get("key_directory")
    if not isinstance(key_value, str) or not isinstance(root_value, str): raise ProvenanceError("Trust key paths are missing.")
    key_path, key_root = Path(key_value).expanduser(), Path(root_value).expanduser()
    if key_path.is_symlink() or key_root.is_symlink(): raise ProvenanceError("Trust key paths may not be symlinks.")
    key_path, key_root = key_path.resolve(strict=True), key_root.resolve(strict=True)
    try: key_path.relative_to(key_root)
    except ValueError as exc: raise ProvenanceError("Attestation key escapes trust directory.") from exc
    if not key_path.is_file() or not stat.S_ISREG(key_path.stat().st_mode) or key_path.stat().st_size > 16 * 1024:
        raise ProvenanceError("Attestation key file is invalid.")
    fingerprint = _fingerprint(key_path)
    if entry.get("sha256_der") != fingerprint: raise ProvenanceError("Attestation key fingerprint mismatch.")
    try: signature = base64.b64decode(attestation["signature_base64"], validate=True)
    except (ValueError, TypeError) as exc: raise ProvenanceError("Invalid signature encoding.") from exc
    if len(signature) != 64: raise ProvenanceError("Ed25519 signature must be 64 bytes.")
    payload = DOMAIN + key_id.encode("ascii") + b"\\n" + record_digest.encode("ascii") + b"\\n"
    with tempfile.TemporaryDirectory(prefix="alpha-build-attestation-") as directory:
        root = Path(directory); message = root / "message"; sig = root / "signature"
        message.write_bytes(payload); sig.write_bytes(signature)
        os.chmod(message, 0o600); os.chmod(sig, 0o600)
        _openssl(["pkeyutl", "-verify", "-pubin", "-inkey", str(key_path), "-rawin", "-in", str(message), "-sigfile", str(sig)])
    return {"status": "BUILD_PROVENANCE_VERIFIED", "build_id": record["build_id"],
        "builder_id": record["builder_id"], "isolation_profile_id": record["isolation_profile_id"],
        "build_record_sha256": record_digest, "attestation_key_id": key_id,
        "attestation_key_fingerprint_sha256": fingerprint, "provenance_signature_verified": True,
        "package_signature_verified": False, "install_permitted": False}

def main():
    parser = argparse.ArgumentParser(description="Verify signed BUILD ENGINE provenance; never installs.")
    parser.add_argument("package"); parser.add_argument("--attestation", required=True); parser.add_argument("--trust-store", required=True)
    args = parser.parse_args()
    try: result = verify_build_provenance(args.package, args.attestation, args.trust_store)
    except (ProvenanceError, OSError, ValueError) as exc: parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("Provenance verification only: no installation, activation, execution or permission grant.")
    return 0

if __name__ == "__main__": raise SystemExit(main())