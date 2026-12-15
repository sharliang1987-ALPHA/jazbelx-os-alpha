#!/usr/bin/env python3
"""Fail ALPHA AGENT startup unless the configured local model is available."""
from __future__ import annotations

import json
import os
import sys
from urllib.request import Request, urlopen
from urllib.error import URLError


def main() -> int:
    base = os.environ.get("ALPHA_LOCAL_BASE_URL", "").rstrip("/")
    expected = os.environ.get("ALPHA_LOCAL_MODEL", "").strip()
    if not base or not expected:
        print("ALPHA_LOCAL_BASE_URL and ALPHA_LOCAL_MODEL must be configured.", file=sys.stderr)
        return 2
    request = Request(base + "/models", headers={"Accept": "application/json"})
    try:
        with urlopen(request, timeout=5) as response:
            payload = json.loads(response.read(1024 * 1024).decode("utf-8"))
    except (URLError, TimeoutError, UnicodeError, json.JSONDecodeError, OSError) as exc:
        print(f"Local model API is unavailable: {type(exc).__name__}", file=sys.stderr)
        return 3
    items = payload.get("data") if isinstance(payload, dict) else None
    available = {
        item.get("id") for item in items
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    } if isinstance(items, list) else set()
    if expected not in available:
        print(f"Configured model '{expected}' is not present at the local API.", file=sys.stderr)
        return 4
    print(f"Local model ready: {expected}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
