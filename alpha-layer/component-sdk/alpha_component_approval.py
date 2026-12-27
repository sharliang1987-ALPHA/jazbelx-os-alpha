"""Verify human/admin approval bound to one exact ALPHA install plan.

Verification is stateless and never grants permissions or performs installation.
The future transaction journal must consume approval nonces exactly once.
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
import time
from pathlib import Path

DOMAIN = b"ALPHA-COMPONENT-APPROVAL-V1\n"
MAX_APPROVAL_BYTES = 64 * 1024
MAX_TRUST_BYTES = 256 * 1024
MAX_KEY_BYTES = 16 * 1024
MAX_VALIDITY_SECONDS = 15 * 60
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
SHA_RE = re.compile(r"[0-9a-f]{64}\Z")
CAPABILITY_RE = re.compile(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*\Z")


class ApprovalError(ValueError):
    pass


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ApprovalError("Duplicate JSON key: " + key)
        result[key] = value
    return result


def _json_file(path: str | Path, limit: int, label: str) -> tuple[dict, bytes, Path]:
    target = Path(path).expanduser()
    if target.is_symlink() or not target.is_file():
        raise ApprovalError(label + " must be a regular non-symlink file.")
    info = target.stat()
    if info.st_size > limit:
        raise ApprovalError(label + " exceeds its size limit.")
    raw = target.read_bytes()
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ApprovalError(label + " is invalid UTF-8 JSON.") from exc
    if not isinstance(value, dict):
        raise ApprovalError(label + " must be a JSON object.")
    return value, raw, target


def _openssl(args: list[str]) -> bytes:
    try:
        result = subprocess.run(
            ["openssl", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            check=False, timeout=15, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ApprovalError("OpenSSL unavailable or timed out.") from exc
    if result.returncode != 0:
        raise ApprovalError("Approval signature verification failed.")
    return result.stdout


def _fingerprint(path: Path) -> str:
    der = _openssl(["pkey", "-pubin", "-in", str(path), "-outform", "DER"])
    if not der or len(der) > MAX_KEY_BYTES:
        raise ApprovalError("Approval public key is invalid.")
    return hashlib.sha256(der).hexdigest()


def _canonical_plan_digest(plan: dict) -> str:
    if not isinstance(plan, dict) or type(plan.get("schema_version")) is not int or plan.get("schema_version") != 1:
        raise ApprovalError("Unsupported install plan.")
    supplied = plan.get("plan_sha256")
    if not isinstance(supplied, str) or not SHA_RE.fullmatch(supplied):
        raise ApprovalError("Install plan digest is missing or invalid.")
    body = dict(plan)
    body.pop("plan_sha256", None)
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    actual = hashlib.sha256(canonical).hexdigest()
    if actual != supplied:
        raise ApprovalError("Install plan contents no longer match plan_sha256.")
    return actual


def verify_component_approval(plan: dict, approval_path: str | Path,
                              trust_store_path: str | Path, *, now: int | None = None) -> dict:
    plan_digest = _canonical_plan_digest(plan)
    if plan.get("status") != "READY_FOR_AUTHORIZED_TRANSACTION_REVIEW":
        raise ApprovalError("Plan is not in the reviewable state.")
    approval, _, _ = _json_file(approval_path, MAX_APPROVAL_BYTES, "Approval record")
    expected = {
        "schema_version", "algorithm", "decision", "key_id", "approval_id",
        "plan_sha256", "component_id", "version", "capabilities",
        "issued_at", "expires_at", "nonce", "signature_base64",
    }
    if set(approval) != expected:
        raise ApprovalError("Approval record fields are missing or unexpected.")
    if type(approval["schema_version"]) is not int or approval["schema_version"] != 1:
        raise ApprovalError("Unsupported approval schema.")
    if approval["algorithm"] != "Ed25519" or approval["decision"] != "approve":
        raise ApprovalError("Only explicit Ed25519 approval decisions are accepted.")
    for field in ("key_id", "approval_id", "nonce"):
        if not isinstance(approval[field], str) or not ID_RE.fullmatch(approval[field]):
            raise ApprovalError("Invalid approval " + field + ".")
    if approval["plan_sha256"] != plan_digest:
        raise ApprovalError("Approval is not bound to this exact install plan.")
    if approval["component_id"] != plan.get("component_id") or approval["version"] != plan.get("version"):
        raise ApprovalError("Approval component identity/version mismatch.")
    capabilities = approval["capabilities"]
    if not isinstance(capabilities, list) or len(capabilities) > 64:
        raise ApprovalError("Invalid approved capability list.")
    if any(not isinstance(item, str) or not CAPABILITY_RE.fullmatch(item) for item in capabilities):
        raise ApprovalError("Invalid capability identifier.")
    if len(set(capabilities)) != len(capabilities) or sorted(capabilities) != capabilities:
        raise ApprovalError("Capabilities must be unique and sorted.")
    requested = plan.get("permissions_requested")
    if not isinstance(requested, list) or any(not isinstance(item, str) or not CAPABILITY_RE.fullmatch(item) for item in requested):
        raise ApprovalError("Install plan capability request is invalid.")
    if len(set(requested)) != len(requested) or sorted(requested) != requested:
        raise ApprovalError("Install plan capability request is invalid.")
    if not set(capabilities).issubset(set(requested)):
        raise ApprovalError("Approval grants a capability not requested by the component.")
    issued, expires = approval["issued_at"], approval["expires_at"]
    if type(issued) is not int or type(expires) is not int:
        raise ApprovalError("Approval timestamps must be integer Unix seconds.")
    current = int(time.time()) if now is None else now
    if issued > current + 30 or expires <= current or expires <= issued or expires - issued > MAX_VALIDITY_SECONDS:
        raise ApprovalError("Approval is expired, future-dated, or exceeds the 15-minute validity limit.")

    trust, _, trust_path = _json_file(trust_store_path, MAX_TRUST_BYTES, "Approval trust store")
    trust_stat = trust_path.stat()
    if trust_stat.st_uid not in {0, os.getuid()} or trust_stat.st_mode & 0o022:
        raise ApprovalError("Approval trust store ownership or permissions are unsafe.")
    if type(trust.get("schema_version")) is not int or trust["schema_version"] != 1:
        raise ApprovalError("Unsupported approval trust-store schema.")
    if not isinstance(trust.get("keys"), list) or not isinstance(trust.get("key_directory"), str):
        raise ApprovalError("Approval trust store is incomplete.")
    matches = [item for item in trust["keys"] if isinstance(item, dict) and item.get("key_id") == approval["key_id"]]
    if len(matches) != 1:
        raise ApprovalError("Approval key is absent or ambiguous.")
    entry = matches[0]
    if entry.get("status") != "trusted" or entry.get("usage") != "component-approval":
        raise ApprovalError("Key is not trusted for component approvals.")
    key_value = entry.get("public_key_path")
    if not isinstance(key_value, str):
        raise ApprovalError("Approval public key path is missing.")
    key_path, key_root = Path(key_value).expanduser(), Path(trust["key_directory"]).expanduser()
    if key_path.is_symlink() or key_root.is_symlink():
        raise ApprovalError("Approval key path may not be a symbolic link.")
    key_path, key_root = key_path.resolve(strict=True), key_root.resolve(strict=True)
    try:
        key_path.relative_to(key_root)
    except ValueError as exc:
        raise ApprovalError("Approval key escapes the trusted key directory.") from exc
    key_info = key_path.stat()
    if not stat.S_ISREG(key_info.st_mode) or key_info.st_size > MAX_KEY_BYTES:
        raise ApprovalError("Approval public key is not a bounded regular file.")
    fingerprint = _fingerprint(key_path)
    if entry.get("sha256_der") != fingerprint:
        raise ApprovalError("Approval public-key fingerprint mismatch.")

    try:
        signature = base64.b64decode(approval["signature_base64"], validate=True)
    except (ValueError, TypeError) as exc:
        raise ApprovalError("Approval signature is not valid base64.") from exc
    if len(signature) != 64:
        raise ApprovalError("Ed25519 approval signature must be exactly 64 bytes.")
    signed_fields = {key: value for key, value in approval.items() if key != "signature_base64"}
    signed_digest = hashlib.sha256(
        json.dumps(signed_fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    payload = DOMAIN + approval["key_id"].encode("ascii") + b"\n" + signed_digest.encode("ascii") + b"\n"
    with tempfile.TemporaryDirectory(prefix="alpha-component-approval-") as directory:
        root = Path(directory)
        message, sig = root / "message", root / "signature"
        message.write_bytes(payload)
        sig.write_bytes(signature)
        os.chmod(message, 0o600)
        os.chmod(sig, 0o600)
        _openssl(["pkeyutl", "-verify", "-pubin", "-inkey", str(key_path),
                  "-rawin", "-in", str(message), "-sigfile", str(sig)])
    return {
        "status": "APPROVAL_SIGNATURE_VALID",
        "approval_id": approval["approval_id"],
        "key_id": approval["key_id"],
        "key_fingerprint_sha256": fingerprint,
        "plan_sha256": plan_digest,
        "approved_capabilities": capabilities,
        "nonce": approval["nonce"],
        "expires_at": expires,
        "approval_signature_verified": True,
        "nonce_consumed": False,
        "permissions_granted": False,
        "install_permitted": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify an ALPHA component approval; never installs or grants permissions.")
    parser.add_argument("plan_json")
    parser.add_argument("--approval", required=True)
    parser.add_argument("--trust-store", required=True)
    args = parser.parse_args()
    try:
        plan, _, _ = _json_file(args.plan_json, MAX_APPROVAL_BYTES, "Install plan")
        result = verify_component_approval(plan, args.approval, args.trust_store)
    except (ApprovalError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("Approval verification only: nonce not consumed; no permissions granted; no installation.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
