"""Bounded, non-extracting structural inspection for Python wheel archives."""
from __future__ import annotations
import base64
import csv
import hashlib
import io
import re
import stat
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath

MAX_WHEEL_BYTES = 256 * 1024 * 1024
MAX_MEMBERS = 20_000
MAX_MEMBER_BYTES = 64 * 1024 * 1024
MAX_TOTAL_UNCOMPRESSED = 512 * 1024 * 1024
MAX_METADATA_BYTES = 1024 * 1024
MAX_COMPRESSION_RATIO = 200
NAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,212})$")
VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.!+_-]{0,127}$")

class WheelInspectionError(ValueError):
    pass

@dataclass(frozen=True)
class WheelInspection:
    wheel_sha256: str
    wheel_size_bytes: int
    distribution: str
    version: str
    metadata_name: str
    metadata_version: str
    wheel_tags: tuple[str, ...]
    member_count: int
    total_uncompressed_bytes: int
    record_present: bool
    license_expression: str | None
    license_files: tuple[str, ...]

def _safe_member(name: str) -> bool:
    if not isinstance(name, str) or not name or "\\" in name or name.startswith("/") or "\x00" in name:
        return False
    raw_parts = name.split("/")
    if any(part in {"", ".", ".."} for part in raw_parts):
        return False
    path = PurePosixPath(name)
    return all(part not in {"", ".", ".."} for part in path.parts)

def _parse_metadata(raw: bytes) -> dict[str, str]:
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise WheelInspectionError("Wheel METADATA is not valid UTF-8.") from exc
    fields: dict[str, str] = {}
    for line in text.splitlines():
        if not line:
            break
        if line[:1].isspace() or ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip().lower()
        if key in {"name", "version", "license-expression"}:
            if key in fields:
                raise WheelInspectionError(f"Duplicate METADATA field: {key}")
            fields[key] = value.strip()
    return fields

def inspect_wheel(raw: bytes, *, expected_sha256: str, expected_name: str, expected_version: str) -> WheelInspection:
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_WHEEL_BYTES:
        raise WheelInspectionError("Wheel must be non-empty and no larger than 256 MiB.")
    digest = hashlib.sha256(raw).hexdigest()
    if not isinstance(expected_sha256, str) or digest != expected_sha256:
        raise WheelInspectionError("Wheel SHA-256 does not match the approved artifact digest.")
    if not isinstance(expected_name, str) or not NAME_RE.fullmatch(expected_name):
        raise WheelInspectionError("Expected distribution name is invalid.")
    if not isinstance(expected_version, str) or not VERSION_RE.fullmatch(expected_version):
        raise WheelInspectionError("Expected distribution version is invalid.")
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw), "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise WheelInspectionError("Artifact is not a valid ZIP wheel archive.") from exc
    with archive:
        infos = archive.infolist()
        if not infos or len(infos) > MAX_MEMBERS:
            raise WheelInspectionError("Wheel member count is invalid or exceeds the limit.")
        seen: set[str] = set()
        total = 0
        metadata_paths = []
        wheel_paths = []
        record_paths = []
        license_files = []
        for info in infos:
            name = info.filename
            if not _safe_member(name) or name in seen:
                raise WheelInspectionError("Wheel contains an unsafe or duplicate member path.")
            seen.add(name)
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise WheelInspectionError("Wheel symlink members are not accepted.")
            if info.flag_bits & 0x1:
                raise WheelInspectionError("Encrypted wheel members are not accepted.")
            if info.file_size < 0 or info.file_size > MAX_MEMBER_BYTES:
                raise WheelInspectionError("Wheel member exceeds the per-file size limit.")
            total += info.file_size
            if total > MAX_TOTAL_UNCOMPRESSED:
                raise WheelInspectionError("Wheel exceeds the total uncompressed size limit.")
            if info.file_size and (info.compress_size == 0 or info.file_size > info.compress_size * MAX_COMPRESSION_RATIO):
                raise WheelInspectionError("Wheel member compression ratio exceeds the limit.")
            if name.endswith(".dist-info/METADATA"):
                metadata_paths.append(name)
            elif name.endswith(".dist-info/WHEEL"):
                wheel_paths.append(name)
            elif name.endswith(".dist-info/RECORD"):
                record_paths.append(name)
            if ".dist-info/licenses/" in name or name.endswith(".dist-info/LICENSE") or name.endswith(".dist-info/COPYING"):
                license_files.append(name)
        if len(metadata_paths) != 1 or len(wheel_paths) != 1 or len(record_paths) != 1:
            raise WheelInspectionError("Wheel must contain exactly one METADATA, WHEEL and RECORD file.")
        prefix = metadata_paths[0].rsplit("/", 1)[0]
        if wheel_paths[0].rsplit("/", 1)[0] != prefix or record_paths[0].rsplit("/", 1)[0] != prefix:
            raise WheelInspectionError("Wheel dist-info files must share the same directory.")
        def read_bounded(member: str) -> bytes:
            info = archive.getinfo(member)
            if info.file_size > MAX_METADATA_BYTES:
                raise WheelInspectionError("Wheel metadata file exceeds the limit.")
            with archive.open(info, "r") as handle:
                value = handle.read(MAX_METADATA_BYTES + 1)
            if len(value) != info.file_size or len(value) > MAX_METADATA_BYTES:
                raise WheelInspectionError("Wheel metadata file is truncated or oversized.")
            return value
        record_raw = read_bounded(record_paths[0])
        try:
            record_rows = list(csv.reader(io.StringIO(record_raw.decode("utf-8", errors="strict"), newline="")))
        except (UnicodeDecodeError, csv.Error) as exc:
            raise WheelInspectionError("Wheel RECORD is not valid UTF-8 CSV.") from exc
        record_entries: dict[str, tuple[str, str]] = {}
        for row in record_rows:
            if len(row) != 3 or not row[0] or row[0] in record_entries:
                raise WheelInspectionError("Wheel RECORD contains an invalid or duplicate row.")
            if row[0] not in seen:
                raise WheelInspectionError("Wheel RECORD references a missing archive member.")
            record_entries[row[0]] = (row[1], row[2])
        if set(record_entries) != seen:
            raise WheelInspectionError("Wheel RECORD does not enumerate every archive member.")
        for member, (encoded_hash, encoded_size) in record_entries.items():
            if member == record_paths[0]:
                if encoded_hash or encoded_size:
                    raise WheelInspectionError("Wheel RECORD must leave its own hash and size empty.")
                continue
            if not encoded_hash.startswith("sha256=") or not encoded_size.isdigit():
                raise WheelInspectionError("Wheel RECORD entry must contain a SHA-256 and exact size.")
            with archive.open(member, "r") as handle:
                member_digest = hashlib.sha256()
                member_size = 0
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        break
                    member_digest.update(chunk)
                    member_size += len(chunk)
            expected_b64 = base64.urlsafe_b64encode(member_digest.digest()).rstrip(b"=").decode("ascii")
            if encoded_hash != "sha256=" + expected_b64 or int(encoded_size) != member_size:
                raise WheelInspectionError(f"Wheel RECORD integrity mismatch: {member}")
        metadata = _parse_metadata(read_bounded(metadata_paths[0]))
        if metadata.get("name", "").lower().replace("_", "-") != expected_name.lower().replace("_", "-"):
            raise WheelInspectionError("Wheel METADATA name does not match the dependency lock.")
        if metadata.get("version") != expected_version:
            raise WheelInspectionError("Wheel METADATA version does not match the dependency lock.")
        wheel_text = read_bounded(wheel_paths[0]).decode("utf-8", errors="strict")
        tags = tuple(sorted({line.split(":", 1)[1].strip() for line in wheel_text.splitlines() if line.lower().startswith("tag:") and ":" in line}))
        if not tags:
            raise WheelInspectionError("Wheel WHEEL metadata does not declare any compatibility tags.")
        return WheelInspection(digest, len(raw), expected_name, expected_version, metadata["name"], metadata["version"], tags, len(infos), total, True, metadata.get("license-expression"), tuple(sorted(license_files)))
