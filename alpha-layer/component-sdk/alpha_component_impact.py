"""Reverse dependency impact analysis for registered ALPHA components.

The analyzer verifies every registered source tree and exact dependency edge.
It reports direct and transitive dependents of one exact component version.
It is metadata-only and never builds, loads, executes, or authorizes code.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict, deque
from pathlib import Path

from alpha_component_registry import list_components
from alpha_component_dependencies import (
    _read_declarations,
    _verified_record_path,
    DependencyResolutionError,
)


class ImpactAnalysisError(ValueError):
    pass


def analyze_impact(*, components_root: str | Path, registry_path: str | Path,
                   component_id: str, version: str) -> dict:
    supplied = Path(components_root).expanduser()
    if not supplied.is_absolute() or supplied.is_symlink() or not supplied.is_dir():
        raise ImpactAnalysisError("Components root must be an absolute non-symlink directory.")
    root = supplied.resolve(strict=True)
    records = list_components(registry_path)
    by_key = {(r["component_id"], r["version"]): r for r in records}
    target = (component_id, version)
    if target not in by_key:
        raise ImpactAnalysisError("Target component version is not registered.")

    edges: dict[tuple[str, str], set[tuple[str, str]]] = {}
    reverse: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
    for key, record in by_key.items():
        try:
            project = _verified_record_path(record, root)
            dependencies = _read_declarations(project)
        except (DependencyResolutionError, OSError, ValueError) as exc:
            raise ImpactAnalysisError(
                f"Cannot verify dependency declarations for {key[0]}@{key[1]}."
            ) from exc
        edges[key] = set()
        for declaration in dependencies:
            dep_key = (declaration["id"], declaration["version"])
            dependency = by_key.get(dep_key)
            if dependency is None:
                raise ImpactAnalysisError(
                    f"Unresolved dependency {dep_key[0]}@{dep_key[1]} declared by {key[0]}@{key[1]}."
                )
            if dependency["api_version"] != declaration["api_version"]:
                raise ImpactAnalysisError(
                    f"API version mismatch for {dep_key[0]}@{dep_key[1]}."
                )
            edges[key].add(dep_key)
            reverse[dep_key].add(key)

    # Validate the complete graph for cycles before reporting an impact result.
    state: dict[tuple[str, str], int] = {}
    stack: list[tuple[str, str]] = []

    def visit(node: tuple[str, str]) -> None:
        mark = state.get(node, 0)
        if mark == 1:
            cycle = stack[stack.index(node):] + [node]
            raise ImpactAnalysisError(
                "Dependency cycle: " + " -> ".join(f"{i}@{v}" for i, v in cycle)
            )
        if mark == 2:
            return
        state[node] = 1
        stack.append(node)
        for dep in sorted(edges[node]):
            visit(dep)
        stack.pop()
        state[node] = 2

    for node in sorted(edges):
        visit(node)

    direct = sorted(reverse.get(target, set()))
    impacted: set[tuple[str, str]] = set()
    queue = deque(direct)
    while queue:
        node = queue.popleft()
        if node in impacted:
            continue
        impacted.add(node)
        queue.extend(sorted(reverse.get(node, set()) - impacted))

    # Topological order of impacted consumers: deepest dependents first,
    # then components that depend on them, for controlled review planning.
    remaining = set(impacted)
    build_order: list[tuple[str, str]] = []
    while remaining:
        ready = sorted(
            node for node in remaining
            if not (edges[node] & remaining)
        )
        if not ready:
            raise ImpactAnalysisError("Unable to derive deterministic impact order.")
        build_order.extend(ready)
        remaining.difference_update(ready)

    def item(key: tuple[str, str]) -> dict:
        record = by_key[key]
        return {
            "component_id": key[0],
            "version": key[1],
            "relative_path": record["relative_path"],
            "source_sha256": record["source_sha256"],
            "api_version": record["api_version"],
        }

    report = {
        "schema_version": 1,
        "target": item(target),
        "direct_dependents": [item(key) for key in direct],
        "transitive_dependents": [item(key) for key in sorted(impacted - set(direct))],
        "review_order": [item(key) for key in build_order],
        "impact_count": len(impacted),
        "graph_verified": True,
        "limitations": [
            "Only exact registered component/version dependency declarations are analyzed.",
            "Undeclared dependencies and runtime-loaded relationships cannot be inferred.",
            "A source/API change is not proven compatible by this graph analysis.",
        ],
        "build_executed": False,
        "tests_executed": False,
        "permissions_granted": False,
        "activation_performed": False,
    }
    canonical = json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    report["report_sha256"] = hashlib.sha256(canonical).hexdigest()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze direct and transitive component dependents.")
    parser.add_argument("--components-root", required=True)
    parser.add_argument("--registry", required=True)
    parser.add_argument("--component-id", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output")
    args = parser.parse_args()
    try:
        report = analyze_impact(
            components_root=args.components_root,
            registry_path=args.registry,
            component_id=args.component_id,
            version=args.version,
        )
    except (ImpactAnalysisError, OSError, ValueError) as exc:
        parser.error(str(exc))
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    print("Impact analysis only: no build, test, load, execution, installation, activation, or permission grant.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
