#!/usr/bin/env python3
"""ALPHA signed-release discovery and safe staging engine.

This phase never activates code or restarts services. It downloads only signed,
CI-approved immutable releases from the explicit repository allowlist.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

CONFIG = Path("/etc/alpha/update-sources.json")
PUBLIC_KEY = Path("/etc/alpha/update/trusted-release-key.pem")
TOKEN = Path("/etc/alpha/credentials/github-read-token")
STATE = Path("/var/lib/alpha/updates")
MAX_MANIFEST = 2 * 1024 * 1024
MAX_ARCHIVE = 256 * 1024 * 1024
MAX_FILES = 2500
MAX_FILE = 32 * 1024 * 1024
SHA256 = re.compile(r"^[0-9a-f]{64}$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
TAG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,99}$")
COMPONENT = re.compile(r"^[a-z][a-z0-9-]{0,47}$")
API = "https://api.github.com"


class UpdateError(RuntimeError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_config(path: Path = CONFIG) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise UpdateError(f"Cannot read update configuration: {exc}") from exc
    if data.get("schema_version") != 1 or data.get("enabled") is not True:
        raise UpdateError("Update configuration is unsupported or disabled.")
    if data.get("channel") != "stable":
        raise UpdateError("Only the stable release channel is supported.")
    repos = data.get("repositories")
    if not isinstance(repos, list) or not repos:
        raise UpdateError("No trusted repositories are configured.")
    seen = set()
    for item in repos:
        if not isinstance(item, dict):
            raise UpdateError("Invalid repository entry.")
        rid, full = item.get("id"), item.get("repository")
        if not isinstance(rid, str) or not COMPONENT.fullmatch(rid):
            raise UpdateError("Invalid repository identifier.")
        if not isinstance(full, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", full):
            raise UpdateError("Invalid repository identity.")
        if rid in seen:
            raise UpdateError("Duplicate repository identifier.")
        seen.add(rid)
        if item.get("release_channel") != "stable" or item.get("automatic_install") is not True:
            raise UpdateError("Repository is not approved for stable automatic staging.")
    return data


def read_token(path: Path = TOKEN) -> str:
    try:
        # lstat() is intentional: never accept a symlink as the credential file.
        info = path.lstat()
    except OSError as exc:
        raise UpdateError("Private GitHub read credential is not provisioned.") from exc
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600:
        raise UpdateError("GitHub credential must be a root-owned regular file with mode 0600.")
    token = path.read_text(encoding="utf-8").strip()
    if not token or len(token) > 512 or any(ch.isspace() for ch in token):
        raise UpdateError("GitHub credential file is invalid.")
    return token


class _GitHubRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Allow only HTTPS GitHub asset redirects and never forward bearer tokens."""

    ALLOWED_REDIRECT_HOSTS = frozenset({
        "api.github.com",
        "github.com",
        "release-assets.githubusercontent.com",
        "objects.githubusercontent.com",
        "codeload.github.com",
    })

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        try:
            port = parsed.port
        except ValueError as exc:
            raise UpdateError("GitHub redirect contains an invalid port.") from exc
        host = (parsed.hostname or "").lower()
        if (
            parsed.scheme != "https"
            or parsed.username is not None
            or parsed.password is not None
            or host not in self.ALLOWED_REDIRECT_HOSTS
            or port not in (None, 443)
        ):
            raise UpdateError("Refusing an unsafe GitHub asset redirect.")
        # urllib's default redirect handler copies Authorization to the new
        # host. GitHub asset redirects must be unauthenticated after redirect.
        safe_headers = {
            key: value for key, value in req.headers.items()
            if key.lower() != "authorization"
        }
        return urllib.request.Request(
            newurl,
            method="HEAD" if req.get_method() == "HEAD" else "GET",
            headers=safe_headers,
            origin_req_host=req.origin_req_host,
            unverifiable=True,
        )


def api_request(url: str, token: str, *, binary: bool = False, limit: int = MAX_MANIFEST) -> bytes:
    if not url.startswith("https://api.github.com/") and not url.startswith("https://github.com/"):
        raise UpdateError("Refusing a download URL outside GitHub HTTPS.")
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/octet-stream" if binary else "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "ALPHA-OS-Update-Engine/1",
        },
    )
    try:
        opener = urllib.request.build_opener(_GitHubRedirectHandler())
        with opener.open(request, timeout=30) as response:
            if response.status != 200:
                raise UpdateError(f"GitHub returned HTTP {response.status}.")
            content = response.read(limit + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("GitHub release not found (404).") from exc
        raise UpdateError(f"GitHub returned HTTP {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateError(f"GitHub request failed: {type(exc).__name__}.") from exc
    if len(content) > limit:
        raise UpdateError("GitHub response exceeded its configured size limit.")
    return content


def validate_relative_path(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 512 or "\\" in value or "\x00" in value:
        raise UpdateError("Manifest contains an invalid file path.")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        raise UpdateError("Manifest contains an unsafe file path.")
    if path.parts[0] in (".git", ".alpha-update", "var", "home", "etc"):
        raise UpdateError("Manifest attempts to write outside a component payload.")
    return path.as_posix()


def validate_manifest(raw: bytes, repo: dict, release: dict, config: dict) -> dict:
    if len(raw) > MAX_MANIFEST:
        raise UpdateError("Release manifest is too large.")
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpdateError("Release manifest is not valid UTF-8 JSON.") from exc
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
        raise UpdateError("Unsupported release manifest schema.")
    release_tag = release.get("tag_name")
    if not isinstance(release_tag, str) or not TAG.fullmatch(release_tag):
        raise UpdateError("Release tag is invalid.")
    expected = {
        "repository": repo["repository"],
        "component": repo["component"],
        "tag": release.get("tag_name"),
    }
    for key, value in expected.items():
        if manifest.get(key) != value:
            raise UpdateError(f"Release manifest {key} does not match the repository release.")
    source_commit = manifest.get("source_commit")
    if not isinstance(source_commit, str) or not COMMIT.fullmatch(source_commit):
        raise UpdateError("Manifest source commit is not a full Git SHA.")
    if release.get("target_commitish") not in (None, "", source_commit):
        # GitHub target_commitish may be a branch name; the immutable manifest SHA is authoritative.
        pass
    archive = manifest.get("archive")
    if not isinstance(archive, dict) or archive.get("name") != "alpha-update-bundle.tar.gz":
        raise UpdateError("Unsupported update archive.")
    if not isinstance(archive.get("size"), int) or not 1 <= archive["size"] <= MAX_ARCHIVE:
        raise UpdateError("Update archive size is outside the allowed range.")
    if not isinstance(archive.get("sha256"), str) or not SHA256.fullmatch(archive["sha256"]):
        raise UpdateError("Update archive SHA-256 is invalid.")
    files = manifest.get("files")
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
        raise UpdateError("Manifest file inventory is empty or exceeds the limit.")
    seen = set()
    total = 0
    for item in files:
        if not isinstance(item, dict):
            raise UpdateError("Invalid file entry in manifest.")
        path = validate_relative_path(item.get("path"))
        if path in seen:
            raise UpdateError("Duplicate file path in manifest.")
        seen.add(path)
        size = item.get("size")
        if not isinstance(size, int) or not 0 <= size <= MAX_FILE:
            raise UpdateError("A component file exceeds its size limit.")
        total += size
        if total > MAX_ARCHIVE:
            raise UpdateError("Component payload exceeds its total size limit.")
        if not isinstance(item.get("sha256"), str) or not SHA256.fullmatch(item["sha256"]):
            raise UpdateError("Invalid file SHA-256 in manifest.")
        if item.get("mode") not in (420, 493):  # 0644 or 0755 only
            raise UpdateError("Unsupported component file mode.")
    compatibility = manifest.get("compatibility")
    if not isinstance(compatibility, dict) or not isinstance(compatibility.get("min_os_version"), str):
        raise UpdateError("Compatibility declaration is missing.")
    if manifest.get("install_strategy") != "versioned_component":
        raise UpdateError("Only versioned component releases are accepted.")
    if manifest.get("scripts") not in ([], None):
        raise UpdateError("Release scripts are forbidden in this update-engine phase.")
    if manifest.get("migrations") not in ([], None):
        raise UpdateError("Database migrations are not yet enabled in this update-engine phase.")
    services = manifest.get("services", [])
    if not isinstance(services, list) or any(not isinstance(s, str) or not COMPONENT.fullmatch(s) for s in services):
        raise UpdateError("Invalid service restart declaration.")
    return manifest


def verify_signature(manifest_path: Path, signature_path: Path, public_key: Path = PUBLIC_KEY) -> None:
    if not public_key.is_file() or public_key.is_symlink():
        raise UpdateError("Trusted ALPHA release public key is not installed.")
    if not signature_path.is_file() or signature_path.stat().st_size != 64:
        raise UpdateError("Ed25519 release signature is missing or malformed.")
    result = subprocess.run(
        ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(public_key),
         "-rawin", "-in", str(manifest_path), "-sigfile", str(signature_path)],
        check=False, capture_output=True, text=True, timeout=15,
    )
    if result.returncode != 0:
        raise UpdateError("Release manifest signature verification failed.")


def atomic_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix=".alpha-state-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def safe_extract(archive_path: Path, manifest: dict, destination: Path) -> None:
    expected = {item["path"]: item for item in manifest["files"]}
    destination.mkdir(parents=True, exist_ok=False, mode=0o700)
    found = set()
    total = 0
    try:
        with tarfile.open(archive_path, mode="r:gz") as archive:
            members = archive.getmembers()
            if len(members) > MAX_FILES * 2:
                raise UpdateError("Archive contains too many entries.")
            for member in members:
                if member.isdir():
                    rel = validate_relative_path(member.name.rstrip("/"))
                    if not any(p.startswith(rel + "/") for p in expected):
                        raise UpdateError("Archive contains an undeclared directory.")
                    continue
                if not member.isfile() or member.issym() or member.islnk() or member.isdev():
                    raise UpdateError("Archive contains a link or special file.")
                rel = validate_relative_path(member.name)
                if rel not in expected or rel in found:
                    raise UpdateError("Archive contains an undeclared or duplicate file.")
                item = expected[rel]
                if member.size != item["size"] or (member.mode & 0o777) != item["mode"]:
                    raise UpdateError("Archive file metadata does not match the manifest.")
                source = archive.extractfile(member)
                if source is None:
                    raise UpdateError("Archive file could not be read.")
                target = destination.joinpath(*PurePosixPath(rel).parts)
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                digest = hashlib.sha256()
                size = 0
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
                fd = os.open(target, flags, item["mode"])
                try:
                    with os.fdopen(fd, "wb") as output:
                        while True:
                            chunk = source.read(1024 * 1024)
                            if not chunk:
                                break
                            size += len(chunk)
                            total += len(chunk)
                            if size > MAX_FILE or total > MAX_ARCHIVE:
                                raise UpdateError("Extracted payload exceeded its size limit.")
                            digest.update(chunk)
                            output.write(chunk)
                        output.flush()
                        os.fsync(output.fileno())
                finally:
                    source.close()
                if size != item["size"] or digest.hexdigest() != item["sha256"]:
                    raise UpdateError(f"Payload integrity check failed for {rel}.")
                os.chmod(target, item["mode"])
                found.add(rel)
        if found != set(expected):
            raise UpdateError("Archive does not contain exactly the manifest file inventory.")
    except Exception:
        shutil.rmtree(destination, ignore_errors=True)
        raise


def verify_ci_success(repository: str, commit: str, token: str) -> None:
    url = f"{API}/repos/{repository}/commits/{commit}/check-runs?per_page=100"
    try:
        payload = json.loads(api_request(url, token, limit=2 * 1024 * 1024))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise UpdateError("GitHub CI check response is invalid.") from exc
    runs = payload.get("check_runs") if isinstance(payload, dict) else None
    if not isinstance(runs, list) or not runs:
        raise UpdateError("No GitHub CI checks exist for the release commit.")
    if payload.get("total_count", len(runs)) > len(runs):
        raise UpdateError("CI check inventory is truncated; refusing to stage.")
    for run in runs:
        if not isinstance(run, dict) or run.get("status") != "completed" or run.get("conclusion") != "success":
            raise UpdateError("At least one CI check has not completed successfully.")


def discover_and_stage(repo: dict, config: dict, token: str) -> dict:
    full = repo["repository"]
    release_url = f"{API}/repos/{full}/releases/latest"
    try:
        release = json.loads(api_request(release_url, token, limit=2 * 1024 * 1024))
    except UpdateError as exc:
        if "404" in str(exc):
            return {"repository": full, "component": repo["component"], "status": "no_release"}
        raise
    if release.get("draft") or release.get("prerelease"):
        raise UpdateError("Latest release is not a stable published release.")
    tag = release.get("tag_name")
    if not isinstance(tag, str) or not TAG.fullmatch(tag):
        raise UpdateError("Release tag is invalid.")
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise UpdateError("Release assets are missing.")
    by_name = {a.get("name"): a for a in assets if isinstance(a, dict)}
    names = ("alpha-update-manifest.json", "alpha-update-manifest.sig", "alpha-update-bundle.tar.gz")
    if any(name not in by_name for name in names):
        return {"repository": full, "component": repo["component"], "tag": tag, "status": "release_not_ready"}
    manifest_asset = by_name[names[0]]
    signature_asset = by_name[names[1]]
    bundle_asset = by_name[names[2]]
    for asset in (manifest_asset, signature_asset, bundle_asset):
        if not isinstance(asset.get("url"), str):
            raise UpdateError("Release asset URL is invalid.")
    raw = api_request(manifest_asset["url"], token, binary=True, limit=MAX_MANIFEST)
    signature = api_request(signature_asset["url"], token, binary=True, limit=128)
    stage_root = STATE / "staging" / repo["component"]
    stage_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    work = Path(tempfile.mkdtemp(prefix=".alpha-verify-", dir=stage_root))
    try:
        manifest_path = work / "manifest.json"
        signature_path = work / "manifest.sig"
        manifest_path.write_bytes(raw)
        signature_path.write_bytes(signature)
        verify_signature(manifest_path, signature_path)
        manifest = validate_manifest(raw, repo, release, config)
        verify_ci_success(full, manifest["source_commit"], token)
        if manifest["archive"]["size"] != bundle_asset.get("size"):
            raise UpdateError("GitHub asset size does not match the signed manifest.")
        archive_url = bundle_asset["url"]
        bundle = api_request(archive_url, token, binary=True, limit=MAX_ARCHIVE)
        if len(bundle) != manifest["archive"]["size"] or hashlib.sha256(bundle).hexdigest() != manifest["archive"]["sha256"]:
            raise UpdateError("Update bundle SHA-256 or size does not match the signed manifest.")
        archive_path = work / "bundle.tar.gz"
        archive_path.write_bytes(bundle)
        version_dir = stage_root / tag
        if version_dir.exists():
            return {"repository": full, "component": repo["component"], "tag": tag, "status": "already_staged"}
        payload = work / "payload"
        safe_extract(archive_path, manifest, payload)
        os.rename(payload, version_dir)
        record = {
            "schema_version": 1,
            "repository": full,
            "component": repo["component"],
            "tag": tag,
            "source_commit": manifest["source_commit"],
            "manifest_sha256": hashlib.sha256(raw).hexdigest(),
            "archive_sha256": manifest["archive"]["sha256"],
            "staged_at": utc_now(),
            "status": "verified_staged",
            "activation": "not_implemented",
        }
        atomic_json(version_dir / ".alpha-staged.json", record)
        return record
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run_check(config_path: Path = CONFIG, state_path: Path = STATE) -> dict:
    global STATE
    config = read_config(config_path)
    token = read_token()
    results = []
    errors = []
    original_state = STATE
    STATE = state_path
    try:
        for repo in config["repositories"]:
            try:
                results.append(discover_and_stage(repo, config, token))
            except UpdateError as exc:
                errors.append({"repository": repo.get("repository"), "error": str(exc)})
        report = {
            "schema_version": 1,
            "checked_at": utc_now(),
            "status": "ok" if not errors else "partial" if results else "blocked",
            "staged_count": sum(1 for item in results if item.get("status") == "verified_staged"),
            "repositories": results,
            "errors": errors,
            "activation": "disabled_until_transactional_activation_and_rollback_are_validated",
        }
        atomic_json(STATE / "status.json", report)
        return report
    finally:
        STATE = original_state


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="ALPHA autonomous signed update discovery")
    parser.add_argument("command", choices=("check", "status"))
    parser.add_argument("--stage", action="store_true", help="Verify and stage eligible stable releases.")
    args = parser.parse_args(argv)
    try:
        if args.command == "status":
            path = STATE / "status.json"
            print(path.read_text(encoding="utf-8") if path.exists() else '{"status":"not_checked"}')
            return 0
        if not args.stage:
            raise UpdateError("The check command requires --stage; discovery without verification is disabled.")
        report = run_check()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["status"] in ("ok", "partial") else 1
    except (OSError, UpdateError, subprocess.TimeoutExpired) as exc:
        print(f"ALPHA Update Engine: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
