# ALPHA Native Component SDK v0.1

## Objective
Allow ALPHA and its developers to create first-party native components in the OS repository, validate them, build them reproducibly, and integrate them through explicit OS/runtime contracts. A component is not considered native merely because it is a Python script or a downloaded package.

## Initial implementation
- `alpha-layer/component-sdk/templates/rust-library/`: first-party Rust library template with component manifest and Cargo package.
- `alpha-layer/component-sdk/alpha_component_new.py`: standard-library-only project generator. It creates a new project directory and refuses to overwrite an existing destination.
- `ci/test-alpha-component-sdk.py`: four tests defined for generation, overwrite refusal and invalid identifiers/names.

Example invocation from the repository root:
```sh
python3 alpha-layer/component-sdk/alpha_component_new.py \
  alpha-layer/components/image-tools \
  --id org.jazbelx.image-tools \
  --name 'Image Tools'
```

The generator only creates source scaffolding. It does not compile, install, activate, grant permissions, modify the live OS, or run generated code.

## Native component kinds
1. Rust library (`rlib`): linked into a specific approved consumer.
2. CLI tool: separate executable, invoked only through Runtime capability grants.
3. User service: separate supervised process with per-user state.
4. System service: privileged integration requiring explicit administrative approval.
5. Kernel module: out of initial scope; requires separate ABI, signing, compatibility and recovery design.

## Required component manifest
Each component must declare a stable ID, semantic version, component kind, API version, target, source tree digest, locked dependencies, build settings, effects, requested permissions, test evidence, SBOM and provenance. Declared effects are not granted permissions.

## Integration lifecycle
`DRAFT -> PROPOSED -> STATICALLY_VALIDATED -> BUILT_IN_ISOLATION -> TESTED -> REVIEWED -> APPROVED -> STAGED -> INTEGRATED -> AVAILABLE`.

Permission grants remain separate from build approval. Runtime is the only execution/supervision boundary. BUILD ENGINE owns isolated compilation and artifact provenance. Permission Broker authorizes sensitive effects. OS integration owns transactional activation and rollback.

## Safety and reliability requirements
- No arbitrary host build or host fallback.
- No dynamic loading into Agent processes by default.
- Prefer separate processes for services and tools.
- Stable versioned API/ABI and explicit compatibility declarations.
- Offline pinned toolchains and dependency lockfiles.
- Build/test in verified isolation with resource limits and no network by default.
- Verify hashes, signatures/provenance, SBOM and license evidence.
- Stage changes, preserve last-known-good version, health-check and rollback atomically.
- User-visible voice confirmation for sensitive changes; low-risk reversible project-local work can proceed within granted scope.

## Current limitations
The SDK is a source scaffold and project generator only. BUILD ENGINE currently blocks compilation because verified native isolation is not yet implemented. There is no stable plugin ABI, component installer, activation manager, or live ISO integration. The four tests are defined but have not been executed. Do not label components built, installed, or operational until those stages are implemented and verified.
## Static manifest validator — implementation update

Added `alpha-layer/component-sdk/alpha_component_validate.py`, using Python's
standard-library TOMllib parser. It rejects unknown manifest keys, unsupported
schema/API versions and component kinds, invalid semantic versions, unknown or
duplicate requested capability identifiers, unknown or duplicate declared effects,
network-enabled build profiles, mismatched Cargo package versions, symlinked
component roots/source entries, oversized files, missing lockfiles and unsupported
Cargo configuration.

The first validator profile is intentionally dependency-free: it accepts only a
version-4 Cargo.lock with an empty package list and a Cargo manifest matching the
minimal Rust `rlib` template. It rejects external Cargo dependencies and build-script
or extra package configuration until dependency provenance and isolated build controls
are implemented. `VALIDATED_STATICALLY` means only that these structural checks pass;
it does not mean the source is safe, compiled, tested, signed, installed or authorized.

Nine tests are defined for the valid template and adversarial cases. They have not
been executed. Validation does not grant permissions and does not invoke Cargo.
## ABI v1.0

The versioned ABI contract and dependency-free Rust crate are in `alpha-layer/component-sdk/abi/`.
They define C-layout descriptors, host callbacks, explicit status codes and create/handle/destroy lifecycle.
The ABI is not a permission grant, dynamic loader, sandbox or stable cross-compiler shared-library ABI.
Untrusted components must execute out-of-process under ALPHA Runtime; in-process native code can corrupt its host.
The ABI crate includes two unit tests, but they have not been compiled or executed.
## Local component registry

`alpha-layer/component-sdk/alpha_component_registry.py` provides a metadata-only local catalog.
It accepts only components that pass the static manifest validator and reside beneath an explicitly
approved components root. It records component identity/version, relative path, source SHA-256,
source size/count, timestamp and the state `STATICALLY_VALIDATED`.

Example:
```sh
python3 alpha-layer/component-sdk/alpha_component_registry.py add \
  alpha-layer/components/image-tools \
  --components-root alpha-layer/components \
  --registry ~/.local/share/alpha/component-registry.json
python3 alpha-layer/component-sdk/alpha_component_registry.py list \
  --registry ~/.local/share/alpha/component-registry.json
```

Registration is idempotent for identical content and rejects a changed source under the same
component ID/version. The registry uses an exclusive lock and atomic replacement. It does not
compile, install, activate, execute, or grant permissions. Six adversarial tests are defined;
they have not yet been run.
## Component Factory orchestrator

`alpha-layer/component-sdk/alpha_component_factory.py` connects the scaffold generator, static
manifest validator and metadata-only registry. It requires an existing, non-symlink components
root and refuses to overwrite an existing component directory. It derives a safe directory name
from the component ID, creates the Rust library scaffold, validates it and registers its source
digest.

Example:
```sh
python3 alpha-layer/component-sdk/alpha_component_factory.py create \
  --components-root alpha-layer/components \
  --id org.jazbelx.image-tools \
  --name "Image Tools" \
  --registry ~/.local/share/alpha/component-registry.json
```

The result is only `STATICALLY_VALIDATED` and `BUILD_PENDING`. The orchestrator never invokes
Cargo, executes component code, installs files, activates services or grants permissions. If a
later validation/registration stage fails, the generated directory is retained for inspection;
the tool does not automatically delete user work. Five integration tests are defined but have
not yet been executed.
## BUILD ENGINE adapter — fail-closed

`alpha_component_build.py` connects the component SDK to the existing `alpha_build_engine`
foundation. It revalidates the component, requires an exact registry identity/version/path/source
digest match, checks that the build workspace already exists as an absolute non-symlink directory,
and reads the approved toolchain registry.

The current `toolchains.toml` is intentionally empty. Therefore the expected result today is
`BLOCKED / TOOLCHAIN_NOT_REGISTERED`. If a toolchain is later registered and its executable hash
and sysroot validate, the adapter still calls `NativeBuildRunner`, which currently blocks because
the verified native isolation backend is not implemented. There is no host compiler fallback.

The adapter does not create workspaces, fetch toolchains, run Cargo, write artifacts, alter
registry lifecycle state, install components or grant permissions. Four tests are defined for
the empty toolchain registry, source tampering, workspace validation and project containment;
they have not yet been executed.
## Evidence-gated Component Lifecycle Manager

`alpha_component_lifecycle.py` stores append-only lifecycle events in a separate ledger; it does
not mutate the component registry. Events are bound to the exact component ID, version and
registered source SHA-256. The allowed path is REGISTERED -> BUILD_PENDING -> BUILT -> TESTED ->
APPROVED -> INTEGRATED -> ACTIVE. ACTIVE may move to DISABLED or ROLLED_BACK; DISABLED may move
to ACTIVE or ROLLED_BACK; ROLLED_BACK may return to BUILD_PENDING for a new attempt.

BUILT, TESTED, APPROVED, INTEGRATED, ACTIVE, DISABLED and ROLLED_BACK require named JSON evidence
files. The ledger stores each evidence file's SHA-256 and a sequence number using locked atomic
writes. It does not interpret evidence contents, verify signatures, perform an approval, compile,
test, install, activate, disable, rollback, execute code or grant permissions. In particular,
recording an APPROVED event is only an audit assertion until a trusted approval-signature
verifier and Permission Broker integration exist.

Eight tests are defined in `ci/test-alpha-component-lifecycle.py`; they have not yet been run.
The ledger is local metadata, not a tamper-proof audit log against an administrator who can rewrite
the file and its lock.

## Exact-version Component Dependency Resolver

`alpha_component_dependencies.py` resolves dependencies declared in an optional
`component-dependencies.toml`, preserving the v1 component manifest and registry schema.
Each entry requires an exact component ID, semantic version and API version. The resolver
rejects missing or duplicate dependencies, unsupported API versions, dependency cycles,
unregistered roots, symbolic links, changed source digests and paths outside the approved
components directory.

The output is a deterministic dependency-first build order and a canonical lock payload
with SHA-256. Resolution is metadata-only: it does not compile, test, install, activate,
execute or grant permissions. Version ranges, automatic upgrades, capability-conflict
policy and transitive ABI compatibility negotiation are not implemented yet.

Example declaration:
```toml
schema_version = 1

[[dependency]]
id = "org.jazbelx.core"
version = "0.1.0"
api_version = "1"
```

Example:
```sh
python3 alpha-layer/component-sdk/alpha_component_dependencies.py \
  alpha-layer/components/image-tools \
  --components-root alpha-layer/components \
  --registry ~/.local/share/alpha/component-registry.json \
  --output /tmp/alpha-component-lock.json
```

Five tests are defined in `ci/test-alpha-component-dependencies.py`; they have not yet
been executed.


## Static Component Compatibility Analyzer

`alpha_component_compatibility.py` analyzes the resolved component graph without loading or
executing native code. It revalidates every registered component and checks that requested
permissions have corresponding declared effects. Missing effect declarations are errors;
declared effects without corresponding requested permissions are warnings for least-privilege
review. It emits a deterministic JSON report with a SHA-256 digest.

The analyzer deliberately does not claim binary ABI compatibility. Current API version equality
is only a declared-contract check: compiler target, symbol layout, calling convention, and
runtime compatibility still require a future ABI fingerprint and integration tests. It does
not grant permissions, build, install, or activate components.

Five tests are defined in `ci/test-alpha-component-compatibility.py`; they have not yet been run.


## Declared ABI Profile Analyzer

`alpha_component_abi_profile.py` compares a component's `component-abi.toml` with a trusted
host profile supplied using `--host-profile`. It checks ABI major/minor, target triple,
pointer width, endianness, Rust edition, panic strategy, component API and required host symbols.
It rejects mismatches and emits a deterministic JSON report with SHA-256.

The Rust library template now includes a declared ABI profile for
`x86_64-unknown-linux-gnu`, 64-bit little-endian, Rust 2021, panic abort, ABI 1.0.
This is a template declaration, not proof that the actual build uses those settings.
The host profile must be generated from the actual build environment by a trusted future
tool; do not copy the template profile and treat it as independent verification.

Six tests are defined in `ci/test-alpha-component-abi-profile.py`; they have not been run.
This analyzer does not inspect compiled ELF symbols, actual Rust struct layout, calling
conventions, or binary artifacts. Its status `DECLARATION_MATCH` means only that the
declared profiles match, not that binary ABI compatibility is proven.


## Component Interface Generator

`alpha_component_interface_generator.py` reads a bounded `component-interface.toml` contract
and generates a Rust trait module at `src/alpha_interface.rs`. The initial type system is
intentionally narrow: `u32`, `u64`, `i32`, `i64`, `bool` and `unit`; function and
parameter names are validated, duplicate names are rejected, and generation refuses to
overwrite existing files or module declarations.

The Component Factory now invokes this generator before static validation and registry
registration. Thus the generated source and interface contract are included in the registered
source digest. The default Rust template contains a small example interface with two methods.

This generates Rust trait declarations only. It does not generate business logic, FFI bindings,
a stable binary ABI, host callbacks, permissions or runtime behavior. It does not compile or
execute the generated code. Six generator tests and updated factory assertions are defined but
have not been run.
