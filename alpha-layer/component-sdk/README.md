# ALPHA Native Component SDK

Estado: contrato inicial y plantilla Rust; no es todavía un compilador ni un instalador operativo.

El SDK permite definir componentes nativos de ALPHA como proyectos versionados y reproducibles. Un componente puede ser una biblioteca Rust, un servicio supervisado, una herramienta CLI o, en fases posteriores, un módulo del sistema. No se permite que un componente se declare a sí mismo instalado, aprobado o privilegiado.

## Tipos iniciales
- `rust-library`: biblioteca Rust enlazada por consumidores explícitos.
- `user-service`: servicio de usuario supervisado por ALPHA Runtime.
- `cli-tool`: ejecutable invocable mediante un contrato de capacidades.
- `system-service`: servicio de sistema; requiere revisión y autorización administrativa explícita.

## Estructura mínima
```text
my-component/
  component.toml
  Cargo.toml
  src/lib.rs
  tests/
```

`component.toml` declara identidad, versión, tipo, API, efectos, permisos solicitados, dependencias y objetivo de compilación. La declaración no concede permisos.

## Ciclo de vida obligatorio
1. Crear desde una plantilla versionada.
2. Validar manifiesto, fuentes, dependencias y licencias.
3. Resolver toolchain offline fijada por hash.
4. Compilar en BUILD ENGINE únicamente cuando exista aislamiento nativo verificado.
5. Ejecutar pruebas en perfil aislado y producir reporte firmado/hash.
6. Generar SBOM, provenance y hashes del artefacto.
7. Registrar como `PROPOSED`, luego `VALIDATED`.
8. Revisión humana para componentes con efectos sensibles o integración de sistema.
9. Autorizar capacidades por separado en Permission Broker.
10. Instalar de forma transaccional en staging, activar mediante Runtime/OS integration y conservar rollback.

## Límites actuales
- La plantilla no se compila en el host.
- BUILD ENGINE bloquea la ejecución hasta que exista un backend Linux aislado, probado y verificado.
- No hay instalador nativo ni ABI estable de plugins todavía.
- No se cargan bibliotecas dinámicas arbitrarias dentro del proceso del Agent.
- El contrato de componentes no reemplaza Runtime, Permission Broker ni BUILD ENGINE.

## Primer objetivo
Estabilizar un ABI de componentes Rust basado inicialmente en bibliotecas versionadas y llamadas explícitas desde consumidores autorizados. Mantener procesos separados para componentes que necesiten servicios, red o efectos sobre el sistema.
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

## Registry path hardening

The registry now rejects a symbolic-link components root and a symbolic-link registry
destination or parent directory before registration. Dedicated regression tests were added
to `ci/test-alpha-component-registry.py`. These changes are source-reviewed only; the tests
have not yet been executed.


## Native artifact verifier

`alpha_component_artifact.py` verifies a real, already-built artifact without executing it.
It confines the artifact to an approved artifact root, rejects symlinks and special files,
enforces a 2 GiB size ceiling, computes SHA-256 from the actual bytes, and checks ELF64
class, little-endian encoding and machine against a supported Linux target triple.
For Rust `.rlib`/`.a` archives it parses bounded ar member headers and requires at least
one ELF64 object with the expected machine; malformed or truncated archives are rejected.

The emitted JSON report binds component ID/version, registered source digest, target triple,
declared ABI-profile digest, actual artifact digest, size, format and architecture. The report
can be supplied as `artifact.json` evidence to the lifecycle ledger's BUILT transition.

Example after a separately authorized isolated build:
```sh
python3 alpha-layer/component-sdk/alpha_component_artifact.py /path/to/component.rlib \\
  --artifact-root /path/to/approved-build-output \\
  --id org.jazbelx.example --version 0.1.0 \\
  --source-sha256 <registered-source-sha256> \\
  --target-triple x86_64-unknown-linux-gnu \\
  --abi-profile-sha256 <trusted-host-abi-profile-sha256> > artifact.json
```

Scope is intentionally limited: this is not a signature verifier, SBOM generator, full
ELF/linker validation, symbol/layout ABI proof, provenance attestation or sandbox. The
source digest and ABI profile digest must come from independently verified sources. It
does not compile, execute, install or activate anything. Six adversarial tests are defined
in `ci/test-alpha-component-artifact.py`; they have not yet been run.


## BUILT evidence validation hardening

The lifecycle manager no longer accepts the mere presence of `artifact.json` as proof of a
successful build. A `BUILT` transition now requires both `artifact.json` and `build_record.json`.
It parses both JSON objects and binds component ID, version, registered source SHA-256, target
triple, ABI profile digest and actual artifact digest across the two records. It rejects
unsupported artifact formats/targets, malformed digests, invalid sizes, or verifier claims
that the artifact was executed or installed.

The build record must independently attest `build_executed`, `isolation_verified` and
`toolchain_verified` as true and include a valid toolchain SHA-256. This is structural
consistency validation, not cryptographic signature verification: a future trusted BUILD
ENGINE attestor must generate and authenticate that record. Until that attestor exists, the
lifecycle manager must not be treated as proof that a build actually occurred.

Lifecycle regression tests now cover a valid matching evidence pair, a mismatched source
digest and an unverified isolation claim. These tests are defined but have not yet been run.



## Deterministic component package builder

`alpha_component_package.py` creates a non-installing ZIP package from a statically validated
component, its registered source tree, an already-built native artifact, and matching artifact
and build evidence. It revalidates the current source digest against the local registry, hashes
the actual artifact bytes, checks the artifact/build evidence binding, and rejects symlinks,
source-tree changes, unsupported targets/formats, malformed digests, oversized inputs, duplicate
package paths, and output overwrite attempts.

The package contains the selected Rust/TOML source files and Cargo.lock, the native artifact,
the artifact-verifier report, the build record, and a canonical JSON manifest with SHA-256
identities. ZIP entries use fixed timestamps, stable ordering and no compression to keep package
creation deterministic and avoid spending CPU on already-compressed or large native payloads.
The manifest explicitly marks the package `PREPARED_NOT_INSTALLED`; packaging never grants
permissions, installs, activates or executes code. It is not yet a signed package, SBOM, trusted
provenance attestation, or installer input accepted by the OS.

Example (only after independently verified build evidence exists):
```sh
python3 alpha-layer/component-sdk/alpha_component_package.py alpha-layer/components/example \\
  --components-root alpha-layer/components \\
  --registry ~/.local/share/alpha/component-registry.json \\
  --artifact /approved/build-output/component.rlib \\
  --artifact-evidence /approved/evidence/artifact.json \\
  --build-record /approved/evidence/build_record.json \\
  --output /approved/packages/example.alpha.zip
```

Four adversarial tests are defined in `ci/test-alpha-component-package.py`. They have not yet
been executed. The package builder must remain blocked in real operation until BUILD ENGINE
can produce authenticated build evidence from a verified isolated build.


## Read-only component package inspector

`alpha_component_package_inspector.py` inspects a component ZIP without extracting files or executing payloads. It rejects non-canonical paths, traversal, duplicate names, encrypted entries, directories, symbolic links, non-regular entries, compressed entries, unsupported or excessive sizes, unexpected files, malformed JSON and duplicate JSON keys.

It recomputes the registered source-tree digest from packaged source bytes, verifies source count/size, recomputes the artifact SHA-256, and cross-checks artifact and build evidence against the package manifest. It reads entries through bounded streams and does not write package contents to disk.

A successful inspection returns `STRUCTURALLY_VALID_UNTRUSTED`. It explicitly reports `signature_verified=false`, `trusted_provenance_verified=false` and `install_permitted=false`. This is intentional: the current package format has no cryptographic signature or authenticated BUILD ENGINE provenance. Structural consistency alone must never authorize installation.

Eight package tests are defined in `ci/test-alpha-component-package.py`, including inspection success, path traversal rejection and payload tampering. They have not yet been executed. The package inspector is not an installer and must not be used to activate or load native code.


## Detached Ed25519 package signature verification

`alpha_component_signature.py` verifies a detached Ed25519 signature for an already structurally inspected `.alpha.zip` package. The signature binds the exact package SHA-256, the exact `META/manifest.json` SHA-256, a domain-separation label and a key ID. Verification uses OpenSSL through fixed argument arrays (never a shell), bounded files, a temporary private directory and a trusted-key allowlist.

The trust store is an administrator-controlled JSON file with schema version 1, a trusted key directory, and unique key entries containing `key_id`, `status`, `public_key_path` and `sha256_der`. The DER fingerprint is recomputed from the public key at verification time. Trust-store ownership must be root or the current user, and group/world write permission is forbidden. Key paths must resolve inside the configured trust directory. A key status other than `trusted` is rejected.

Detached envelope schema: `schema_version`, `algorithm=Ed25519`, `key_id`, `package_sha256`, `manifest_sha256`, and base64-encoded 64-byte `signature_base64`. The verifier rejects extra/missing fields and stale signatures. The private signing key is not stored in the repository or package; key generation, custody, rotation and revocation are separate administrative operations.

Example trust store (paths are installation-specific):
```json
{
  "schema_version": 1,
  "key_directory": "/etc/alpha/trusted-component-keys",
  "keys": [{
    "key_id": "jazbelx-release-2026",
    "status": "trusted",
    "public_key_path": "/etc/alpha/trusted-component-keys/jazbelx-release-2026.pem",
    "sha256_der": "<64-character-public-key-fingerprint>"
  }]
}
```

Verify a package:
```sh
python3 alpha-layer/component-sdk/alpha_component_signature.py \\
  /path/to/component.alpha.zip \\
  --signature /path/to/component.alpha.sig.json \\
  --trust-store /etc/alpha/component-trust.json
```

A successful result is `SIGNATURE_VALID`; it does not mean the package is safe, the build provenance is independently authenticated, permissions are granted, or installation is permitted. The verifier explicitly returns `install_permitted=false`. It currently authenticates package bytes under a trusted key only. A future BUILD ENGINE attestor and signed provenance schema must independently establish reproducible isolated build facts before installation can be considered.

Two Ed25519 integration tests are defined in `ci/test-alpha-component-package.py` (valid trusted signature and package-byte tampering). They have not yet been executed. Tests require OpenSSL and generate ephemeral test keys only inside temporary test directories.


## Signed BUILD ENGINE provenance verifier

`alpha_component_provenance.py` independently verifies a version-2 BUILD ENGINE record. It first runs the bounded structural package inspector, then reads the packaged `evidence/build_record.json` and checks that the source, artifact, target, ABI profile and toolchain hashes match the package manifest. It requires a build ID, builder identity, runtime digest, isolation profile, dependency-lock digest, denied network policy, successful exit status, timestamps and explicit test totals with zero failures.

The verifier requires a detached Ed25519 attestation over the exact raw build-record bytes. The attestation key must be explicitly trusted for `usage=build-attestation`; a general package-release signing key is not sufficient. It checks the key fingerprint, key-directory containment, trust-store ownership/permissions, key status and signature. This separates the BUILD ENGINE attestor identity from the package release identity.

Legacy schema-v1 build records containing only boolean claims are intentionally rejected. A signed record is still only as trustworthy as the BUILD ENGINE attestor and its isolation implementation. The current shared native isolation runtime remains incomplete and has not passed real-kernel acceptance tests; therefore no claim of an actually isolated build can be made from these files alone.

Successful output is `BUILD_PROVENANCE_VERIFIED`. It explicitly reports `package_signature_verified=false` and `install_permitted=false`: package release signature verification is a separate check, and neither check grants installation permission. A future installer must require both independently verified attestations, an approved component policy, and a separately authorized installation transaction.

One regression test is defined to ensure legacy unsigned build records are rejected. The test suite has not been executed.


## Verified component installation planner (non-writing)

`alpha_component_install_plan.py` is the first integration point for the package inspector, JAZBELX release-signature verifier and BUILD ENGINE provenance verifier. It requires all three checks to succeed, validates exact component identity/version, confirms the package target matches the current host architecture, rejects an existing version rather than overwriting it, and computes a contained versioned destination under an existing absolute components root.

The planner is intentionally non-writing. It does not extract the ZIP, create directories, copy binaries, modify registries or lifecycle ledgers, grant permissions, activate services, or execute component code. Its result `READY_FOR_AUTHORIZED_TRANSACTION_REVIEW` is a reviewable plan, not authorization; `install_permitted` remains false. The current package schema does not yet carry an independently reviewed requested-capabilities declaration, so the plan grants and requests no permissions.

Five tests are defined in `ci/test-alpha-component-install-plan.py`: successful non-writing plan, release-signature rejection, provenance rejection, existing-version rejection and symlinked-root rejection. They have not yet been executed.

Before a real installer can be implemented, ALPHA still needs: a reviewed component capability schema, a signed approval decision tied to the exact plan hash, a tested filesystem transaction/recovery journal, and a verified native Runtime integration. Do not treat the current planner as an installer.


## Plan-bound component approval verifier

`alpha_component_approval.py` verifies an Ed25519 approval record tied to the exact canonical `plan_sha256`, component ID and version. It requires a distinct trusted key whose trust-store entry has `usage=component-approval`; package-release and BUILD ENGINE attestation keys cannot be reused as approval identities.

The signed decision has a short validity window (maximum 15 minutes), a unique approval ID and nonce, and a sorted capability list that must be a subset of the capabilities requested by the exact install plan. The verifier rejects modified plans, expired/future approvals, duplicate JSON keys, unknown fields, invalid capability identifiers, untrusted key usages, fingerprint mismatches and invalid signatures.

Successful verification returns `APPROVAL_SIGNATURE_VALID`, but also `nonce_consumed=false`, `permissions_granted=false` and `install_permitted=false`. This verifier is intentionally stateless: a future transaction journal must atomically consume each approval nonce once, reject replay, and bind the consumed approval to the same plan hash before any installation or capability grant. No approval-signing private key or signing endpoint is included in the SDK.

Six tests are defined in `ci/test-alpha-component-approval.py`. They mock the cryptographic primitive and exercise plan binding, expiry, capability subset and trust-key usage; they do not replace end-to-end Ed25519 signing tests. They have not yet been executed.


## Durable component transaction journal

`alpha_component_journal.py` adds a SQLite-backed transaction journal. It calls the plan-bound approval verifier itself, recomputes the exact plan digest, and then uses `BEGIN IMMEDIATE` to insert the transaction and consume the approval nonce in one database transaction. Unique constraints protect both nonce and approval ID against replay, including concurrent reservation attempts.

The state machine records `APPROVED_RESERVED`, `STAGING`, `STAGED`, `VERIFYING`, `VERIFIED`, `ACTIVATION_PENDING`, `ROLLBACK_REQUIRED`, `RECOVERY_REQUIRED`, and `ABORTED`. Invalid transitions are rejected. Recovery inspection returns all nonterminal transactions. The journal deliberately has no `ROLLED_BACK` completion state because no rollback engine exists yet; it cannot claim recovery actions that have not actually occurred.

The journal is an authorization/recovery record only. It does not extract packages, write component files, grant permissions, activate services, execute code, or perform rollback. `permissions_granted` and `install_permitted` remain false. A later installer must bind every filesystem operation to this transaction ID and plan digest, and must only record completion after independently verifying the resulting filesystem state.

Six tests are defined in `ci/test-alpha-component-journal.py`: atomic nonce reservation, replay rejection, durable transition validation, rejection of false rollback completion, symlink-path rejection, and changed-plan rejection. Tests have not yet been executed.


## Verified component package staging

`alpha_component_stage.py` re-runs the structural package inspector, checks the package SHA-256 and component/source/artifact identities against the canonical reviewed plan digest, then extracts into a newly created private staging directory under an existing trusted staging root. It uses directory file descriptors, `O_NOFOLLOW`, exclusive file creation, bounded streaming reads, regular-file-only ZIP checks, per-entry SHA-256 verification, `fsync`, read-only staged files, and a final artifact digest check.

The package format currently accepts only uncompressed regular ZIP entries; staging independently rechecks entry types and rejects traversal paths, duplicates, unexpected entries, encrypted entries, directories, symlinks, special files, oversized entries and total-size overflow. On an extraction or verification error, the newly created staging directory is removed.

Successful output is `STAGED_NOT_INSTALLED`. The stage inventory records every path, size and SHA-256 and is itself hashed. Staging modifies only its dedicated temporary area; it does not write the component installation root, update the registry or lifecycle ledger, consume an approval nonce, grant permissions, activate services or execute code. A future transaction orchestrator must connect this stage to the journal and revalidate the inventory before atomic promotion.

Five tests are defined in `ci/test-alpha-component-stage.py`: successful staging and rehash, package digest mismatch, symlinked staging root, path traversal with cleanup, and invalid authorization state. They have not yet been executed.


## Component transaction orchestrator — preparation-only

`alpha_component_transaction.py` connects the approval journal and package staging into one fail-closed preparation flow. It consumes the approval nonce through the journal, advances the transaction through `STAGING`, stages the package, records `STAGED`, advances to `VERIFYING`, independently reopens and rehashes every staged file, and reaches `VERIFIED` only when the inventory, byte totals and component artifact digest match.

If staging fails before a verified stage exists, the orchestrator attempts to mark the transaction `ABORTED`; the approval remains consumed. If verification fails after staging, it attempts `RECOVERY_REQUIRED`. If a journal transition itself fails, it does not claim success. The result is `COMPONENT_PREPARED_NOT_INSTALLED` and explicitly reports no permission grant, installation permission or activation.

This is not an installer or atomic promotion implementation. It does not move files into the active component root, modify the component registry/lifecycle ledger, grant capabilities, activate a service, execute component code, or perform rollback. Recovery inspection currently records the transaction state but does not yet persist a durable staging receipt/path; that is a required next integration before crash recovery can be considered complete.

Five tests are defined in `ci/test-alpha-component-transaction.py`: successful state progression, staging failure/abort, post-staging verification failure/recovery, changed-file detection and symlink detection. They have not yet been executed.


## Durable staging receipts and crash-recovery discovery

The transaction journal now stores a canonical JSON staging receipt in `transaction_receipts`, keyed by transaction ID and protected by a SHA-256 digest. The receipt is accepted only while the transaction is staging, must match the transaction plan digest, and must explicitly deny permissions, installation and activation. Duplicate receipts are rejected. Recovery inspection returns the receipt, verifies its digest and reports whether the next action is to verify persisted staging, locate a transaction staging directory, or review the transaction state.

Staging directories are now named `.alpha-stage-<transaction UUID>` when called by the orchestrator. This makes the expected path deterministic after interruption. The directory is created exclusively; an existing directory is not reused. The orchestrator passes the transaction ID to staging, persists the receipt before advancing to `STAGED`, and only then performs independent verification.

This improves recovery discovery but is not yet a complete crash-recovery engine: a power loss between directory creation/extraction and receipt persistence leaves a deterministic directory that must be checked against the transaction plan and package before any cleanup. The recovery inspector does not delete, repair, promote or activate anything. No atomic installation or rollback is implemented.

Four tests are defined in `ci/test-alpha-component-receipt.py`: receipt round-trip, digest tampering rejection, recovery inspection and duplicate receipt rejection. Tests remain unexecuted.


## Read-only atomic-promotion planner

`alpha_component_promotion.py` creates a compare-and-swap promotion plan only for a transaction whose journal state is exactly `VERIFIED` and whose persisted staging receipt matches the transaction plan and component identity. It independently rehashes every staged file, validates inventory totals and authorization-negative flags, and refuses a pre-existing immutable version target rather than overwriting it.

The plan records the expected active-pointer generation and, when one exists, its SHA-256. It derives an immutable target from component ID, version and artifact digest. A future promoter must acquire a lock, re-read and compare the active pointer against both expected values, verify the staged receipt again, copy/promote into the immutable version store, fsync files/directories, and atomically replace the active pointer. A mismatch must abort without changing the active version.

This module is deliberately read-only. It does not create target directories, copy or rename artifacts, write the active pointer, change lifecycle ledger states, grant permissions, activate services, or execute component code. The active pointer is a proposed metadata contract, not yet an operational system registry. Four tests are defined in `ci/test-alpha-component-promotion.py`; they have not yet been executed.


## Immutable inactive component store

`alpha_component_store.py` implements the next boundary after a transaction reaches `VERIFIED`: it copies only `payload/component.bin` into a content-addressed version directory derived from component ID, version and artifact SHA-256. The operation requires a persisted receipt matching the transaction and checks that the artifact digest and size match the exact `payload/component.bin` inventory entry.

The source is opened without following a final symbolic link. Copying is streamed through file descriptors; the source is checked for stability, the copied bytes are hashed, and the destination is independently reopened and hashed. The artifact, store receipt, temporary directory and containing directory are synchronized before the temporary directory is renamed to its immutable destination. Existing version destinations are refused. A cooperative exclusive store lock serializes ALPHA store operations.

The result is `STORED_INACTIVE`. It does not change the active pointer, alter the component lifecycle ledger, grant permissions, start services, or execute component code. This is a filesystem store primitive, not yet an end-to-end atomic activation transaction. The active-pointer compare-and-swap and recovery/rollback coordinator remain separate work. Four tests are defined in `ci/test-alpha-component-store.py`; they have not yet been executed.


## Independent verification of immutable inactive storage

`alpha_component_store_verify.py` independently checks a stored version against the durable transaction journal. It requires the transaction to remain `VERIFIED`, validates the store receipt schema and its SHA-256, binds transaction ID, component ID, version and plan digest, and streams the stored artifact through SHA-256 again. The artifact must be a regular read-only file and its size and digest must match the receipt and content-addressed directory name.

The verifier is read-only. It does not repair files, change transaction state, update an active pointer, grant capabilities, activate a service or execute stored code. Its success result is `STORED_INACTIVE_VERIFIED`, not `ACTIVE`.

Four tests are defined in `ci/test-alpha-component-store-verify.py`: successful store-and-verify, stored-artifact tampering, non-VERIFIED transaction rejection and missing-store rejection. These tests have not yet been executed.


## Active component manager — read-only activation planning

`alpha_component_activation.py` adds the active-component management boundary without performing activation. It first calls the independent immutable-store verifier and requires the journal transaction to remain exactly `VERIFIED`. It validates the current active pointer, captures both its generation and SHA-256, and prepares the next pointer generation for the exact verified artifact.

The planner rejects a pointer belonging to another component, malformed pointer metadata, unsafe parent directories and generation overflow. Its intent is bound to the transaction, install-plan digest, stored artifact digest, expected current pointer generation/hash and canonical target pointer digest. The companion `inspect_active_component` reports pointer metadata only; it does not claim runtime health or execute the target.

The result is `ACTIVATION_REVIEW_REQUIRED`. A separate activation authorization is mandatory. This module does not consume an activation nonce, write the active pointer, change the transaction journal, grant capabilities, start a service or execute code. The existing install approval is not reused as activation approval. Five tests are defined in `ci/test-alpha-component-activation.py`; they have not yet been executed.


## Separate cryptographic authorization for activation

`alpha_component_activation_approval.py` verifies a dedicated Ed25519 approval for one exact activation intent. The signed approval is bound to the intent digest, transaction ID, component ID, version, artifact digest, expected active generation, expected active-pointer digest and target-pointer digest. It uses a distinct trust-store key usage, `component-activation-approval`, and a maximum five-minute validity window. This prevents reusing an install approval as an activation approval.

The verifier validates the canonical intent digest and target identity before signature verification. It rejects duplicate JSON keys, malformed digests, expired/future approvals, mismatched intent bindings, untrusted key usage, fingerprint mismatch and invalid Ed25519 signatures.

This remains a verification-only boundary. It does not consume the approval nonce, persist authorization, write the active pointer, change the transaction journal, grant capabilities, start a service or execute component code. Nonce consumption must be implemented atomically with the eventual compare-and-swap pointer operation; separate steps would create a replay/race window.

Five tests are defined in `ci/test-alpha-component-activation-approval.py`: canonical intent acceptance, intent tampering, target identity mismatch, approval for a different intent and malformed current-pointer digest. They have not yet been executed.


## Durable activation reservation

`alpha_component_activation_commit.py` introduces the first durable activation-transaction boundary. It verifies the separate Ed25519 activation approval, then uses one SQLite `BEGIN IMMEDIATE` transaction to:

1. Require the install transaction to remain exactly `VERIFIED`.
2. Recheck the intent's transaction, plan digest, component identity and version against the install journal.
3. Create an `activation_operations` record in `PREPARED` state.
4. Insert the nonce into a dedicated `consumed_activation_approvals` ledger.
5. Move the install transaction to `ACTIVATION_PENDING`.

The activation nonce ledger is deliberately separate from `consumed_approvals`, which is reserved for installation approvals. Unique constraints prevent reuse of the activation nonce, approval ID, intent digest or transaction. The operation record retains the expected active generation and pointer digest, the canonical target pointer and its digest, the pointer path and approval expiry. `inspect_activation_operations` provides read-only visibility into pending operations.

This commit does not write the active pointer, grant capabilities, start services, execute component code or claim that SQLite and filesystem operations share one atomic transaction. The pointer-switch phase must be idempotent and recoverable using the durable `PREPARED` record. Five SQLite tests are defined in `ci/test-alpha-component-activation-commit.py`; they have not yet been executed.


## Recoverable active-pointer switch

`alpha_component_activation_switch.py` performs the filesystem half of a reserved activation. It requires a durable `PREPARED` operation, revalidates the canonical target pointer digest, checks the stored artifact and store receipt, verifies the expected current pointer generation and digest, and serializes cooperating writers with a per-pointer advisory lock.

The target pointer is written to a same-directory temporary file, flushed with `fsync`, atomically installed with `os.replace`, and followed by a parent-directory `fsync`. Only then is the journal operation advanced to `POINTER_SWITCHED`. It does not grant capabilities, start a service or execute the component.

Crash reconciliation is explicit: if the pointer already equals the exact authorized target while the journal remains `PREPARED`, the operation can be marked `POINTER_SWITCHED` without rewriting the pointer. If the current pointer differs from both the expected prior state and the exact target, the operation is marked `RECOVERY_REQUIRED`; the switch never overwrites an unexpected pointer. This is a recoverable two-resource protocol, not a claim that SQLite and the filesystem share a single atomic transaction.

The advisory lock coordinates ALPHA writers that honor the same lock. It does not prevent an unrelated privileged process from changing the pointer outside this protocol; the implementation rechecks the pointer immediately before replacement but cannot provide a kernel-level compare-and-swap rename against hostile external writers. Five tests are defined in `ci/test-alpha-component-activation-switch.py`; they have not yet been executed.


## Component activation recovery coordinator

`alpha_component_recovery.py` provides an explicit startup/manual recovery scan for pending component activations. It enumerates durable PREPARED, POINTER_SWITCHED and RECOVERY_REQUIRED operations, then delegates each to the pointer reconciliation procedure. It reports per-operation outcomes and never grants capabilities, starts services or executes component code. A failed or ambiguous operation remains visible as RECOVERY_REQUIRED rather than being silently discarded.

The active-pointer switch now also binds the stored receipt to the exact installation transaction: transaction ID, plan SHA-256, component identity/version, artifact SHA-256 and actual artifact byte size must match. This closes a gap where a valid artifact digest alone did not prove that the receipt belonged to the transaction being activated.

Four coordinator tests are defined in `ci/test-alpha-component-recovery.py`. They have not yet been executed. The coordinator is not wired into system startup; automatic startup recovery must wait until local execution tests validate the state machine and filesystem assumptions.


## Read-only Component Health Assessment

`alpha_component_health.py` validates the active pointer's bounded JSON schema, re-reads it safely to detect changes during inspection, resolves the content-addressed store path without following symbolic links, and delegates artifact/receipt verification to the activation switch's shared verifier.

Its strongest positive result is deliberately named `INTEGRITY_VERIFIED_RUNTIME_UNCHECKED`. It does not claim ABI compatibility, service health, runtime readiness or safe execution. It does not load or execute component code, grant permissions, or start services. Runtime health probes must be added only through an authenticated, isolated ALPHA Runtime contract.

Three tests are defined in `ci/test-alpha-component-health.py`; they have not yet been executed.


## Component Factory → BUILD ENGINE request bridge

`alpha_component_build_request.py` is the next non-executing stage after the existing Factory scaffold, static validator and metadata registry. It revalidates the component, computes a deterministic source-tree digest, requires a named toolchain in the BUILD ENGINE registry, invokes the toolchain integrity verifier, and emits a canonical JSON build request bound to the component identity/version, source digest, toolchain executable/archive/sysroot digests and a separate output root.

The request remains `BUILD_PENDING`; it is not a build authorization. Network access is false, requested component permissions remain declarations, and no compiler is invoked. The bridge fails closed when the toolchain registry is empty, the named toolchain is absent, or its integrity verification fails. The BUILD ENGINE still refuses execution until a verified native isolation backend exists.

Three tests are defined in `ci/test-alpha-component-build-request.py`: empty-registry rejection, output/source separation, and deterministic pending-request generation with the toolchain verifier isolated by a test double. These tests have not yet been executed.


## Versioned Component Revision Manager

`alpha_component_revision.py` creates a new source snapshot from an existing, registered component revision. It validates the original project and its exact registry identity/digest, copies the source tree into a new versioned directory without following symbolic links, increments the patch version by default (or accepts an explicit SemVer version), updates only `[component].version` and `[package].version`, validates the copied project again, and registers the new ID/version/source digest. The original directory and registry record are retained.

The operation refuses an existing destination, requires the source to be inside the approved components root, applies bounded file/count/total-size limits, and returns both the previous and new source digests. The versioned directory is immutable by SDK workflow (no in-place revision operation); filesystem ownership and permissions remain an OS-level protection and are not claimed to be tamper-proof.

Example:
```sh
python3 alpha-layer/component-sdk/alpha_component_revision.py \
  /var/lib/alpha/components/org-jazbelx-example \
  --components-root /var/lib/alpha/components \
  --registry /var/lib/alpha/component-registry.json
```

Four tests are defined in `ci/test-alpha-component-revision.py`: patch revision creation with original preservation, overwrite refusal, invalid version rejection, and source symlink rejection. They have not yet been executed. Revision creation does not compile, test, install, activate, execute code, or grant permissions.


## Static Revision Analyzer

`alpha_component_diff.py` compares two exact registered revisions of the same component. It validates both manifests, recomputes each source-tree digest and refuses to report a comparison if either snapshot no longer matches its registry record. It reports added, removed and modified source files; requested permission/effect deltas; and a textual scan of Rust public declarations. The report itself is SHA-256 identified.

The public API scan is deliberately labeled as a heuristic. It does not parse Rust syntax trees, compare type layouts or prove source/binary ABI compatibility. Runtime compatibility, actual test results and binary ABI remain `NOT_CHECKED`. The analyzer never compiles or executes component code.

Example:
```sh
python3 alpha-layer/component-sdk/alpha_component_diff.py \
  --components-root /var/lib/alpha/components \
  --registry /var/lib/alpha/component-registry.json \
  --component-id org.jazbelx.example \
  --from-version 0.1.0 --to-version 0.1.1
```

Three tests are defined in `ci/test-alpha-component-diff.py`: verified revision comparison, digest-tampering rejection, and unknown-version rejection. They have not yet been executed.


## Reverse Dependency Impact Analyzer

`alpha_component_impact.py` analyzes the reverse dependency graph for one exact registered component ID/version. It verifies the registered source digest and manifest for every component in the catalog, reads exact-version dependency declarations, rejects unresolved edges and cycles, and reports direct dependents, transitive dependents and a deterministic review order.

The review order places direct consumers before consumers that depend on those consumers. This is a review/build planning order only; it is not a build authorization. The analyzer does not infer undeclared runtime relationships and does not prove ABI compatibility.

Example:
```sh
python3 alpha-layer/component-sdk/alpha_component_impact.py \
  --components-root /var/lib/alpha/components \
  --registry /var/lib/alpha/component-registry.json \
  --component-id org.jazbelx.core \
  --version 0.1.0
```

Four tests are defined in `ci/test-alpha-component-impact.py`: direct/transitive dependency ordering, no dependents, unresolved dependency rejection, and cycle rejection. They have not yet been executed.


## Unified Component Development Orchestrator

`alpha_component_orchestrator.py` is the single static planning entry point for an exact component project. It runs the existing validator, exact-version dependency resolver, compatibility analyzer and reverse-impact analyzer in sequence. It emits one deterministic JSON dossier containing the component identity and source digest, dependency build order and lock hash, compatibility diagnostics, direct/transitive dependents, review order, and a dossier SHA-256.

The orchestrator fails closed if any stage fails or if compatibility reports `INCOMPATIBLE`. It does not create or modify a component, invoke a compiler, execute tests, request a toolchain, install or activate artifacts, or grant permissions. Its result is `STATIC_PLAN_READY`, not `BUILD_READY`.

Example:
```sh
python3 alpha-layer/component-sdk/alpha_component_orchestrator.py \
  /var/lib/alpha/components/org-jazbelx-example \
  --components-root /var/lib/alpha/components \
  --registry /var/lib/alpha/component-registry.json \
  --output /var/lib/alpha/reports/org-jazbelx-example-plan.json
```

Three integration tests are defined in `ci/test-alpha-component-orchestrator.py`: complete static dossier generation, rejection of a component outside the approved root, and symbolic-link path rejection. They have not yet been executed.


## Declarative Component Request Interface

`alpha_component_request.py` validates a bounded JSON specification that can later be supplied by the Agent. It normalizes component identity, purpose, feature requirements, exact dependency declarations, requested permission identifiers, declared effects and acceptance criteria. Unknown fields, unsupported languages/kinds, duplicate entries, excessive input, and permission/effect identifiers outside the SDK allowlists are rejected.

The output includes a SHA-256 request identity and explicit false flags for source generation, build, tests, installation, activation, execution and permission grants. This is a request-validation boundary only; it does not translate free-form natural language, generate Rust source, or call the Component Factory.

Example input:
```json
{
  "schema_version": 1,
  "component_id": "org.jazbelx.project-store",
  "name": "Project Store",
  "purpose": "Provide local project metadata storage.",
  "features": ["Create project records", "List project records"],
  "dependencies": [],
  "requested_permissions": ["storage.project_data"],
  "declared_effects": ["reads_user_data", "writes_user_data"],
  "acceptance_criteria": ["Records persist between sessions"]
}
```

Six tests are defined in `ci/test-alpha-component-request.py`: valid normalization/hash, unknown field rejection, unknown permission rejection, duplicate feature rejection, unsupported language rejection, and bounded JSON file loading. They have not yet been executed.


## Request-Driven Component Development Coordinator

`alpha_component_development.py` connects the declarative request validator to the trusted Rust template, interface declaration generator, static validator, registry and unified orchestrator.

It validates the request first, refuses an existing destination, creates the component from the local template, records the normalized request in `component-request.json`, applies only manifest permissions/effects accepted by the component validator, writes exact dependency declarations, generates the template interface declarations, validates and registers the resulting source snapshot, then runs the static planning dossier.

The feature list, purpose and acceptance criteria are preserved in the request provenance file. They are not yet transformed into Rust business logic or custom interface signatures. The interface generator currently emits the trusted template contract. External Cargo dependencies remain disabled by the existing validator.

If a failure occurs before registry registration, the incomplete destination is removed. If a later planning stage fails after registration, the component is preserved and the error explicitly reports that state; it is not silently deleted.

Example:
```sh
python3 alpha-layer/component-sdk/alpha_component_development.py \
  /path/to/project-store-request.json \
  --components-root /var/lib/alpha/components \
  --registry /var/lib/alpha/component-registry.json
```

Three integration tests are defined in `ci/test-alpha-component-development.py`: create/register/analyze, duplicate destination preservation, and symlinked components-root rejection. They have not yet been executed.


## Request-Specific Native Interface Generation

The declarative request schema now accepts an optional `interface` object with a PascalCase interface name and 1–64 typed function declarations. Each function has a unique lower_snake_case name, up to 16 uniquely named parameters, and a result type from the constrained primitive set (`u32`, `u64`, `i32`, `i64`, `bool`, or `unit` for results).

The development coordinator serializes this normalized interface into `component-interface.toml` and invokes the existing interface generator. The generated `src/alpha_interface.rs` now reflects the requested trait and signatures instead of always retaining the template's example interface. The interface remains declaration-only: it does not implement business logic, persistence, file access, networking, or host operations.

The request validator also checks exact identifier syntax and rejects non-string or unsupported interface types. The integration test uses a `ProjectStore` contract and asserts the generated Rust signatures. The request test suite includes custom interface normalization and unsupported type rejection. Tests are defined but have not been run in this repository or on the user's machine.


## Native Rust Type Generator

`alpha_component_type_generator.py` generates declaration-only Rust structures from the normalized request's `types` array. Version 1 accepts up to 32 uniquely named PascalCase structures, each with 1–32 uniquely named fields. Field types are restricted to `u32`, `u64`, `i32`, `i64` and `bool`. The generator writes `src/alpha_types.rs` and adds the module declaration to `src/lib.rs`; it refuses to overwrite an existing generated file or module declaration.

The development coordinator invokes this generator only when the request contains at least one type. Its result includes the generated type count and file path. The component is then validated and registered with both the interface and type declarations included in the source snapshot.

This stage creates data declarations only. It does not create constructors, persistence, serialization, database access, business logic, or executable behavior. No compiler or test process is started.

The request validator and integration tests were updated for the current permission vocabulary and custom interface/type fields. The dependency semantic-version expression was corrected. Tests are defined but have not been executed.


## Pure Native Operation Generator

`alpha_component_operation_generator.py` adds the first deliberately narrow implementation-generation stage. A request may declare up to 64 pure operations, each bound to one unique function in the declared interface. Version 1 supports only:

- `identity`: one argument and an identical primitive result type;
- `is_nonzero`: one integer argument and a boolean result;
- `equals`: two arguments of the same primitive type and a boolean result.

The request validator checks exact operation shape, unique target, parameter mapping and signature compatibility before code generation. The generator emits `src/alpha_implementation.rs`, imports the declared trait from `crate::alpha_interface`, and implements the supported pure operations for `GeneratedComponent`. It refuses to overwrite an existing generated file or module declaration.

This is real but intentionally limited Rust implementation generation. It does not generate filesystem/database persistence, networking, process execution, permissions, unsafe code, or arbitrary source snippets. Functions without an operation remain declarations in the trait and therefore still require an implementation before a complete concrete implementation can compile. No compiler, tests, or generated code have been executed.

The coordinator now reports generated operation count and output path. Request and integration tests cover a nonzero predicate and reject a signature mismatch. Tests remain unexecuted.


## Complete Pure Operation Implementations

The pure operation generator now supports four operation forms: `identity`, `is_nonzero`, `equals`, and `return_zero`. If a request supplies any operations, every function in its interface must have exactly one supported implementation. This is checked during request normalization and again by the generator, so the generated Rust trait implementation is complete rather than a partial `impl` that cannot compile.

The integration fixture covers a `ProjectStore` implementation: `create_project(u64) -> bool` maps to `is_nonzero`, and `list_projects() -> u32` maps to `return_zero`. The generated implementation imports the trait from `crate::alpha_interface`.

These operations are deliberately illustrative pure functions. In particular, `return_zero` is a placeholder behavior, not a real project listing implementation. The generator does not yet produce persistent project storage, CRUD behavior, database access, or arbitrary business logic. No compilation or tests have been run.

## Request-to-source provenance binding

The component registry digest now includes `component-request.json` alongside Rust source and TOML manifests. This binds the normalized feature/interface/type/operation request to the registered component snapshot. Changing the recorded request under the same component ID/version changes the digest and is rejected as modified registered content. A regression test covers this behavior. The registry does not cryptographically sign requests or prove that generated source semantically satisfies every natural-language requirement; it binds the exact request artifact bytes into the snapshot hash.

## Generator input hardening

The pure operation renderer now independently validates its interface and operation objects, even when called outside the normalized request pipeline. It checks PascalCase trait names, unique lower_snake_case function and parameter identifiers, bounded function/parameter counts, supported primitive types, exact object keys, and string-only operation mappings. This prevents malformed direct callers from injecting Rust syntax through generated identifiers or causing avoidable type errors. Three regression tests cover a Rust identifier injection attempt, a malformed operation target, and a malformed parameter mapping. These tests are authored but have not been executed.


## First native domain component: Project Manager

The first concrete component now exists at `alpha-layer/components/org-jazbelx-project-manager/`. It provides project create/read/list/update/state-transition/delete operations, bounded input sizes, a 10,000-project cap, deterministic ID ordering, and optimistic revision checks. The domain boundary remains the `ProjectRepository` trait. `MemoryProjectRepository` supports isolated domain tests; `JournalProjectRepository` is now available for trusted Runtime use through the local ALPHA Native Storage crate.

The persistent adapter stores project records and the next-ID allocator in the same journal transaction, restores the allocator during manager initialization, validates record encoding/key identity, and preserves revision-guarded update/delete semantics. The Runtime must supply and protect the storage root. The adapter runs Project Manager schema v1 validation through MigrationEngine when opened. It is not wired into OS startup or component ABI; cross-process locking and journal compaction remain outstanding. Nine domain tests and three adapter/schema tests are defined; none have been compiled or executed. No Cargo build, component registration, installation, activation, or ISO integration has occurred.

## Native Storage Contract 0.1

The dependency-free Rust crate in `storage/` defines the trusted Runtime storage
boundary: namespaced records, bounded keys/values, snapshot-generation reads,
prefix scans, staged writes, atomic generation-checked batch commits, and
optimistic concurrency conflicts. Dropping a transaction without committing
discards its staged mutations.

The crate now also exports `JournalStorageBackend`, a trusted Runtime
implementation using an append-only, length-prefixed journal, CRC-32 frame
checks, durable flush before successful commit, and in-memory MVCC snapshots
rebuilt during replay. Recovery truncates only a clearly incomplete final
frame; malformed or checksum-invalid complete frames fail closed. The backend
uses an exclusive single-writer lock and deliberately does not auto-delete a
lock left by a crash.

This is an initial single-process backend, not a complete production storage
subsystem. Cross-process advisory locking, compaction, snapshot pruning,
encryption, authenticated integrity, and hardened no-follow path traversal
remain outstanding. The Runtime must own and protect the storage root.
Components must request storage through the host ABI; they must not open
arbitrary files.

The Project Manager namespace is reserved as
`org.jazbelx.project-manager`. Its persistent repository adapter now uses the
journal backend and schema migration engine. Runtime startup integration and
execution of the authored tests remain outstanding.

Twenty-one Rust unit tests and eleven Python static guardrails are defined
across the storage contract, journal backend, and migration engine. They have
not been compiled or executed.

## ABI HostApi storage bridge

The native storage crate now exports `StorageHost`, an ABI HostApi adapter.
The trusted Runtime must create one host object per authenticated component
instance, binding the verified component identity before passing `HostApiV1`. Each
request may identify a namespace, but the Runtime authorizes only exact grants
for that component; multiple separately granted namespaces are supported.
Read, prefix scan, put and delete use bounded opcodes and pass through the
component's explicit storage grant.

This adapter does not itself load components, authenticate processes, or
provide OS-level fault containment. Runtime lifecycle wiring and end-to-end
tests are still pending; do not treat this as production activation.

## Linux Process Supervisor — first managed execution primitive

A dependency-free Rust crate now exists at `supervisor/` as
`alpha-process-supervisor`. It canonicalizes a Runtime-approved executable
root, rejects executables outside that root, checks regular-file and executable
permissions, accepts ELF executables only (rejecting scripts whose interpreters could
escape the approved root), launches without a shell, clears inherited environment variables,
sets only `ALPHA_COMPONENT_ID`, and disconnects inherited standard streams.
It tracks the exact child PID/UID/GID, exposes snapshots, polls liveness before
resolving peer credentials, and can terminate and reap the managed child.
Dropping the supervisor performs best-effort child cleanup.

The supervisor's `resolve_peer` method can be adapted directly to the
Unix Storage IPC credential resolver: map the socket's kernel-provided
PID/UID/GID to a component ID only when they match a currently running
managed process. This prevents a stale exited process record from authorizing
a later process that reuses its PID.

This is the first lifecycle primitive, not a complete security sandbox.
It now applies Linux rlimits before exec: CPU time, address-space size, open
file descriptors, maximum file size, and a zero core-dump limit. Each child is
placed in its own process group; stop/drop sends SIGKILL to that group and reaps
the direct child. The rlimit ABI is explicitly restricted to 64-bit Linux.
These controls are useful resource ceilings, not a complete sandbox: a process
may create a new session/process group, and rlimits do not restrict network,
filesystem visibility, syscalls, or privilege. The supervisor now exposes `launch_in_cgroup`, which asks the shared Isolation Runtime to provision a delegated cgroup v2 scope, configure and read back memory/CPU/PID limits, and attach the child from `pre_exec` before the component binary executes. Stop/drop attempts `cgroup.kill` to terminate descendants, then removes a scope only after `cgroup.events` reports it empty. This requires an administrator-provisioned delegated subtree with cpu, memory and pids controllers already enabled; the Runtime never changes host delegation.

This is still not a complete sandbox. The supervisor launches under the Runtime's current UID/GID. User/mount/PID/network namespace setup, seccomp, mount isolation, privilege dropping, capability bounding, and crash recovery remain outstanding. The cgroup integration has not been exercised against a real delegated cgroup v2 hierarchy; do not execute untrusted components until those boundaries are independently tested.

Five Rust unit tests and thirty-seven static contract assertions are defined in the supervisor; the cgroup manager adds three Rust tests and sixteen static assertions. None have been compiled or executed. The supervisor is not yet wired into OS startup, component registry activation, or the Storage IPC server.

## Self-development coordinator

`alpha_self_development_kernel.py` is the orchestration entry point joining the
existing Component SDK to the existing BUILD ENGINE adapter. It does not replace
either subsystem and does not implement a second factory or isolation runtime.

The coordinator:
1. delegates request validation, component creation, interface generation,
   source registration and static planning to `alpha_component_development`;
2. requires the SDK's exact `COMPONENT_CREATED_STATIC_PLAN_READY` state;
3. passes the exact registered component directory to `alpha_component_build.prepare_build`;
4. reports the build adapter's fail-closed result without installing, activating,
   granting permissions or loading component code.

Run the coordinator from this directory:

```sh
python3 alpha_self_development_kernel.py REQUEST.json \
  --components-root /absolute/path/to/components \
  --registry /absolute/path/to/component-registry.json \
  --workspace-root /absolute/path/to/build-workspaces \
  --toolchain-registry ../build-engine/toolchains.toml
```

Run its contract tests:

```sh
PYTHONPATH=alpha-layer/component-sdk python3 -m unittest discover \
  -s alpha-layer/component-sdk/tests -v
```

A `COMPONENT_CREATED_BUILD_BLOCKED` result is an expected safe outcome while
the toolchain registry is empty or the shared isolation backend is unverified.
It means the component was created and statically registered, not that it was
compiled or made available for use.
