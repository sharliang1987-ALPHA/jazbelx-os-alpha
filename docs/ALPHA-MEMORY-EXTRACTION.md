# ALPHA MEMORY — Safe Knowledge Extraction Contract

Status: design baseline; not yet an enabled indexing capability  
Branch: `feature/alpha-memory-foundation`  
Scope: structural metadata extracted from explicitly approved project roots

## 1. Purpose

Convert authorized source files into a compact, searchable project graph without retaining complete source files, source excerpts, comments, string literals, or credentials.

This contract defines what an extractor may emit. It does not authorize scanning by itself, enable automatic extraction, or change the existing consent policy.

## 2. Non-goals

- No execution of project code, build scripts, tests, macros, plugins, or package hooks.
- No dynamic loading of project-provided parser extensions.
- No embeddings, cloud upload, telemetry, or network access.
- No automatic inference of user intent, business decisions, or task completion from source code.
- No source-code snippets, complete AST serialization, or raw file contents in SQLite, logs, errors, or audit events.
- No automatic modification of project files.

## 3. Pipeline and trust boundaries

1. **Consent gate** — obtain the active persisted grant and root identity from MemoryStore. Deny if missing, revoked, changed, or ambiguous.
2. **Safe traversal** — SafeIndexer discovers candidate paths under current limits and exclusions.
3. **Verified snapshot** — read through the descriptor-based policy; reject changed files, secret markers, unsupported encodings, and files exceeding limits.
4. **Transient parser** — parse bytes in memory using a pinned, built-in language adapter. Parsing is data processing only; never execute the input.
5. **Sanitizer** — allowlist output fields and reject oversized, malformed, or secret-like identifiers/metadata.
6. **Knowledge candidate** — produce typed records with provenance and stable identifiers. Candidates remain pending until validation and persistence rules are implemented.
7. **Persistence** — a later, separately reviewed store API accepts only sanitized records and verifies the source root remains active.
8. **Revocation** — cancel workers and delete all derived records and search entries associated with the revoked root, preserving only redacted audit metadata.

Every stage must fail closed. A parser failure skips that file; it must not fall back to storing source text.

## 4. Initial extraction allowlist

### Symbols
- module, package, namespace
- type, trait/interface, enum
- function/method, constructor
- constant and static identifier
- field/property only where the parser can identify the declaration safely

For each symbol, retain only:
- project ID and source root ID
- normalized relative path (never an arbitrary absolute host path in exported records)
- language and parser/extractor version
- symbol kind
- qualified identifier (bounded length)
- line range (no source excerpt)
- visibility when reliably available
- declaration fingerprint derived from normalized structural tokens
- source commit when supplied by a trusted local Git metadata reader

### Relations
- contains/defines
- imports/references module
- calls symbol only when statically resolved with high confidence
- implements/extends type only when parser provides a direct syntactic relation

Relations must include confidence and provenance. Do not guess dynamic dispatch, reflection, generated code, or unresolved targets.

### Explicit exclusions
- comments and docstrings in the first version
- string and byte literals
- environment/config values
- function bodies and source snippets
- raw AST nodes or serialized parser trees
- credentials, tokens, personal data, and arbitrary literal values
- inferred runtime behavior

Documentation and natural-language project notes require a separate extractor and explicit review workflow. They must not be silently treated as confirmed facts or decisions.

## 5. Parser adapter contract

Each built-in adapter must declare:
- supported language and syntax versions
- parser crate and pinned dependency version
- maximum input bytes, syntax-tree nodes, nesting depth, and parse duration
- supported symbol and relation kinds
- deterministic output ordering
- behavior on syntax errors and partial parses
- sanitizer version

Adapters receive a bounded byte slice and immutable source metadata. They return typed candidate structures only. They cannot access the filesystem, network, SQLite, environment variables, process execution, or host APIs.

Initial implementation order:
1. Rust declarations and module/import relations.
2. TypeScript/JavaScript declarations and import relations.
3. Python declarations and import relations.
Other languages remain metadata-only until separately tested.

Use maintained parser libraries with syntax trees; do not build a regex-based parser for source semantics. Parser dependencies must be pinned and included in dependency review. No parser is selected or added by this design document alone.

## 6. Determinism, identity, and change tracking

- Stable symbol identity: project ID + root ID + normalized relative path + language + qualified name + symbol kind.
- Declaration fingerprint changes when the sanitized structural declaration changes.
- File content hash may be used transiently for change detection, but raw source bytes and full-file hashes must not become searchable knowledge.
- Re-indexing the same commit and extractor version must yield the same ordered candidates.
- A rename or move is represented as removal plus addition until a separately tested rename detector exists.
- Commit metadata is trusted only when read from a local Git repository beneath the approved root; never execute Git hooks or external filters.

## 7. Resource limits and cancellation

Initial ceilings (subject to tests and configuration):
- 512 KiB maximum source snapshot per file (existing policy default)
- 32 MiB total bytes examined per scan (existing SafeIndexer default)
- 5,000 candidate files per scan (existing SafeIndexer default)
- 12 directory levels (existing SafeIndexer default)
- parser-specific AST node and nesting ceilings
- bounded output records per file and per scan
- cooperative cancellation before parse, during bounded parser traversal where supported, and before candidate acceptance

A parser that cannot be interrupted must run only on a small bounded input and behind a worker boundary. Process isolation is a later hardening requirement before untrusted multi-tenant use.

## 8. Persistence and provenance requirements

A persisted structural record must carry:
- record ID and project ID
- source root ID and normalized relative path
- source commit (nullable)
- extractor name/version
- language, symbol kind, qualified name
- declaration fingerprint
- line range
- observed and recorded timestamps
- confidence and verification state

Structural extraction produces technical references, not business facts. It must not write `confirmed_decision`, `user_preference`, or `verified_event` records. Those kinds require explicit user input or a separately verified event source.

The existing `knowledge_records` content field is not automatically suitable for parser output. A dedicated typed schema or strict structured serializer must be reviewed before persistence is implemented.

## 9. Security and privacy tests required before enabling

- secret-like identifier and metadata rejection
- parser crash, malformed input, deeply nested input, and oversized tree tests
- deterministic output tests
- no source text, comments, or literals in serialized candidates
- root replacement and file mutation rejection
- cancellation and revocation during parse and immediately before persistence
- no records or FTS entries after revocation
- no filesystem, network, subprocess, environment, or database access from adapters
- fuzzing for each parser adapter
- golden fixtures with explicit expected symbols and relations

## 10. Rollout gates

1. Approve this contract and its data minimization rules.
2. Add typed in-memory candidate models and sanitizer tests only.
3. Select and pin the first parser dependency after reviewing license, maintenance, attack surface, and build impact.
4. Implement Rust adapter in isolation; do not persist candidates yet.
5. Add deterministic fixtures, fuzz targets, and resource-limit tests.
6. Review candidate samples for accidental source/literal leakage.
7. Design a dedicated persistence schema and transaction/revocation integration.
8. Only then enable opt-in extraction for a test project root.

No production, ISO, Cloud sync, or ALPHA ASSISTANT integration is authorized by this plan.
