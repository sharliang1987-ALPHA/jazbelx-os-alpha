"""Verify detached Ed25519 signatures for ALPHA component packages.

Requires OpenSSL 3.x. This module verifies; it never installs, activates, or executes a package.
The detached signature binds the exact package bytes and the canonical manifest bytes.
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
from alpha_component_package_inspector import inspect_package, PackageInspectionError

MAX_TRUST_STORE = 256 * 1024
MAX_SIGNATURE_FILE = 16 * 1024
DOMAIN = b"ALPHA-COMPONENT-PACKAGE-SIGNATURE-V1\\n"

class SignatureError(ValueError):
    pass

def _json_no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result: raise SignatureError("Duplicate JSON key: " + key)
        result[key] = value
    return result

def _load_json(path, limit):
    p = Path(path).expanduser()
    if p.is_symlink() or not p.is_file() or p.stat().st_size > limit:
        raise SignatureError("Expected bounded regular non-symlink file: " + p.name)
    try: return json.loads(p.read_text(encoding="utf-8"), object_pairs_hook=_json_no_duplicates)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc: raise SignatureError("Invalid JSON: " + p.name) from exc

def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""): digest.update(chunk)
    return digest.hexdigest()

def _openssl(args, *, input_data=None):
    try:
        result = subprocess.run(["openssl", *args], input=input_data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                check=False, timeout=15, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SignatureError("OpenSSL verification could not run safely.") from exc
    if result.returncode != 0:
        raise SignatureError("OpenSSL rejected the signature or key material.")
    return result.stdout

def _key_fingerprint(public_key_path):
    der = _openssl(["pkey", "-pubin", "-in", str(public_key_path), "-outform", "DER"])
    if not der or len(der) > 16 * 1024: raise SignatureError("Public key encoding is invalid.")
    return hashlib.sha256(der).hexdigest()

def verify_package_signature(package_path, signature_path, trust_store_path):
    package = Path(package_path).expanduser()
    signature_file = Path(signature_path).expanduser()
    if package.is_symlink() or not package.is_file(): raise SignatureError("Package must be a regular non-symlink file.")
    try:
        inspection = inspect_package(str(package))
    except (PackageInspectionError, OSError, ValueError) as exc:
        raise SignatureError("Package failed structural inspection.") from exc
    if inspection.get("status") != "STRUCTURALLY_VALID_UNTRUSTED":
        raise SignatureError("Package is not structurally valid.")
    envelope = _load_json(signature_file, MAX_SIGNATURE_FILE)
    trust_path = Path(trust_store_path).expanduser()
    trust = _load_json(trust_path, MAX_TRUST_STORE)
    trust_stat = trust_path.stat()
    if trust_stat.st_uid not in {0, os.getuid()} or trust_stat.st_mode & 0o022:
        raise SignatureError("Trust store must be owned by root/current user and not group/world writable.")
    if not isinstance(envelope, dict) or type(envelope.get("schema_version")) is not int or envelope.get("schema_version") != 1:
        raise SignatureError("Unsupported signature envelope.")
    if not isinstance(trust, dict) or type(trust.get("schema_version")) is not int or trust.get("schema_version") != 1 or not isinstance(trust.get("keys"), list):
        raise SignatureError("Unsupported trust store.")
    required = {"schema_version", "algorithm", "key_id", "package_sha256", "manifest_sha256", "signature_base64"}
    if set(envelope) != required: raise SignatureError("Signature envelope fields are incomplete or unexpected.")
    if envelope["algorithm"] != "Ed25519": raise SignatureError("Only Ed25519 signatures are supported.")
    key_id = envelope["key_id"]
    if not isinstance(key_id, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}", key_id):
        raise SignatureError("Invalid signing key ID.")
    package_digest = _sha256_file(package)
    if envelope["package_sha256"] != package_digest: raise SignatureError("Package digest does not match signature envelope.")
    try:
        import zipfile
        with zipfile.ZipFile(package, "r") as archive:
            manifest = archive.read("META/manifest.json")
    except (OSError, KeyError, zipfile.BadZipFile) as exc:
        raise SignatureError("Cannot read package manifest for signature binding.") from exc
    manifest_digest = hashlib.sha256(manifest).hexdigest()
    if envelope["manifest_sha256"] != manifest_digest: raise SignatureError("Manifest digest does not match signature envelope.")
    matches = [entry for entry in trust["keys"] if isinstance(entry, dict) and entry.get("key_id") == key_id]
    if len(matches) != 1: raise SignatureError("Signing key is absent or ambiguous in trust store.")
    entry = matches[0]
    if entry.get("status") != "trusted": raise SignatureError("Signing key is not currently trusted or has been revoked.")
    key_path_value = entry.get("public_key_path")
    trust_root_value = trust.get("key_directory")
    if not isinstance(key_path_value, str) or not key_path_value or not isinstance(trust_root_value, str) or not trust_root_value:
        raise SignatureError("Trust store key paths are missing.")
    key_path = Path(key_path_value).expanduser()
    trust_root = Path(trust_root_value).expanduser()
    if key_path.is_symlink() or trust_root.is_symlink():
        raise SignatureError("Trust store key paths are invalid.")
    key_path = key_path.resolve(strict=True); trust_root = trust_root.resolve(strict=True)
    try: key_path.relative_to(trust_root)
    except ValueError as exc: raise SignatureError("Public key escapes trusted key directory.") from exc
    if not key_path.is_file() or not stat.S_ISREG(key_path.stat().st_mode): raise SignatureError("Public key is not a regular file.")
    if key_path.stat().st_size > 16 * 1024: raise SignatureError("Public key file is too large.")
    fingerprint = _key_fingerprint(key_path)
    if entry.get("sha256_der") != fingerprint: raise SignatureError("Trusted public-key fingerprint mismatch.")
    try: signature = base64.b64decode(envelope["signature_base64"], validate=True)
    except (ValueError, TypeError) as exc: raise SignatureError("Signature is not valid base64.") from exc
    if len(signature) != 64: raise SignatureError("Ed25519 signature must be exactly 64 bytes.")
    payload = DOMAIN + key_id.encode("ascii") + b"\\n" + package_digest.encode("ascii") + b"\\n" + manifest_digest.encode("ascii") + b"\\n"
    with tempfile.TemporaryDirectory(prefix="alpha-signature-") as directory:
        root = Path(directory)
        payload_path = root / "payload.bin"; signature_bin = root / "signature.bin"
        payload_path.write_bytes(payload); signature_bin.write_bytes(signature)
        os.chmod(payload_path, 0o600); os.chmod(signature_bin, 0o600)
        _openssl(["pkeyutl", "-verify", "-pubin", "-inkey", str(key_path), "-rawin",
                  "-in", str(payload_path), "-sigfile", str(signature_bin)])
    return {"status": "SIGNATURE_VALID", "key_id": key_id, "key_fingerprint_sha256": fingerprint,
            "package_sha256": package_digest, "manifest_sha256": manifest_digest,
            "algorithm": "Ed25519", "signature_verified": True, "install_permitted": False}

def main():
    parser = argparse.ArgumentParser(description="Verify a detached ALPHA package signature; never installs.")
    parser.add_argument("package"); parser.add_argument("--signature", required=True); parser.add_argument("--trust-store", required=True)
    args = parser.parse_args()
    try: result = verify_package_signature(args.package, args.signature, args.trust_store)
    except (SignatureError, OSError, ValueError) as exc: parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("Signature verification only: no installation, activation, execution or permission grant.")
    return 0

if __name__ == "__main__": raise SystemExit(main())