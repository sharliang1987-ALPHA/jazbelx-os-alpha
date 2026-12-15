"""Read-only, bounded GitHub repository importer. Never executes repository content."""
import base64
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
from urllib.parse import quote

import httpx

_REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SHA = re.compile(r"^[0-9a-f]{40}$")
MAX_FILES = 250
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 25 * 1024 * 1024


class RepositoryImportError(ValueError):
    pass


def normalize_github_repository_url(value: str) -> str:
    if not isinstance(value, str) or len(value) > 512:
        raise ValueError("Repository URL is invalid or too long.")
    from urllib.parse import urlsplit
    parsed = urlsplit(value.strip())
    if parsed.scheme != "https" or parsed.hostname != "github.com":
        raise ValueError("Only HTTPS URLs from github.com are accepted.")
    if parsed.username or parsed.password or parsed.port or parsed.query or parsed.fragment:
        raise ValueError("Credentials, ports, query strings, and fragments are not accepted.")
    path = parsed.path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    if not _REPOSITORY.fullmatch(path):
        raise ValueError("URL must identify exactly one GitHub repository: owner/name.")
    owner, name = path.split("/", 1)
    if owner in {".", ".."} or name in {".", ".."}:
        raise ValueError("Repository path is unsafe.")
    return f"{owner}/{name}"


def validate_repository_file_path(value: str) -> PurePosixPath:
    if not isinstance(value, str) or not value or len(value) > 1024:
        raise RepositoryImportError("Repository contains an invalid file path.")
    if value.startswith("/") or "\\\\" in value or "\\x00" in value:
        raise RepositoryImportError("Repository contains an unsafe file path.")
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise RepositoryImportError("Repository contains a traversal path.")
    if any(ord(ch) < 32 for ch in value):
        raise RepositoryImportError("Repository path contains control characters.")
    return PurePosixPath(*parts)


def decode_verified_blob(payload: dict, expected_sha: str, expected_size: int) -> bytes:
    if not isinstance(payload, dict) or payload.get("sha") != expected_sha:
        raise RepositoryImportError("GitHub blob identity does not match the repository tree.")
    if payload.get("encoding") != "base64" or not isinstance(payload.get("content"), str):
        raise RepositoryImportError("GitHub did not return a supported base64 blob.")
    try:
        content = base64.b64decode(payload["content"], validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise RepositoryImportError("GitHub returned invalid base64 content.") from exc
    if len(content) != expected_size or len(content) > MAX_FILE_BYTES:
        raise RepositoryImportError("Repository file size is invalid or exceeds the per-file limit.")
    digest = hashlib.sha1(b"blob " + str(len(content)).encode("ascii") + b"\\x00" + content).hexdigest()
    if digest != expected_sha:
        raise RepositoryImportError("Downloaded blob failed Git SHA-1 integrity verification.")
    return content


class GitHubRepositoryImporter:
    def __init__(self, workspace: str | Path):
        self.workspace = Path(workspace).expanduser().resolve()

    @staticmethod
    def _json(client: httpx.Client, url: str) -> dict:
        response = client.get(url, headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
        if response.status_code != 200:
            raise RepositoryImportError(f"GitHub API returned HTTP {response.status_code}.")
        if len(response.content) > 3 * 1024 * 1024:
            raise RepositoryImportError("GitHub API response exceeded the safety limit.")
        try:
            data = response.json()
        except ValueError as exc:
            raise RepositoryImportError("GitHub API returned invalid JSON.") from exc
        if not isinstance(data, dict):
            raise RepositoryImportError("GitHub API response has an unexpected shape.")
        return data

    def import_repository(self, repository: str, ref: str = "main") -> dict:
        if not _REPOSITORY.fullmatch(repository or ""):
            raise RepositoryImportError("Repository identity must be owner/name.")
        if not isinstance(ref, str) or not ref or len(ref) > 200 or ref.startswith("-") or ".." in ref or "\\\\" in ref:
            raise RepositoryImportError("Git reference is invalid.")
        owner, name = repository.split("/", 1)
        api = f"https://api.github.com/repos/{quote(owner, safe='')}/{quote(name, safe='')}"
        with httpx.Client(timeout=httpx.Timeout(20.0, connect=8.0), follow_redirects=False, trust_env=False) as client:
            commit = self._json(client, f"{api}/commits/{quote(ref, safe='')}")
            commit_sha = commit.get("sha")
            if not isinstance(commit_sha, str) or not _SHA.fullmatch(commit_sha):
                raise RepositoryImportError("GitHub did not provide a valid commit SHA.")
            tree = self._json(client, f"{api}/git/trees/{commit_sha}?recursive=1")
            entries = tree.get("tree")
            if tree.get("truncated") or not isinstance(entries, list):
                raise RepositoryImportError("Repository tree is truncated or invalid; import stopped without writing files.")
            files = []
            total = 0
            seen = set()
            for item in entries:
                if not isinstance(item, dict) or item.get("type") == "tree":
                    continue
                mode, kind = item.get("mode"), item.get("type")
                if mode not in {"100644", "100755"} or kind != "blob":
                    raise RepositoryImportError("Repository contains a symlink, submodule, or unsupported Git object; import stopped.")
                path = validate_repository_file_path(item.get("path"))
                if str(path) in seen:
                    raise RepositoryImportError("Repository tree contains duplicate paths.")
                seen.add(str(path))
                size, sha = item.get("size"), item.get("sha")
                if not isinstance(size, int) or size < 0 or size > MAX_FILE_BYTES or not isinstance(sha, str) or not _SHA.fullmatch(sha):
                    raise RepositoryImportError("Repository contains an invalid or oversized file.")
                total += size
                if total > MAX_TOTAL_BYTES or len(files) >= MAX_FILES:
                    raise RepositoryImportError("Repository exceeds the import limits (250 files / 25 MiB).")
                files.append((path, sha, size))
            if not files:
                raise RepositoryImportError("Repository has no supported regular files to import.")

            parent = self.workspace / "repositories" / owner / name
            parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.chmod(parent, 0o700)
            target = parent / commit_sha
            lock_path = parent / ".alpha-import.lock"
            lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX)
                if target.exists() or target.is_symlink():
                    raise FileExistsError("This exact repository commit is already imported; no files were changed.")
                staging = Path(tempfile.mkdtemp(prefix=".alpha-import-", dir=parent))
                try:
                    manifest_files = []
                    for path, sha, size in files:
                        blob = self._json(client, f"{api}/git/blobs/{sha}")
                        content = decode_verified_blob(blob, sha, size)
                        destination = staging.joinpath(*path.parts)
                        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
                        with os.fdopen(fd, "wb") as stream:
                            stream.write(content)
                            stream.flush()
                            os.fsync(stream.fileno())
                        manifest_files.append({"path": str(path), "sha": sha, "size": size})
                    manifest = {"repository": repository, "commit_sha": commit_sha, "ref": ref,
                                "file_count": len(manifest_files), "total_bytes": total,
                                "files": manifest_files, "source_code_executed": False}
                    manifest_path = staging / ".alpha-repository-manifest.json"
                    with manifest_path.open("x", encoding="utf-8") as stream:
                        json.dump(manifest, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.rename(staging, target)
                except Exception:
                    import shutil
                    shutil.rmtree(staging, ignore_errors=True)
                    raise
            finally:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
                os.close(lock_fd)
        return {"repository": repository, "commit_sha": commit_sha, "ref": ref,
                "file_count": len(files), "total_bytes": total,
                "destination": str(target), "source_code_executed": False,
                "existing_files_overwritten": False}
