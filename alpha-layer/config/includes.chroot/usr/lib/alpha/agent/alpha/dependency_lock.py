"""Strict offline dependency lockfile validation; no downloads or installations."""
from __future__ import annotations
import hashlib
import json
import re
from dataclasses import dataclass

MAX_LOCK_BYTES = 1024 * 1024
MAX_PACKAGES = 512
MAX_HASHES_PER_PACKAGE = 16
NAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,212})$")
VERSION_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?(?:\.post[0-9]+)?(?:\.dev[0-9]+)?$")
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
WHEEL_RE = re.compile(r"^[A-Za-z0-9_.]+-[A-Za-z0-9_.]+-[A-Za-z0-9_.-]+-[A-Za-z0-9_.-]+-[A-Za-z0-9_.-]+\.whl$")
ALLOWED_SOURCE = "pypi.org"

@dataclass(frozen=True)
class LockedPackage:
    name: str
    normalized_name: str
    version: str
    wheel: str
    sha256s: tuple[str, ...]
    license: str
    source: str

@dataclass(frozen=True)
class DependencyLock:
    schema_version: int
    python: str
    packages: tuple[LockedPackage, ...]
    lock_sha256: str

class DependencyLockError(ValueError):
    pass

def _normalized_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()

def validate_dependency_lock(raw: bytes) -> DependencyLock:
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_LOCK_BYTES:
        raise DependencyLockError("Lockfile must be non-empty and at most 1 MiB.")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DependencyLockError("Lockfile must be valid UTF-8 JSON.") from exc
    if not isinstance(data, dict) or set(data) != {"schema_version", "python", "packages"}:
        raise DependencyLockError("Unexpected lockfile fields.")
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise DependencyLockError("Unsupported lockfile schema version.")
    python = data["python"]
    if not isinstance(python, str) or not re.fullmatch(r"3\.[0-9]{1,2}", python):
        raise DependencyLockError("Python target must be an explicit 3.x minor version.")
    entries = data["packages"]
    if not isinstance(entries, list) or len(entries) > MAX_PACKAGES:
        raise DependencyLockError("Package list is invalid or exceeds its limit.")
    packages = []
    seen = set()
    for index, item in enumerate(entries):
        if not isinstance(item, dict) or set(item) != {"name", "version", "wheel", "sha256", "license", "source"}:
            raise DependencyLockError(f"Package entry {index} has unexpected fields.")
        name, version = item["name"], item["version"]
        if not isinstance(name, str) or not NAME_RE.fullmatch(name):
            raise DependencyLockError(f"Package entry {index} has an invalid name.")
        normalized = _normalized_name(name)
        if normalized in seen:
            raise DependencyLockError(f"Duplicate normalized package name: {normalized}")
        seen.add(normalized)
        if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
            raise DependencyLockError(f"Package {normalized} must have an exact supported version.")
        wheel = item["wheel"]
        if not isinstance(wheel, str) or not WHEEL_RE.fullmatch(wheel) or "/" in wheel or "\\" in wheel:
            raise DependencyLockError(f"Package {normalized} has an invalid wheel filename.")
        wheel_parts = wheel[:-4].split("-")
        if len(wheel_parts) != 5 or _normalized_name(wheel_parts[0]) != normalized or wheel_parts[1] != version:
            raise DependencyLockError(f"Package {normalized} wheel identity does not match its pinned name and version.")
        hashes = item["sha256"]
        if not isinstance(hashes, list) or not 1 <= len(hashes) <= MAX_HASHES_PER_PACKAGE:
            raise DependencyLockError(f"Package {normalized} must have 1 to 16 SHA-256 hashes.")
        if any(not isinstance(value, str) or not HASH_RE.fullmatch(value) for value in hashes):
            raise DependencyLockError(f"Package {normalized} contains an invalid SHA-256.")
        if len(set(hashes)) != len(hashes):
            raise DependencyLockError(f"Package {normalized} contains duplicate hashes.")
        if not isinstance(item["license"], str) or not item["license"].strip() or len(item["license"]) > 128:
            raise DependencyLockError(f"Package {normalized} requires a declared license identifier.")
        if item["source"] != ALLOWED_SOURCE:
            raise DependencyLockError(f"Package {normalized} has an unapproved source.")
        packages.append(LockedPackage(name, normalized, version, wheel, tuple(hashes), item["license"].strip(), ALLOWED_SOURCE))
    packages.sort(key=lambda package: package.normalized_name)
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return DependencyLock(1, python, tuple(packages), hashlib.sha256(canonical).hexdigest())
