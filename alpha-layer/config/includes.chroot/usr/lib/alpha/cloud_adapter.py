#!/usr/bin/env python3
"""Fail-closed client scaffold for the future JAZBELX CLOUD Control API.

Cloud integration is deliberately disabled by default. This module exposes
read-only v1 routes only; it never accepts arbitrary URLs or credentials.
"""
from __future__ import annotations

import configparser
import json
import ssl
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_CONFIG = Path("/etc/alpha/cloud.conf")
ALLOWED_GET_ROUTES = {
    "/api/v1/health",
    "/api/v1/identity",
    "/api/v1/projects",
    "/api/v1/environments",
    "/api/v1/databases",
    "/api/v1/audit",
}


class CloudDisabled(RuntimeError):
    pass


class CloudConfigurationError(RuntimeError):
    pass


class CloudRequestError(RuntimeError):
    pass


class CloudAdapter:
    def __init__(self, config_path: Path = DEFAULT_CONFIG):
        parser = configparser.ConfigParser()
        if not parser.read(config_path):
            raise CloudConfigurationError(f"Configuration not found: {config_path}")
        section = parser["cloud"] if parser.has_section("cloud") else {}
        self.enabled = str(section.get("enabled", "false")).strip().lower() == "true"
        self.base_url = str(section.get("base_url", "")).strip().rstrip("/")
        self.timeout = 8
        if self.enabled:
            parsed = urlsplit(self.base_url)
            if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
                raise CloudConfigurationError("Enabled Cloud endpoint must be an HTTPS origin without embedded credentials")
            if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
                raise CloudConfigurationError("Cloud base_url must be an origin; API paths are managed by the adapter")

    def status(self) -> dict:
        return {
            "integration": "jazbelx-cloud",
            "enabled": self.enabled,
            "configured": bool(self.base_url),
            "mode": "read-only-scaffold",
            "connected": False,
            "message": "disabled-by-default" if not self.enabled else "not-yet-verified",
        }

    def get(self, route: str) -> dict:
        if not self.enabled:
            raise CloudDisabled("JAZBELX CLOUD integration is disabled")
        if route not in ALLOWED_GET_ROUTES:
            raise CloudRequestError("Route is not in the approved read-only allowlist")
        request = urllib.request.Request(
            self.base_url + route,
            headers={"Accept": "application/json", "User-Agent": "JAZBELX-Alpha-CloudAdapter/0.1"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(
                request, timeout=self.timeout, context=ssl.create_default_context()
            ) as response:
                if response.status != 200:
                    raise CloudRequestError(f"Cloud returned HTTP {response.status}")
                payload = response.read(1024 * 1024 + 1)
                if len(payload) > 1024 * 1024:
                    raise CloudRequestError("Cloud response exceeds 1 MiB safety limit")
                result = json.loads(payload.decode("utf-8"))
                if not isinstance(result, dict):
                    raise CloudRequestError("Cloud response must be a JSON object")
                return result
        except (urllib.error.URLError, TimeoutError, UnicodeError, json.JSONDecodeError) as exc:
            raise CloudRequestError(f"Cloud request failed: {exc}") from exc


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="JAZBELX CLOUD adapter diagnostics")
    parser.add_argument("command", choices=("status",))
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args()
    try:
        adapter = CloudAdapter(args.config)
        print(json.dumps(adapter.status(), indent=2, ensure_ascii=False))
        return 0
    except CloudConfigurationError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
