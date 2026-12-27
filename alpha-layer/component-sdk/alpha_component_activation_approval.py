"""Verify a distinct Ed25519 approval for one exact activation intent.

This verifier does not consume a nonce, update the active pointer, grant
capabilities, start services, or execute component code.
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

DOMAIN = b"ALPHA-COMPONENT-ACTIVATION-APPROVAL-V1\n"
MAX_RECORD_BYTES = 64 * 1024
MAX_TRUST_BYTES = 256 * 1024
MAX_KEY_BYTES = 16 * 1024
MAX_VALIDITY_SECONDS = 5 * 60
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
SHA_RE = re.compile(r"[0-9a-f]{64}\Z")


class ActivationApprovalError(ValueError):
    pass


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ActivationApprovalError("Duplicate JSON key: " + key)
        result[key] = value
    return result


def _read_json(path: str | Path, limit: int, label: str) -> tuple[dict, bytes, Path]:
    target = Path(path).expanduser()
    if target.is_symlink() or not target.is_file():
        raise ActivationApprovalError(label + " must be a regular non-symlink file.")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(target, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ActivationApprovalError(label + " is not a bounded regular file.")
        chunks, total = [], 0
        while True:
            chunk = os.read(fd, min(65536, limit + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > limit:
                raise ActivationApprovalError(label + " exceeds its size limit.")
        raw = b"".join(chunks)
    finally:
        os.close(fd)
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ActivationApprovalError(label + " is invalid UTF-8 JSON.") from exc
    if not isinstance(value, dict):
        raise ActivationApprovalError(label + " must be a JSON object.")
    return value, raw, target


def _openssl(args: list[str]) -> bytes:
    try:
        result = subprocess.run(
            ["openssl", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            check=False, timeout=15, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ActivationApprovalError("OpenSSL unavailable or timed out.") from exc
    if result.returncode != 0:
        raise ActivationApprovalError("Activation approval signature verification failed.")
    return result.stdout


def _intent_digest(intent: dict) -> str:
    if not isinstance(intent, dict) or intent.get("schema_version") != 1:
        raise ActivationApprovalError("Unsupported activation intent.")
    supplied = intent.get("activation_intent_sha256")
    if not isinstance(supplied, str) or not SHA_RE.fullmatch(supplied):
        raise ActivationApprovalError("Activation intent digest is missing or invalid.")
    body = dict(intent)
    body.pop("activation_intent_sha256", None)
    actual = hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    if actual != supplied:
        raise ActivationApprovalError("Activation intent contents no longer match its digest.")
    required = {
        "status": "ACTIVATION_REVIEW_REQUIRED",
        "activation_authorization_required": True,
        "activation_performed": False,
        "permissions_granted": False,
        "service_started": False,
        "code_executed": False,
    }
    if any(intent.get(key) is not value for key, value in required.items()):
        raise ActivationApprovalError("Activation intent is not in a reviewable inactive state.")
    for field in ("transaction_id", "component_id", "version", "active_pointer_path"):
        if not isinstance(intent.get(field), str) or not intent[field]:
            raise ActivationApprovalError("Activation intent is missing " + field + ".")
    for field in ("plan_sha256", "artifact_sha256", "target_pointer_sha256"):
        if not isinstance(intent.get(field), str) or not SHA_RE.fullmatch(intent[field]):
            raise ActivationApprovalError("Activation intent has an invalid " + field + ".")
    pointer_digest = intent.get("expected_active_pointer_sha256")
    if pointer_digest is not None and (not isinstance(pointer_digest, str) or not SHA_RE.fullmatch(pointer_digest)):
        raise ActivationApprovalError("Activation intent has an invalid expected active-pointer digest.")
    if type(intent.get("expected_active_generation")) is not int or intent["expected_active_generation"] < 0:
        raise ActivationApprovalError("Activation intent generation is invalid.")
    target = intent.get("target_pointer")
    target_fields = {"schema_version", "component_id", "version", "artifact_sha256", "generation"}
    if (not isinstance(target, dict) or set(target) != target_fields or
            type(target.get("schema_version")) is not int or target["schema_version"] != 1 or
            type(target.get("generation")) is not int or
            target.get("generation") != intent["expected_active_generation"] + 1 or
            target.get("component_id") != intent["component_id"] or
            target.get("version") != intent["version"] or
            target.get("artifact_sha256") != intent["artifact_sha256"]):
        raise ActivationApprovalError("Activation target generation or identity is invalid.")
    target_canonical = json.dumps(target, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if hashlib.sha256(target_canonical).hexdigest() != intent["target_pointer_sha256"]:
        raise ActivationApprovalError("Activation target pointer digest does not match its contents.")
    return actual


def verify_activation_approval(intent: dict, approval_path: str | Path,
                               trust_store_path: str | Path,
                               *, now: int | None = None) -> dict:
    intent_digest = _intent_digest(intent)
    approval, _, _ = _read_json(approval_path, MAX_RECORD_BYTES, "Activation approval")
    expected = {
        "schema_version", "algorithm", "decision", "key_id", "approval_id",
        "intent_sha256", "transaction_id", "component_id", "version",
        "artifact_sha256", "expected_active_generation",
        "expected_active_pointer_sha256", "target_pointer_sha256",
        "issued_at", "expires_at", "nonce", "signature_base64",
    }
    if set(approval) != expected:
        raise ActivationApprovalError("Activation approval fields are missing or unexpected.")
    if type(approval["schema_version"]) is not int or approval["schema_version"] != 1:
        raise ActivationApprovalError("Unsupported activation approval schema.")
    if approval["algorithm"] != "Ed25519" or approval["decision"] != "approve":
        raise ActivationApprovalError("Only explicit Ed25519 activation approval is accepted.")
    for field in ("key_id", "approval_id", "nonce"):
        if not isinstance(approval[field], str) or not ID_RE.fullmatch(approval[field]):
            raise ActivationApprovalError("Invalid activation approval " + field + ".")
    bindings = {
        "intent_sha256": intent_digest,
        "transaction_id": intent["transaction_id"],
        "component_id": intent["component_id"],
        "version": intent["version"],
        "artifact_sha256": intent["artifact_sha256"],
        "expected_active_generation": intent["expected_active_generation"],
        "expected_active_pointer_sha256": intent["expected_active_pointer_sha256"],
        "target_pointer_sha256": intent["target_pointer_sha256"],
    }
    for field, expected_value in bindings.items():
        if approval[field] != expected_value:
            raise ActivationApprovalError("Activation approval does not match " + field + ".")
    issued, expires = approval["issued_at"], approval["expires_at"]
    if type(issued) is not int or type(expires) is not int:
        raise ActivationApprovalError("Activation approval timestamps must be integers.")
    current = int(time.time()) if now is None else now
    if issued > current + 30 or expires <= current or expires <= issued or expires - issued > MAX_VALIDITY_SECONDS:
        raise ActivationApprovalError("Activation approval is expired, future-dated, or exceeds five minutes.")

    trust, _, trust_path = _read_json(trust_store_path, MAX_TRUST_BYTES, "Activation trust store")
    trust_info = trust_path.stat()
    if trust_info.st_uid not in {0, os.getuid()} or trust_info.st_mode & 0o022:
        raise ActivationApprovalError("Activation trust store ownership or permissions are unsafe.")
    if type(trust.get("schema_version")) is not int or trust["schema_version"] != 1:
        raise ActivationApprovalError("Unsupported activation trust-store schema.")
    if not isinstance(trust.get("keys"), list) or not isinstance(trust.get("key_directory"), str):
        raise ActivationApprovalError("Activation trust store is incomplete.")
    matches = [entry for entry in trust["keys"] if isinstance(entry, dict) and entry.get("key_id") == approval["key_id"]]
    if len(matches) != 1:
        raise ActivationApprovalError("Activation key is absent or ambiguous.")
    entry = matches[0]
    if entry.get("status") != "trusted" or entry.get("usage") != "component-activation-approval":
        raise ActivationApprovalError("Key is not trusted for component activation approvals.")
    key_value = entry.get("public_key_path")
    if not isinstance(key_value, str):
        raise ActivationApprovalError("Activation public-key path is missing.")
    key_path, key_root = Path(key_value).expanduser(), Path(trust["key_directory"]).expanduser()
    if key_path.is_symlink() or key_root.is_symlink():
        raise ActivationApprovalError("Activation key paths may not be symbolic links.")
    key_cursor = Path(key_path.anchor)
    for part in key_path.parts[1:]:
        key_cursor = key_cursor / part
        if key_cursor.is_symlink():
            raise ActivationApprovalError("Activation public-key path contains a symbolic link.")
    root_cursor = Path(key_root.anchor)
    for part in key_root.parts[1:]:
        root_cursor = root_cursor / part
        if root_cursor.is_symlink() or not root_cursor.is_dir():
            raise ActivationApprovalError("Trusted key directory contains an unsafe path component.")
    key_path, key_root = key_path.resolve(strict=True), key_root.resolve(strict=True)
    try:
        key_path.relative_to(key_root)
    except ValueError as exc:
        raise ActivationApprovalError("Activation key escapes the trusted key directory.") from exc
    root_info = key_root.stat()
    key_info = key_path.stat()
    if (not stat.S_ISDIR(root_info.st_mode) or root_info.st_mode & 0o022 or
            root_info.st_uid not in {0, os.getuid()}):
        raise ActivationApprovalError("Trusted key directory ownership or permissions are unsafe.")
    if (not stat.S_ISREG(key_info.st_mode) or key_info.st_size > MAX_KEY_BYTES or
            key_info.st_mode & 0o022 or key_info.st_uid not in {0, os.getuid()}):
        raise ActivationApprovalError("Activation public key ownership or permissions are unsafe.")
    der = _openssl(["pkey", "-pubin", "-in", str(key_path), "-outform", "DER"])
    fingerprint = hashlib.sha256(der).hexdigest()
    if entry.get("sha256_der") != fingerprint:
        raise ActivationApprovalError("Activation public-key fingerprint mismatch.")
    try:
        signature = base64.b64decode(approval["signature_base64"], validate=True)
    except (ValueError, TypeError) as exc:
        raise ActivationApprovalError("Activation signature is not valid base64.") from exc
    if len(signature) != 64:
        raise ActivationApprovalError("Ed25519 signature must be exactly 64 bytes.")
    signed_fields = {key: value for key, value in approval.items() if key != "signature_base64"}
    signed_digest = hashlib.sha256(
        json.dumps(signed_fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    payload = DOMAIN + approval["key_id"].encode("ascii") + b"\n" + signed_digest.encode("ascii") + b"\n"
    with tempfile.TemporaryDirectory(prefix="alpha-activation-approval-") as directory:
        root = Path(directory)
        message, sig = root / "message", root / "signature"
        message.write_bytes(payload)
        sig.write_bytes(signature)
        os.chmod(message, 0o600)
        os.chmod(sig, 0o600)
        _openssl(["pkeyutl", "-verify", "-pubin", "-inkey", str(key_path),
                  "-rawin", "-in", str(message), "-sigfile", str(sig)])
    return {
        "status": "ACTIVATION_APPROVAL_SIGNATURE_VALID",
        "approval_id": approval["approval_id"],
        "key_id": approval["key_id"],
        "key_fingerprint_sha256": fingerprint,
        "intent_sha256": intent_digest,
        "nonce": approval["nonce"],
        "expires_at": expires,
        "approval_signature_verified": True,
        "nonce_consumed": False,
        "active_pointer_changed": False,
        "permissions_granted": False,
        "service_started": False,
        "code_executed": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify ALPHA activation approval only; never activates.")
    parser.add_argument("intent_json")
    parser.add_argument("--approval", required=True)
    parser.add_argument("--trust-store", required=True)
    args = parser.parse_args()
    try:
        intent, _, _ = _read_json(args.intent_json, MAX_RECORD_BYTES, "Activation intent")
        result = verify_activation_approval(intent, args.approval, args.trust_store)
    except (ActivationApprovalError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("Verification only: nonce not consumed; active pointer unchanged; no permissions granted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
