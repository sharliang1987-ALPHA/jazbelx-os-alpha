"""Strict BUILD EXECUTION ADMISSION v1 verification boundary.

This validates the envelope and delegates Ed25519 to authenticated platform
trust. It never owns keys, consumes nonces, enforces isolation, or launches code.
"""
from __future__ import annotations
from dataclasses import dataclass
import base64
import binascii
import json
import re
from typing import Mapping, Protocol

DOMAIN = b"JAZBELX-ALPHA-BUILD-EXECUTION-ADMISSION-V1\0"
MAX_ENVELOPE_BYTES = 65536
MAX_VALIDITY_SECONDS = 300
HEX64 = re.compile(r"^[0-9a-f]{64}$")
IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
CAPABILITY = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$")
OUTPUT_PATH = re.compile(r"^[A-Za-z0-9._/-]+$")


class AdmissionError(ValueError):
    """Malformed, stale, mismatched, or unverifiable admission."""


class GuardianSignatureVerifier(Protocol):
    def verify_guardian_signature(
        self, authority_id: str, key_id: str, algorithm: str,
        domain_separated_message: bytes, signature: bytes,
    ) -> bool: ...


@dataclass(frozen=True)
class VerifiedAdmissionEnvelope:
    """Signature verified only; not a permit and nonce is not consumed."""
    admission_id: str
    request_sha256: str
    nonce: str
    authority_id: str
    key_id: str
    signed_message: bytes
    signature: bytes
    envelope: Mapping[str, object]
    signature_verified: bool = True
    nonce_consumed: bool = False
    execution_authorized: bool = False


def _pairs_no_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise AdmissionError("duplicate JSON key: " + key)
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise AdmissionError("invalid JSON numeric constant: " + value)


def _object(value: object, keys: set[str], label: str) -> dict[str, object]:
    if not isinstance(value, dict) or set(value) != keys:
        raise AdmissionError(label + " fields do not match admission v1")
    return value


def _identifier(value: object, label: str) -> str:
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise AdmissionError("invalid " + label)
    return value


def _digest(value: object, label: str) -> str:
    if not isinstance(value, str) or not HEX64.fullmatch(value):
        raise AdmissionError("invalid " + label)
    return value


def _integer(value: object, label: str, minimum: int, maximum: int | None = None) -> int:
    if type(value) is not int or value < minimum or (maximum is not None and value > maximum):
        raise AdmissionError("invalid " + label)
    return value


def _validate_shape(value: object) -> dict[str, object]:
    top = _object(value, {
        "schema_version", "decision", "admission_id", "request_sha256",
        "policy_revision", "authority", "issued_at", "expires_at", "nonce",
        "runtime", "toolchain", "resources", "workspace", "network",
        "capabilities", "artifact_policy", "signature_base64",
    }, "top-level")
    if type(top["schema_version"]) is not int or top["schema_version"] != 1 or top["decision"] != "admit":
        raise AdmissionError("unsupported admission version or decision")
    for key in ("admission_id", "policy_revision"):
        _identifier(top[key], key)
    _digest(top["request_sha256"], "request_sha256")
    if not isinstance(top["nonce"], str) or not HEX64.fullmatch(top["nonce"]) or top["nonce"] == "0" * 64:
        raise AdmissionError("invalid nonce")

    authority = _object(top["authority"], {"authority_id", "key_id", "algorithm"}, "authority")
    _identifier(authority["authority_id"], "authority_id")
    _identifier(authority["key_id"], "key_id")
    if authority["algorithm"] != "Ed25519":
        raise AdmissionError("unsupported signature algorithm")

    runtime = _object(top["runtime"], {"binary_sha256", "protocol_version", "isolation_profile_id", "evidence_sha256"}, "runtime")
    _digest(runtime["binary_sha256"], "runtime.binary_sha256")
    _digest(runtime["evidence_sha256"], "runtime.evidence_sha256")
    if type(runtime["protocol_version"]) is not int or runtime["protocol_version"] != 1:
        raise AdmissionError("unsupported runtime protocol")
    _identifier(runtime["isolation_profile_id"], "runtime.isolation_profile_id")

    toolchain = _object(top["toolchain"], {"name", "version", "target_triple", "executable_sha256", "sysroot_sha256", "archive_sha256"}, "toolchain")
    for key in ("name", "version"):
        _identifier(toolchain[key], "toolchain." + key)
    if not isinstance(toolchain["target_triple"], str) or not 1 <= len(toolchain["target_triple"]) <= 128:
        raise AdmissionError("invalid toolchain.target_triple")
    for key in ("executable_sha256", "sysroot_sha256", "archive_sha256"):
        _digest(toolchain[key], "toolchain." + key)

    resources = _object(top["resources"], {"cpu_quota_micros", "memory_max_bytes", "pids_max", "wall_time_seconds", "workspace_max_bytes"}, "resources")
    _integer(resources["cpu_quota_micros"], "cpu_quota_micros", 1000, 100_000_000)
    _integer(resources["memory_max_bytes"], "memory_max_bytes", 16_777_216)
    _integer(resources["pids_max"], "pids_max", 1, 65_536)
    _integer(resources["wall_time_seconds"], "wall_time_seconds", 1, 86_400)
    _integer(resources["workspace_max_bytes"], "workspace_max_bytes", 1_048_576)

    workspace = _object(top["workspace"], {"workspace_id", "source_sha256", "output_policy_id"}, "workspace")
    _identifier(workspace["workspace_id"], "workspace_id")
    _identifier(workspace["output_policy_id"], "output_policy_id")
    _digest(workspace["source_sha256"], "workspace.source_sha256")

    network = _object(top["network"], {"enabled", "egress_profile"}, "network")
    if network != {"enabled": False, "egress_profile": "none"}:
        raise AdmissionError("network must remain disabled")

    capabilities = top["capabilities"]
    if not isinstance(capabilities, list) or len(capabilities) > 64:
        raise AdmissionError("invalid capabilities")
    if any(not isinstance(item, str) or len(item) > 128 or not CAPABILITY.fullmatch(item) for item in capabilities):
        raise AdmissionError("invalid capability entry")
    if len(set(capabilities)) != len(capabilities):
        raise AdmissionError("duplicate capability")

    artifact = _object(top["artifact_policy"], {"max_artifact_bytes", "max_files", "allowed_relative_paths"}, "artifact_policy")
    _integer(artifact["max_artifact_bytes"], "max_artifact_bytes", 1)
    _integer(artifact["max_files"], "max_files", 1, 4096)
    paths = artifact["allowed_relative_paths"]
    if not isinstance(paths, list) or len(paths) > 256:
        raise AdmissionError("invalid artifact paths")
    if any(not isinstance(p, str) or not 1 <= len(p) <= 512 or not OUTPUT_PATH.fullmatch(p)
           or p.startswith("/") or any(part == ".." for part in p.split("/")) for p in paths):
        raise AdmissionError("unsafe artifact output path")
    if len(set(paths)) != len(paths):
        raise AdmissionError("duplicate artifact output path")

    encoded = top["signature_base64"]
    if not isinstance(encoded, str) or len(encoded) != 88:
        raise AdmissionError("invalid signature encoding")
    try:
        signature = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise AdmissionError("invalid signature encoding") from exc
    if len(signature) != 64 or base64.b64encode(signature).decode("ascii") != encoded:
        raise AdmissionError("non-canonical Ed25519 signature encoding")
    return top


REQUIRED_BINDINGS = frozenset({
    "request_sha256", "policy_revision",
    "runtime.binary_sha256", "runtime.protocol_version",
    "runtime.isolation_profile_id", "runtime.evidence_sha256",
    "toolchain.name", "toolchain.version", "toolchain.target_triple",
    "toolchain.executable_sha256", "toolchain.sysroot_sha256", "toolchain.archive_sha256",
    "resources.cpu_quota_micros", "resources.memory_max_bytes", "resources.pids_max",
    "resources.wall_time_seconds", "resources.workspace_max_bytes",
    "workspace.workspace_id", "workspace.source_sha256", "workspace.output_policy_id",
    "network.enabled", "network.egress_profile", "capabilities",
    "artifact_policy.max_artifact_bytes", "artifact_policy.max_files",
    "artifact_policy.allowed_relative_paths",
})


def _path_value(envelope: Mapping[str, object], dotted_path: str) -> object:
    current: object = envelope
    for part in dotted_path.split("."):
        if not isinstance(current, dict) or part not in current:
            raise AdmissionError("missing expected binding: " + dotted_path)
        current = current[part]
    return current


def verify_admission_envelope(
    raw: bytes, *, expected_bindings: Mapping[str, object], now_unix: int,
    trust_provider: GuardianSignatureVerifier | None,
) -> VerifiedAdmissionEnvelope:
    """Verify signature and live bindings; never consumes nonce or permits execution.

    expected_bindings maps dotted envelope paths to independently measured values.
    The provider must be supplied by authenticated platform composition. No local
    key store or cryptographic fallback is created here.
    """
    if not isinstance(raw, bytes) or not 1 <= len(raw) <= MAX_ENVELOPE_BYTES:
        raise AdmissionError("admission envelope size is invalid")
    if type(now_unix) is not int or now_unix <= 0:
        raise AdmissionError("trusted current time is unavailable")
    try:
        decoded = json.loads(raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_pairs_no_duplicates, parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AdmissionError("admission is not valid UTF-8 JSON") from exc
    envelope = _validate_shape(decoded)
    issued = _integer(envelope["issued_at"], "issued_at", 1)
    expires = _integer(envelope["expires_at"], "expires_at", 2)
    if issued > now_unix or expires <= now_unix or expires <= issued:
        raise AdmissionError("admission is not currently valid")
    if expires - issued > MAX_VALIDITY_SECONDS:
        raise AdmissionError("admission validity exceeds five minutes")
    if set(expected_bindings) != REQUIRED_BINDINGS:
        raise AdmissionError("complete independent admission bindings are required")
    for path, expected in expected_bindings.items():
        if _path_value(envelope, path) != expected:
            raise AdmissionError("admission binding mismatch: " + path)

    unsigned = dict(envelope)
    encoded = unsigned.pop("signature_base64")
    canonical = json.dumps(unsigned, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False).encode("utf-8")
    signed_message = DOMAIN + canonical
    signature = base64.b64decode(encoded, validate=True)
    authority = envelope["authority"]
    assert isinstance(authority, dict)
    if trust_provider is None:
        raise AdmissionError("authenticated Guardian signature provider unavailable")
    try:
        accepted = trust_provider.verify_guardian_signature(
            authority["authority_id"], authority["key_id"], authority["algorithm"],
            signed_message, signature)
    except Exception as exc:
        raise AdmissionError("Guardian signature verification unavailable") from exc
    if accepted is not True:
        raise AdmissionError("Guardian signature rejected")
    return VerifiedAdmissionEnvelope(
        admission_id=envelope["admission_id"], request_sha256=envelope["request_sha256"],
        nonce=envelope["nonce"], authority_id=authority["authority_id"],
        key_id=authority["key_id"], signed_message=signed_message,
        signature=signature, envelope=envelope)
