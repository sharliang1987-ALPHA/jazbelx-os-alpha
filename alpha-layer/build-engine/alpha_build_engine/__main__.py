from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
from .core import EngineError, load_registry
from .toolchain_inventory import inspect_toolchains


def main() -> int:
    parser = argparse.ArgumentParser(prog="alpha-build-engine")
    parser.add_argument("--registry", default="alpha-layer/build-engine/toolchains.toml")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("validate-registry")
    sub.add_parser("inspect-toolchains")
    plan = sub.add_parser("plan")
    plan.add_argument("--target", required=True)
    args = parser.parse_args()
    try:
        registry = load_registry(Path(args.registry))
        if args.command == "validate-registry":
            print(json.dumps({"valid": True, "toolchain_count": len(registry)}))
            return 0
        if args.command == "inspect-toolchains":
            report = inspect_toolchains(Path(args.registry))
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if report["registry_status"] == "valid" else 2
        if "alpha-native" not in registry:
            raise EngineError("alpha-native toolchain is not registered; build planning is blocked")
        return 2
    except EngineError as exc:
        print(f"alpha-build-engine: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
