"""Strict GitHub repository URL intake; no network access or code execution."""
from urllib.parse import urlsplit
import re


_REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def normalize_github_repository_url(value: str) -> str:
    if not isinstance(value, str) or len(value) > 512:
        raise ValueError("Repository URL is invalid or too long.")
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
