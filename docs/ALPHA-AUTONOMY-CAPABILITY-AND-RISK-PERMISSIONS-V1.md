# ALPHA — extensible capabilities and risk-based permissions v1

Status: design contract. This document does not itself grant device permissions or implement new capabilities.

## Product principle

ALPHA must be broadly capable and extensible, not constrained to a permanently closed task catalog. It should be able to understand goals, plan work, discover and combine available capabilities, create and improve tools, and verify outcomes across authorized desktop and mobile environments.

The permission model limits sensitive actions, not ALPHA's ability to think, discuss, plan, create, or perform routine work inside its authorized scope.

## Capability scope

The capability system should support, as available:
- conversational reasoning and research;
- project memory and cross-session continuity;
- file, document, code, image, audio, and video creation;
- development, testing, debugging, and controlled software installation;
- desktop and mobile interaction through platform-specific adapters;
- local data analysis, scheduling, and workflow automation;
- discovery, composition, and controlled development of new tools.

No task catalog should be treated as a permanent ceiling. Capability availability must be discovered at runtime and reported honestly. Physical resources, OS APIs, network access, model quality, licensing, and platform policies remain real constraints.

## Autonomy by risk

### Routine — autonomous within granted scope
Examples: read approved project files, organize workspace files, draft or revise artifacts, run approved local tests, generate assets, inspect logs, and perform reversible internal workflow steps.

No repeated confirmation is needed when the action is low-risk, reversible, and already covered by a valid grant.

### Sensitive — specific permission required
Examples: access sensitive personal data, install software, change system settings, modify security configuration, access resources outside the normal workspace, or use device capabilities with privacy implications.

Permission must be scoped to the principal, capability, resource, operation, limits, duration, and revocation method.

### High impact — explicit confirmation required
Examples: delete or irreversibly modify important data, publish externally, send messages to third parties, make purchases or payments, change account/security ownership, disclose sensitive data, perform privileged system changes, or take actions with material third-party consequences.

Approval must identify the exact action, target, and relevant content; expire; and be non-reusable. A voice command is not by itself proof of identity or authorization.

### Denied
Bypassing OS security, concealing activity, covert persistence, evading revocation, or exceeding the user's granted authority.

## Runtime architecture

1. Agent interprets the goal and creates a plan.
2. Capability Registry discovers typed tools and their declared scope.
3. Policy Evaluator classifies action risk and checks current grants.
4. Permission Broker obtains approval when required.
5. ALPHA Runtime executes within isolation and resource limits.
6. Observer verifies postconditions and captures audit provenance.
7. Agent reports what succeeded, failed, or remains pending.

The Agent must not execute arbitrary shell commands as an implicit fallback when a capability is missing. New tools must be developed and tested in a controlled workspace before they can be registered for use.

## User experience

- Do not interrupt the user for every harmless operation.
- Explain why a sensitive permission is needed, what resource it affects, and how long it lasts.
- Allow deny, approve once, or grant a narrow reusable scope where appropriate.
- Make running work visible and cancellable.
- Support spoken approval only when device/account authentication and exact action binding are satisfied; otherwise require an authenticated UI confirmation.
- Log action metadata and outcomes, not raw microphone audio by default.

## Acceptance tests

- A routine reversible workspace task completes without repeated approval.
- An action outside the granted workspace is blocked or requests the precise additional permission.
- A destructive action requires confirmation bound to its exact target.
- A spoken request cannot elevate privileges by itself.
- Revoking a grant prevents subsequent use.
- Tool discovery never bypasses Runtime or Permission Broker.
- A missing capability is reported honestly; no unsafe shell fallback occurs.
- ALPHA can propose and develop a new tool in an isolated workspace, test it, and request registration without self-granting production privileges.
- Every completed action has verifiable outcome and audit provenance.

## Status boundaries

This contract defines intended architecture. It does not claim ALPHA currently has universal desktop/mobile control, arbitrary tool generation, or full voice interaction. Each capability must be implemented, tested on its target platform, and separately authorized before being called operational.


## Executable policy evaluator — implementation status

A first standalone evaluator now exists at
`alpha-layer/config/includes.chroot/usr/lib/alpha/agent/alpha/action_policy.py`.
It classifies routine, sensitive, high-impact, and denied requests. Routine work is
allowed only when a non-revoked, unexpired grant matches the principal, capability,
operation, and resource scope. Sensitive operations request a separate permission.
High-impact operations require exact confirmation and still require a separate
permission/execution check. Security-boundary changes and prohibited generic shell
operations fail closed.

The evaluator does not execute actions, issue grants, authenticate a voice, or replace
the existing Permission Broker. It is not yet wired into the API, Runtime, desktop UI,
or mobile adapters.

Unit tests were added in `ci/test-alpha-action-policy.py`; they have not been run.
This is source implementation, not an operational autonomy claim.


## Metadata-only capability registry — implementation status

A first extensible registry is implemented at
`alpha-layer/config/includes.chroot/usr/lib/alpha/agent/alpha/capability_registry.py`.
It validates bounded manifests, canonical IDs, semantic versions, typed input declarations,
known effect labels, optional SHA-256 source digests, and duplicate IDs. New entries remain
`proposed`; registration explicitly returns `permissions_granted=false` and
`executable=false`. The registry exposes no execution, grant, approval, or activation API.

Tests are in `ci/test-alpha-capability-registry.py`; they have not been run.
This registry is not yet connected to the existing static capability catalog, Permission
Broker, worker, or isolation Runtime. In particular, the existing Runtime protocol remains
preflight-only. No dynamic capability is operational as a result of this change.


## Capability lifecycle transitions — implementation status

The metadata registry now models explicit transitions:
`proposed -> validated -> approved -> available`, with a separate
`disabled` state. Validation requires a source digest matching the manifest,
a SHA-256 test-report digest, a named sandbox profile, and a passing sandbox
result. Review records a reviewer identity and review reference. Availability
records separate Permission Broker and Runtime profile references.

These fields are lifecycle evidence references only. This in-memory registry does
not authenticate reviewers, verify the test report, validate the sandbox attestation,
mint or verify broker grants, or authorize Runtime execution. A caller cannot turn
these metadata transitions into execution permission. The Permission Broker and
Runtime must independently verify their own grants and execution constraints.

Four additional lifecycle tests were added to
`ci/test-alpha-capability-registry.py`; none of the registry tests have been run.


## Permission Broker bridge — bounded implementation

A narrow adapter now exists at
`alpha-layer/config/includes.chroot/usr/lib/alpha/agent/alpha/capability_broker.py`.
It accepts only a canonical `CapabilityManifest` in AVAILABLE state with complete
lifecycle evidence, and maps only declared `read`, `write`, or `delete` effects
to the existing workspace Permission Broker. All paths remain confined to that
broker's workspace. The adapter rejects execution, network, external, device-control,
and other unsupported effects rather than silently authorizing them.

Approval-ticket digests now optionally bind `capability_id`, so a ticket created
for one capability cannot be replayed as another capability's ticket. Legacy
actions without a capability ID retain their previous digest format.

Tests were added in `ci/test-alpha-capability-broker.py` (7 cases). They have not
been executed. This adapter does not provide universal capability authorization,
does not verify reviewer identity or external sandbox attestations, and is not yet
wired into the Agent API or task worker. The Runtime still independently controls
whether any operation can execute.


## Worker capability routing — partial integration

The fixed worker now accepts an optional capability resolver. A
`workspace_read_file` task that includes `capability_id` must resolve to a
canonical AVAILABLE manifest and passes through `authorize_registered_capability`
before the file descriptor is opened. If the resolver is absent, returns no
manifest, or the manifest is not eligible, the tagged task fails closed.
The worker runtime builder exposes this resolver as an explicit dependency.

Legacy fixed-catalog reads without `capability_id` retain their existing path for
backward compatibility; they are not dynamically registered capabilities.
The API lifespan and workflow executor do not yet instantiate or inject a
persistent registry. The current registry is in-memory, so this change is an
integration seam and not yet an end-to-end operational capability lifecycle.

Tests were added in `ci/test-alpha-worker-capability-routing.py` (4 cases).
They have not been executed. No task queue schema, API behavior, or Runtime
execution protocol was expanded by this change.

## Persistent capability registry — implementation status

A SQLite-backed store now exists at `alpha/capability_store.py`. It persists capability
manifests, lifecycle state, revision numbers, and transition events. Updates use
`BEGIN IMMEDIATE`; event rows have update/delete rejection triggers; the database file
is set to owner-only mode. Reads verify a SHA-256 over the complete stored manifest
including lifecycle state and approval evidence, not merely the static capability definition.

The runtime configuration now includes `ALPHA_CAPABILITY_DATABASE_PATH`, defaulting to
`./data/capabilities.sqlite3`. `build_worker()` constructs the persistent store and injects
its `get` resolver into the worker. Thus capability-tagged workspace reads can resolve
persisted manifests across worker invocations. The registry remains separate from actual
Permission Broker grants and Runtime execution authorization.

Seven persistence tests plus a tamper-detection test are defined in
`ci/test-alpha-capability-store.py`; they have not been run. The database path is currently
configured through the existing settings mechanism and should be set to an absolute
per-user data path in the packaged service configuration before ISO integration.
SQLite integrity digests detect accidental or unauthorized content changes when read,
but do not provide cryptographic protection against an attacker who can rewrite both
the database and its stored digest. Stronger tamper resistance requires an external
protected key or OS-backed trust anchor, which is not claimed here.
## API and user-service wiring — partial completion

The FastAPI lifespan now initializes `PersistentCapabilityRegistry` from
`settings.capability_database_path` and clears the process reference on shutdown.
The existing read-only `/api/v1/capabilities` built-in catalog endpoint is preserved.
Two owner-authenticated endpoints were added:

- `GET /api/v1/capabilities/registered` lists persisted manifests and lifecycle state.
- `POST /api/v1/capabilities/propose` validates and persists a metadata-only proposal.

Proposal registration explicitly reports `permissions_granted: false` and `executable: false`;
it does not validate source code, approve a reviewer, create a broker grant, or enable Runtime.
The per-user service bootstrap now sets `ALPHA_CAPABILITY_DATABASE_PATH` to
`~/.local/share/alpha/agent/capabilities.sqlite3`, avoiding the relative `./data` default
for the packaged user service.

Six static API/service contract tests were added in
`ci/test-alpha-capability-api-contract.py`. They have not been executed. The persistent
store is initialized in the API process, and the one-shot worker constructs its own store
against the same configured database path. No autonomous background worker or task
execution was enabled by this integration.
## Static capability source inspection — first implementation

Added `alpha/capability_validator.py`, a bounded Python-only static inspector. It
checks a source SHA-256 against the registered manifest, limits source bytes, lines
and AST nodes, parses syntax without executing it, and reports disallowed imports,
dynamic execution calls, selected process/network/file mutation primitives, and
global-state declarations. It produces a deterministic report digest.

The authenticated API endpoint `POST /api/v1/capabilities/validate-static` accepts
the registered capability ID, source text and SHA-256. It only accepts PROPOSED
capabilities whose declared source digest matches. It returns findings and explicitly
reports `sandbox_executed: false` and `validation_state_changed: false`.

This is a triage layer, not a security proof: AST inspection cannot establish runtime
safety, cannot reliably detect every dynamic behavior, and does not run tests. The
current implementation supports Python source only. A clean static report does not
call `record_validation`, approve the capability, grant permissions, or enable execution.
A separate isolated test runner and independently verifiable execution evidence remain
required before the registry can transition to VALIDATED.

Six validator tests and one additional API contract test were added. They have not
been executed; no claim of passing tests or sandbox validation is made.
## Dependency inspection — implementation status

Added `alpha/dependency_inspector.py` and the authenticated endpoint
`POST /api/v1/capabilities/inspect-dependencies`. It parses Python AST and classifies
imports as standard-library, declared local modules, or external modules. It detects
dynamic import calls and produces a deterministic report digest. It never imports,
downloads, resolves, or installs submitted packages.

The endpoint accepts only an existing PROPOSED capability and source matching its
registered SHA-256. The response explicitly reports `dependencies_installed: false`.
External modules are inventory findings, not an approval or an installation plan.
A future lockfile resolver must verify exact versions, hashes, licenses, provenance,
and offline availability before an artifact can enter an isolated test environment.

Five dependency-inspector tests and one API contract test were added. They have not
been executed. The Rust isolation protocol remains preflight-only; process execution,
authenticated IPC, deadlines, and an effective sandbox are not implemented. No
submitted capability source is executed by this stage.
## Offline dependency lock validation — first implementation

Added `alpha/dependency_lock.py`, a dependency-free JSON lock validator. It enforces
schema version 1, an explicit Python minor target, bounded package count, unique
normalized names, exact pinned versions, wheel filenames, SHA-256 artifact hashes,
declared license identifiers, and the fixed source identifier `pypi.org`.
Wheel distribution/version identity is checked against the lock entry, and all
declared artifact hashes are retained in the parsed result.

The authenticated API endpoint `POST /api/v1/capabilities/validate-lockfile` checks
that the capability is still PROPOSED and that its source digest matches the
registered manifest. It validates the lockfile and returns a deterministic lock
digest. It does not contact package indexes, download artifacts, inspect wheel
contents, install dependencies, or approve the capability.

Ten lockfile tests and one API contract test are now defined. They have not been
executed. This is strict lockfile validation, not a complete dependency resolver:
artifact acquisition, wheel RECORD verification, metadata/license verification,
transitive dependency closure, platform tag compatibility, and offline cache
verification remain future work. The license field is declared metadata, not yet
independently verified against the artifact.
## Content-addressed artifact store — first implementation

Added `alpha/artifact_store.py`. The store accepts a binary stream and a package
record produced by the validated dependency lock. It writes to a private,
service-owned directory, applies a 256 MiB streaming limit, calculates SHA-256
while writing, and publishes the artifact under its content digest only when
the digest matches one of the lockfile hashes. Publication uses a same-directory
hard link to avoid replacing an existing object. Repeated insertion is idempotent
only after re-hashing and size-checking the existing object.

The store uses no-follow opens for the root directory and stored objects, private
directory/file permissions, fsync, bounded reads, and cleanup of incomplete writes.
`verify()` re-hashes a stored object before reuse. The store does not extract wheel
archives, inspect wheel metadata/RECORD, import code, resolve dependencies, download
artifacts, install packages, or execute submitted code.

Six local unit tests are defined for insertion, idempotency, hash mismatch, empty
input, corruption detection, and invalid identifiers. They have not been executed.
The store is not yet wired into an HTTP upload endpoint or service bootstrap; this
avoids adding an unverified multipart dependency to the ISO. The next stages are
wheel archive/metadata verification, explicit artifact-store path configuration,
and only then a bounded authenticated ingestion API.
## Wheel Inspector — first structural verification implementation

Added `alpha/wheel_inspector.py`. It accepts bounded wheel bytes, verifies the
whole-file SHA-256 against the approved artifact digest, opens the ZIP in memory
without extracting it, and checks member count, per-member and aggregate uncompressed
size, compression ratio, duplicate/unsafe paths, symlinks, and encrypted entries.
It requires one matching `.dist-info/METADATA`, `WHEEL`, and `RECORD`; checks the
distribution name and version against the lock; reads declared compatibility tags;
and verifies each RECORD SHA-256 and byte count against the archive member contents.

The inspector returns license-expression metadata and identifies license files,
but does not establish legal license compliance or verify that the declared license
matches the actual license text. It does not import, install, or execute package code.
Archive processing is bounded but has not yet been fuzzed or tested against a broad
real-world wheel corpus. ZIP central-directory parsing and malformed archive behavior
still require adversarial validation.

Five tests were added for a valid fixture, RECORD tampering, metadata name mismatch,
whole-file digest mismatch, and path traversal. Test fixture newline escapes were
corrected after source review. The tests have not been executed. The inspector is not
yet connected to Artifact Store or an authenticated ingestion endpoint.