# ALPHA Static Security Engine (SSE)

**Status: prototype v0.1 — local tests pass; not integrated into BUILD ENGINE or ALPHA AGENT.**

SSE is an internal ALPHA OS component. This first increment is an offline, deterministic source-tree scanner using only the Python standard library.

## Implemented in this increment

- Scans a bounded set of source/configuration file extensions.
- Does not follow file or directory symlinks and rejects resolved paths outside the scan root.
- Skips files above the configured byte limit and files that cannot be decoded as UTF-8.
- Detects a narrow initial set of private-key, cloud-access-key and credential-assignment patterns.
- Emits stable findings with rule ID, severity, relative path, line number and SHA-256 of the scanned file.
- Produces JSON through `ScanReport.to_json()`.

## Command-line scan

```sh
PYTHONPATH=alpha-layer/security-engine python3 -m alpha_static_security --root /path/to/repository --fail-on-findings
```

The command emits a JSON report. With `--fail-on-findings`, exit status is `1` when matches exist, `0` when none exist, and `2` for invalid input or scan errors. A match requires manual review; it is not proof of an active credential.

## Run tests

```sh
PYTHONPATH=alpha-layer/security-engine python3 -m unittest discover -s alpha-layer/security-engine/tests -v
```

## Security limits / non-claims

This is not comprehensive SAST, dependency analysis, malware detection, secret verification or a substitute for human review. Pattern matches can be false positives; absence of findings does not prove a repository is safe. It does not execute source, resolve dependencies, access the network, modify files or approve builds. It is not yet called by BUILD ENGINE, Repository Acquisition or ALPHA AGENT. Integration must pass through the shared permission and native Runtime boundaries and must preserve source/commit provenance.

Next gates: expand rule fixtures and false-positive tests; add archive/manifest and dependency-lock checks; define SARIF-compatible output; pin scanner version/rule-set hash; then add a read-only BUILD ENGINE adapter with fail-closed behavior.
