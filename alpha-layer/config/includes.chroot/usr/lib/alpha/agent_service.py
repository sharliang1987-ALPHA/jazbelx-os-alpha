#!/usr/bin/env python3
"""Per-user ALPHA AGENT service bootstrap.

The service owns one loopback API for the desktop session. It never starts a
model engine and never enables cloud inference implicitly.
"""
from __future__ import annotations

import configparser
import os
import secrets
import stat
from pathlib import Path

DATA_DIR = Path.home() / ".local/share/alpha/agent"
CONFIG = Path("/etc/alpha/assistant.conf")
DEFAULT_MODEL_URL = "http://127.0.0.1:11434/v1"
API_HOST = "127.0.0.1"
API_PORT = 8765


def load_local_model_url() -> str:
    parser = configparser.ConfigParser()
    if parser.read(CONFIG) and parser.has_section("assistant"):
        value = parser.get("assistant", "base_url", fallback=DEFAULT_MODEL_URL).strip()
    else:
        value = DEFAULT_MODEL_URL
    if not value.startswith(("http://127.0.0.1:", "http://localhost:", "http://[::1]:")):
        raise RuntimeError("ALPHA model endpoint must use HTTP loopback.")
    if any(char in value for char in "\r\n?#@"):
        raise RuntimeError("ALPHA model endpoint contains forbidden URL components.")
    return value.rstrip("/")


def load_or_create_token() -> str:
    DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(DATA_DIR, 0o700)
    path = DATA_DIR / "api.token"
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        token = secrets.token_urlsafe(48)
        try:
            fd = os.open(
                path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                0o600,
            )
        except FileExistsError:
            fd = os.open(path, flags)
        else:
            with os.fdopen(fd, "w", encoding="ascii") as stream:
                stream.write(token)
                stream.flush()
                os.fsync(stream.fileno())
            fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) & 0o077 or info.st_size > 256):
            raise RuntimeError("ALPHA local API token permissions are invalid.")
        token = os.read(fd, 257).decode("ascii").strip()
    finally:
        os.close(fd)
    if len(token) < 32:
        raise RuntimeError("ALPHA local API token is invalid.")
    return token


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    workspace = DATA_DIR / "workspace"
    workspace.mkdir(parents=True, exist_ok=True, mode=0o700)
    token = load_or_create_token()
    model_url = load_local_model_url()
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(Path.home()),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "LC_ALL": os.environ.get("LC_ALL", "C.UTF-8"),
        "PYTHONPATH": "/usr/lib/alpha/agent",
        "PYTHONNOUSERSITE": "1",
        "ALPHA_API_TOKEN": token,
        "ALPHA_PROVIDER": "local",
        "ALPHA_LOCAL_BASE_URL": model_url,
        "ALPHA_LOCAL_MODEL": os.environ.get("ALPHA_LOCAL_MODEL", "qwen2.5:3b"),
        "ALPHA_CLOUD_ENABLED": "false",
        "ALPHA_CLOUD_API_KEY": "",
        "ALPHA_CLOUD_BASE_URL": "",
        "ALPHA_CLOUD_MODEL": "",
        "ALPHA_DATABASE_PATH": str(DATA_DIR / "conversations.sqlite3"),
        "ALPHA_TASK_DATABASE_PATH": str(DATA_DIR / "tasks.sqlite3"),
        "ALPHA_APPROVAL_DATABASE_PATH": str(DATA_DIR / "approvals.sqlite3"),
        "ALPHA_WORKSPACE_PATH": str(workspace),
        "ALPHA_CORS_ORIGINS": "",
        "ALPHA_MEMORY_ENABLED": "true" if Path("/usr/bin/alpha-memory").is_file()
            and os.access("/usr/bin/alpha-memory", os.X_OK) else "false",
        "ALPHA_MEMORY_ACL_DATABASE_PATH": str(DATA_DIR / "memory-acl.sqlite3"),
    }
    os.execve(
        "/usr/bin/python3",
        [
            "/usr/bin/python3", "-m", "uvicorn", "alpha.main:app",
            "--app-dir", "/usr/lib/alpha/agent",
            "--host", API_HOST, "--port", str(API_PORT),
            "--workers", "1", "--log-level", "info", "--no-access-log",
        ],
        env,
    )


if __name__ == "__main__":
    main()
