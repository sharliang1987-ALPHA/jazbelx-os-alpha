"""Inspect ALPHA component packages without extracting or executing them."""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import stat
import zipfile
from pathlib import Path, PurePosixPath
MAX_ENTRIES = 10_004
MAX_MANIFEST_BYTES = 256 * 1024
MAX_EVIDENCE_BYTES = 1024 * 1024
MAX_SOURCE_BYTES = 64 * 1024 * 1024
MAX_ARTIFACT_BYTES = 2 * 1024 * 1024 * 1024
MAX_PACKAGE_BYTES = MAX_SOURCE_BYTES + MAX_ARTIFACT_BYTES + 2 * MAX_EVIDENCE_BYTES + MAX_MANIFEST_BYTES
ALLOWED_TARGETS = {"x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu"}
class PackageInspectionError(ValueError):
    pass

def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise PackageInspectionError("JSON contains a duplicate key: " + key)
        result[key] = value
    return result

def _read_bounded(archive, info, limit):
    if info.file_size > limit:
        raise PackageInspectionError("Package entry exceeds its size limit: " + info.filename)
    chunks, total = [], 0
    with archive.open(info, "r") as stream:
        while True:
            chunk = stream.read(min(1024 * 1024, limit + 1 - total))
            if not chunk: break
            total += len(chunk)
            if total > limit: raise PackageInspectionError("Package entry expanded beyond its size limit.")
            chunks.append(chunk)
    if total != info.file_size:
        raise PackageInspectionError("Package entry size does not match its ZIP directory record.")
    return b"".join(chunks)

def _safe_name(name):
    if not name or "\\" in name or name.startswith("/") or "\x00" in name:
        raise PackageInspectionError("Unsafe package entry path.")
    path = PurePosixPath(name)
    if any(part in {"", ".", ".."} for part in path.parts) or ":" in path.parts[0] or path.as_posix() != name:
        raise PackageInspectionError("Package entry path is not canonical.")

def _file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""): digest.update(chunk)
    return digest.hexdigest()

def _digest_entry(archive, info, limit):
    if info.file_size > limit:
        raise PackageInspectionError("Package entry exceeds its size limit: " + info.filename)
    digest, total = hashlib.sha256(), 0
    with archive.open(info, "r") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            total += len(chunk)
            if total > limit:
                raise PackageInspectionError("Package entry expanded beyond its size limit.")
            digest.update(chunk)
    if total != info.file_size:
        raise PackageInspectionError("Package entry size does not match its ZIP directory record.")
    return total, digest.hexdigest()

def inspect_package(package_path):
    package = Path(package_path).expanduser()
    if package.is_symlink() or not package.is_file():
        raise PackageInspectionError("Package must be an existing regular non-symlink file.")
    if package.stat().st_size > MAX_PACKAGE_BYTES:
        raise PackageInspectionError("Package exceeds the maximum file size.")
    package_path = str(package)
    try:
        with zipfile.ZipFile(package_path, "r") as archive:
            infos = archive.infolist()
            if not infos or len(infos) > MAX_ENTRIES:
                raise PackageInspectionError("Package entry count is invalid or exceeds the limit.")
            if len({item.filename for item in infos}) != len(infos):
                raise PackageInspectionError("Package contains duplicate entry names.")
            total_size, info_by_name = 0, {}
            for info in infos:
                _safe_name(info.filename)
                if info.is_dir() or info.flag_bits & 0x1:
                    raise PackageInspectionError("Directories and encrypted ZIP entries are not accepted.")
                if info.compress_type != zipfile.ZIP_STORED:
                    raise PackageInspectionError("Only uncompressed ZIP entries are supported.")
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode) or (mode and not stat.S_ISREG(mode)):
                    raise PackageInspectionError("Non-regular ZIP entries are not accepted.")
                if info.file_size < 0 or info.compress_size != info.file_size:
                    raise PackageInspectionError("ZIP entry size metadata is inconsistent.")
                total_size += info.file_size
                if total_size > MAX_PACKAGE_BYTES:
                    raise PackageInspectionError("Package exceeds the total expanded size limit.")
                info_by_name[info.filename] = info
            required = {"META/manifest.json", "payload/component.bin", "evidence/artifact.json", "evidence/build_record.json"}
            if not required.issubset(info_by_name):
                raise PackageInspectionError("Package is missing required entries.")
            raw = _read_bounded(archive, info_by_name["META/manifest.json"], MAX_MANIFEST_BYTES)
            try: manifest = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise PackageInspectionError("Manifest is not valid UTF-8 JSON.") from exc
            if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
                raise PackageInspectionError("Unsupported or malformed package manifest.")
            fields = {"component_id","name","version","kind","api_version","source_sha256","source_file_count","source_bytes","target_triple","artifact_format","artifact_size","artifact_sha256","abi_profile_sha256","toolchain_sha256","artifact_path","evidence","package_state","permissions_granted","activation_performed"}
            if not fields.issubset(manifest): raise PackageInspectionError("Manifest is missing required fields.")
            if not isinstance(manifest["component_id"], str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*", manifest["component_id"]):
                raise PackageInspectionError("Manifest component ID is invalid.")
            if not isinstance(manifest["version"], str) or not manifest["version"] or len(manifest["version"]) > 32:
                raise PackageInspectionError("Manifest version is invalid.")
            for key in ("source_sha256","artifact_sha256","abi_profile_sha256","toolchain_sha256"):
                if not isinstance(manifest[key], str) or not re.fullmatch(r"[0-9a-f]{64}", manifest[key]):
                    raise PackageInspectionError("Manifest contains invalid " + key)
            if manifest["target_triple"] not in ALLOWED_TARGETS or manifest["artifact_format"] not in {"elf64","ar-elf64"}:
                raise PackageInspectionError("Manifest target or artifact format is unsupported.")
            if manifest["package_state"] != "PREPARED_NOT_INSTALLED" or manifest["permissions_granted"] is not False or manifest["activation_performed"] is not False:
                raise PackageInspectionError("Package claims an unsupported installation or permission state.")
            if manifest["artifact_path"] != "payload/component.bin" or manifest["evidence"] != {"artifact":"evidence/artifact.json","build_record":"evidence/build_record.json"}:
                raise PackageInspectionError("Manifest payload or evidence paths are invalid.")
            sources = []
            for name, info in info_by_name.items():
                if name.startswith("source/"):
                    relative = name[len("source/"): ]
                    _safe_name(relative)
                    p = PurePosixPath(relative)
                    if p.suffix not in {".rs",".toml"} and p.name != "Cargo.lock":
                        raise PackageInspectionError("Unsupported source file in package.")
                    if info.file_size > 4 * 1024 * 1024: raise PackageInspectionError("Source file exceeds 4 MiB.")
                    sources.append((relative, info))
                elif name not in required and name != "META/manifest.json":
                    raise PackageInspectionError("Unexpected package entry: " + name)
            if type(manifest["source_file_count"]) is not int or len(sources) != manifest["source_file_count"] or len(sources) > 10_000:
                raise PackageInspectionError("Source file count does not match manifest.")
            sources.sort(key=lambda item: item[0])
            digest, source_total = hashlib.sha256(), 0
            for relative, info in sources:
                data = _read_bounded(archive, info, 4 * 1024 * 1024)
                source_total += len(data)
                digest.update(relative.encode("utf-8")); digest.update(b"\0")
                digest.update(str(len(data)).encode("ascii")); digest.update(b"\0")
                digest.update(hashlib.sha256(data).digest())
            if type(manifest["source_bytes"]) is not int or source_total != manifest["source_bytes"] or source_total > MAX_SOURCE_BYTES:
                raise PackageInspectionError("Source byte count does not match manifest.")
            if digest.hexdigest() != manifest["source_sha256"]:
                raise PackageInspectionError("Source tree digest does not match manifest.")
            artifact_size, artifact_digest = _digest_entry(archive, info_by_name["payload/component.bin"], MAX_ARTIFACT_BYTES)
            if artifact_size != manifest["artifact_size"] or artifact_digest != manifest["artifact_sha256"]:
                raise PackageInspectionError("Artifact size or SHA-256 mismatch.")
            artifact_raw = _read_bounded(archive, info_by_name["evidence/artifact.json"], MAX_EVIDENCE_BYTES)
            build_raw = _read_bounded(archive, info_by_name["evidence/build_record.json"], MAX_EVIDENCE_BYTES)
            try:
                artifact_evidence = json.loads(artifact_raw.decode("utf-8"), object_pairs_hook=_unique_object)
                build_record = json.loads(build_raw.decode("utf-8"), object_pairs_hook=_unique_object)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise PackageInspectionError("Build evidence is not valid JSON.") from exc
            if not isinstance(artifact_evidence, dict) or not isinstance(build_record, dict):
                raise PackageInspectionError("Build evidence must contain JSON objects.")
            for key in ("component_id","version","source_sha256","target_triple","artifact_format","artifact_size","artifact_sha256","abi_profile_sha256"):
                if artifact_evidence.get(key) != manifest.get(key): raise PackageInspectionError("Artifact evidence mismatch: " + key)
            for key in ("component_id","version","source_sha256","target_triple","artifact_sha256","abi_profile_sha256","toolchain_sha256"):
                if build_record.get(key) != manifest.get(key): raise PackageInspectionError("Build record mismatch: " + key)
            if artifact_evidence.get("build_executed") is not False or artifact_evidence.get("artifact_executed") is not False or artifact_evidence.get("installed") is not False:
                raise PackageInspectionError("Artifact verifier evidence has invalid claims.")
            if any(build_record.get(key) is not True for key in ("build_executed","isolation_verified","toolchain_verified")):
                raise PackageInspectionError("Build record lacks required assertions.")
            return {"status":"STRUCTURALLY_VALID_UNTRUSTED","component_id":manifest["component_id"],"version":manifest["version"],"package_entries":len(infos),"source_files":len(sources),"source_bytes":source_total,"artifact_bytes":artifact_size,"package_sha256":_file_sha256(package_path),"manifest":manifest,"signature_verified":False,"trusted_provenance_verified":False,"install_permitted":False}
    except zipfile.BadZipFile as exc:
        raise PackageInspectionError("Package is not a valid ZIP archive.") from exc

def main():
    parser = argparse.ArgumentParser(description="Inspect an ALPHA component package without extracting it.")
    parser.add_argument("package"); args = parser.parse_args()
    try: result = inspect_package(args.package)
    except (PackageInspectionError, OSError, ValueError) as exc: parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("Inspection only: no extraction, installation, activation, execution, or permission grant.")
    return 0

if __name__ == "__main__": raise SystemExit(main())