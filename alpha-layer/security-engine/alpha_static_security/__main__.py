"""Command-line entry point for offline SSE scans."""
from __future__ import annotations
import argparse
import sys
from pathlib import Path
from .scanner import scan_tree

def main() -> int:
    parser = argparse.ArgumentParser(prog="alpha-sse", description="Offline ALPHA source-tree security scan")
    parser.add_argument("--root", required=True, help="Existing source directory to inspect")
    parser.add_argument("--max-file-bytes", type=int, default=1_048_576)
    parser.add_argument("--fail-on-findings", action="store_true", help="Return exit status 1 when findings exist")
    args = parser.parse_args()
    try:
        report = scan_tree(Path(args.root), max_file_bytes=args.max_file_bytes)
    except (OSError, ValueError) as exc:
        print(f"alpha-sse: {exc}", file=sys.stderr)
        return 2
    print(report.to_json())
    return 1 if args.fail_on_findings and report.findings else 0

if __name__ == "__main__":
    raise SystemExit(main())
