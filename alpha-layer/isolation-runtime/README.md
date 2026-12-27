# ALPHA OS Isolation Runtime

**Estado: preflight de solo lectura v0.1 — implementación inicial, aún no validada en kernel real.**

Este crate es el único runtime nativo de aislamiento previsto para ALPHA OS. ALPHA AGENT y BUILD ENGINE serán clientes del mismo helper; no deben implementar namespaces, cgroups, seccomp ni supervisión por separado.

## Alcance actual

- Detecta Linux, arquitectura x86_64 y versión del kernel.
- Inspecciona la política visible de user namespaces.
- Detecta el montaje cgroup v2 y la publicidad de controladores cpu, memory, pids e io.
- Devuelve evidencia estructurada en JSON.
- Cualquier capacidad no demostrada queda como `unknown`; `unknown`, `unavailable` y `error` bloquean la ejecución.
- No cambia sysctls, no crea cgroups, no entra en namespaces y no ejecuta cargas.
- Incluye un parser estricto de UID/GID reales y efectivos de `/proc/<pid>/status`; es solo parsing y no ejecuta operaciones del kernel.

## Límites deliberados

La presencia de un sysctl no demuestra que `unshare` y el mapeo UID/GID funcionen. La publicidad de un controlador no demuestra delegación ni escritura efectiva. La mera disponibilidad de una syscall no demuestra que su política sea segura. El contrato de la prueba desechable de user namespaces y mapas UID/GID está en `USERNS-PROBE-CONTRACT.md`; la prueba activa ya está implementada en `userns_probe.rs` y se puede ejecutar explícitamente con `probe-userns` o incorporarse al diagnóstico mediante `preflight-active-userns`. Aún no hay pruebas activas para los demás namespaces ni controles de ejecución.

Por ello, el preflight actual **nunca autoriza una compilación ni una tarea de Agent**. Es un recolector inicial de evidencia, no el supervisor de aislamiento.

## Comprobación local futura

Desde la raíz del repositorio, en un entorno Rust compatible:

```sh
cargo test --manifest-path alpha-layer/isolation-runtime/Cargo.toml
cargo run --manifest-path alpha-layer/isolation-runtime/Cargo.toml --bin alpha-isolation-preflight
```

Estas pruebas unitarias cubren lógica de estados y serialización; no prueban aislamiento del kernel. No se han ejecutado como parte de este cambio.

## No permitido todavía

- Conectar BUILD ENGINE o ALPHA AGENT a este preflight como autorización de ejecución.
- Ejecutar compiladores o tareas no confiables.
- Retirar Bubblewrap del sandbox legado de Agent.
- Integrarlo en la ISO de producción.

## Protocolo compartido

El codec de tramas v1 está implementado en `src/frame.rs`: longitud de 4 bytes big-endian, payload opaco de 1 a 65.536 bytes y rechazo de longitudes inválidas, truncamiento y datos sobrantes. No interpreta JSON, no autoriza operaciones, no abre sockets y no ejecuta procesos. El contrato está en `PROTOCOL-V1.md`. La interfaz de solicitudes/respuestas y el transporte siguen pendientes.



## Active user-namespace preflight mode

The helper now supports `preflight-active-userns`. This explicit diagnostic mode runs the
existing disposable-child user namespace probe and appends its result and exact-child reap
status to the ordinary preflight report. The ordinary default preflight remains read-only.

A successful result proves only that this helper process could create one disposable user
namespace and verify its one-ID UID/GID maps. It does not prove mount/PID/IPC/UTS/network
namespace isolation, cgroup delegation or limits, filesystem confinement, seccomp, capability
drop, helper installation integrity, or cleanup/recovery for workloads. Therefore this mode
always reports `execution_permitted: false`; BUILD ENGINE remains locked. The new integration
test checks this invariant. Tests are source-only until executed on a real Linux kernel.



## Namespace identity parser

`probe_protocol::parse_namespace_identity` now strictly parses Linux namespace symlink targets
such as `user:[inode]`, `mnt:[inode]`, `pid:[inode]`, `ipc:[inode]`, `uts:[inode]`, and
`net:[inode]`. It rejects wrong namespace kinds, malformed values, zero inode numbers and
integer overflow. This is a reusable validation primitive for the upcoming disposable
multi-namespace probe; it does not itself create namespaces or prove isolation. Three parser
tests were added and remain unexecuted.



## Namespace identity validation primitive

`probe_identity` now parses exact Linux namespace symlink targets for user, mount, PID,
IPC, UTS and network namespaces. It rejects kind mismatches, malformed inode values,
zero and integer overflow. `namespaces_are_distinct` only accepts two identities of the
expected namespace kind with different kernel inode numbers.

These helpers are parsing/comparison primitives only. They do not create namespaces or
claim that namespace separation alone confines a process. The active multi-namespace probe
is still pending; only the user-namespace probe is currently active. Three parser/comparison
tests were added and have not yet been executed.



## Disposable multi-namespace identity probe (source implemented; not yet executed)

The existing disposable user-namespace child now continues, after the parent has installed
and read back its one-ID UID/GID maps, by creating empty mount, IPC, UTS and network
namespaces one at a time. For each namespace it reads the child and supervisor identities
from `/proc/<pid>/ns/<kind>`, parses the kernel link targets with the strict identity parser,
and requires distinct inode identities of the expected kind. It does not mount filesystems,
change propagation, set a hostname, create IPC objects, configure network interfaces/routes,
or execute a workload.

The child returns distinct failure exit codes for mount, IPC, UTS and network namespace
creation/identity failures. The supervisor classifies those as unavailable and still requires
the exact child to exit and be reaped. A successful probe now means only that the tested
namespace objects were distinct in this disposable process. It does not prove filesystem
confinement, network policy, PID isolation, cgroups, seccomp, capability reduction, or cleanup
of a real workload. BUILD ENGINE remains fail-closed. No tests or live kernel probes have been
executed for this change.



## Disposable PID namespace probe (source implemented; not yet executed)

After the disposable user/mount/IPC/UTS/network checks, the probe child creates a PID
namespace for subsequently created processes and forks one nested child. That nested child
must observe `getpid() == 1` and a valid `/proc/self/ns/pid` identity. The supervising probe
child compares its own PID namespace inode with the nested PID 1 process inode, waits for
that exact child, and requires a successful exit. The nested PID 1 arms
`PR_SET_PDEATHSIG(SIGKILL)` and checks its parent did not change during setup. The outer
supervisor still owns and reaps the original probe child.

This validates a narrow PID namespace capability, not a complete workload supervisor or
process-tree cleanup guarantee. The probe does not run arbitrary commands, create descendants
beyond the single nested PID 1, or authorize BUILD ENGINE. Cgroups, seccomp, capability
dropping, filesystem confinement, helper integrity, and effective resource limits remain
unverified. Rust tests and live kernel execution have not been run.



### PID 1 inspection race correction

The nested PID-namespace init process is now held alive by a private pipe handshake while
the disposable supervisor reads `/proc/<pid>/ns/pid`. The supervisor compares namespace
identities before releasing PID 1, then waits for and reaps that exact child. This removes
the previous timing assumption that a short sleep would leave the nested process visible
long enough for inspection. The child also retains its parent-death signal. This is a source
correction only; compilation and live execution are still required to validate the FFI and
kernel behavior.



## Read-only cgroup v2 delegation discovery

The preflight now parses both the cgroup2 mount root/mountpoint from
`/proc/self/mountinfo` and the unified membership entry from `/proc/self/cgroup`.
It maps the process membership beneath the visible mount root, rejects malformed paths
and dot-segment traversal, and reads the process cgroup's `cgroup.controllers` and
`cgroup.subtree_control` files when available. This improves diagnostics over inspecting
only the cgroup2 mount root.

This remains read-only discovery. It does not create a delegated subtree, write controller
settings, move processes, or set resource limits. The `cgroup_delegation` check therefore
remains `unknown` even when controller files are readable. Effective memory, CPU, PID and
I/O limits require a separate disposable cgroup probe with explicit delegation and readback.
Unit tests were added for unified membership parsing, traversal rejection, mount-root mapping
and mountinfo parsing; they have not been executed.



### Read-only effective cgroup limit snapshot

The preflight now reads the current process cgroup's `cgroup.type`, `cgroup.events`,
`memory.max`, `memory.high`, `memory.current`, `cpu.max`, `cpu.weight`,
`pids.max`, `pids.current` and `io.max` files when they are readable. This makes
configured limits visible in diagnostics rather than inferring them from controller
advertisement alone. The report explicitly warns that ancestor cgroups may impose additional
constraints and that read access does not prove delegated write authority.

This is strictly read-only: no cgroup directory is created, no process is moved, and no
controller file is written. A future active delegation test must be restricted to an
administrator-provisioned delegated subtree and must verify readback and cleanup there.



### Typed cgroup limit snapshot

Preflight now builds an internal `CgroupLimitSnapshot` from the current process cgroup's
read-only files. Memory and PID limits accept only unsigned decimal values or the kernel's
`max` sentinel; counters must parse as `u64`; `cpu.max` must contain exactly a quota and
nonzero period, with quota either `max` or an unsigned integer. Malformed values are retained
in the raw evidence as unreadable/unavailable and are not treated as valid limits. The typed
snapshot is included in diagnostics alongside the raw file values.

Unit tests cover CPU quota/period parsing, malformed values, zero periods and integer
overflow. They have not been executed. This still does not prove enforcement or delegation;
no cgroup files are written and no process is moved.



### Cgroup parser compile-safety correction

The typed snapshot reader uses a distinct `read_cgroup_file(path, name)` helper so it does
not collide with the existing one-argument `read_trimmed(path)` function. The `cpu.max`
parser now handles missing tokens explicitly rather than using the Rust `?` operator in a
tuple-returning function. Empty limit strings are rejected. Regression tests cover these
cases. This was a source review correction; it is not a substitute for `cargo test` and has
not yet been compiler-validated.


## Declarative resource policy planner

The native `resource_policy` module validates bounded memory, CPU and PID budgets and
produces the exact values intended for cgroup v2 files (`memory.max`, `memory.high`,
`cpu.max` and `pids.max`). The planner is pure: it performs no filesystem access, creates
no cgroup, moves no process and grants no execution permission. Invalid or out-of-range
policies fail before a plan is returned.

Initial policy bounds are deliberately conservative and are implementation defaults, not
claims about host capacity: memory 16 MiB–64 GiB, CPU period 1,000–1,000,000 microseconds,
nonzero CPU quota, and 1–4,096 processes. The caller must still select budgets based on
available host resources and project requirements. I/O policy and effective ancestor-limit
calculation remain future work.

Six unit tests cover plan generation, memory bounds, memory.high relationships, CPU quota
and period, PID bounds, and rejection of invalid plans. They are source-only until `cargo
test` is executed on a compatible Rust toolchain.




## Native component manifest validation

The `component` module introduces a typed manifest for native ALPHA components. It validates
a restricted component identifier, version syntax, supported ABI version, SHA-256 digest
shape, bounded and unique capability names, and the component's resource policy. A successful
validation returns a `ValidatedComponent` carrying the resource-policy-derived cgroup plan.

This creates a common admission boundary for components produced by ALPHA's future native
component factory: identity, ABI, integrity metadata, declared capabilities and resource
budget must be valid before a later installer or supervisor can consider the artifact.

Important limitation: this stage validates digest syntax only; it does not hash artifact
bytes, verify a signature, install files, grant capabilities, or execute code. Those require
separate trusted artifact verification, permission approval, atomic installation and runtime
isolation. The module has six unit tests; they are not compiler- or runtime-validated yet.


## Delegated cgroup v2 scope manager — source implemented

The new `cgroup_v2` module accepts only an existing administrator-delegated
cgroup v2 subtree where the `cpu`, `memory`, and `pids` controllers are both
available and already enabled for child scopes. It never mounts cgroupfs,
changes `cgroup.subtree_control`, or modifies host-wide delegation.

For a validated `ResourcePolicy`, it creates a uniquely named leaf scope,
writes `memory.max`, `memory.high`, `cpu.max`, and `pids.max` without
truncating pseudo-files, and reads every value back before returning the scope.
The scope exposes a pre-exec hook that attaches the calling child to
`cgroup.procs` using only open/write/close syscalls. `ProcessSupervisor::launch_in_cgroup`
now installs this hook before exec; attaching a running workload after exec is
not an accepted isolation sequence.

Scope cleanup is explicit and is refused until `cgroup.events` reports
`populated 0`. A failed or non-empty scope is retained for operator/runtime
recovery rather than recursively deleted. The manager does not create
delegation, terminate workloads, set namespaces or seccomp, drop credentials,
or authorize execution.

The supervisor now consumes this module through `launch_in_cgroup`: it prepares the leaf scope before spawn and installs the attachment hook in `pre_exec`, so the child joins the cgroup before the component executable runs. Stop/drop requests `cgroup.kill` where supported and removes only an empty scope. This wiring is source-level only; no live delegated-cgroup probe, kernel readback, Cargo build, or end-to-end process test has been run. The module does not itself authorize execution, and the feature must remain disabled unless the Runtime has a verified delegated subtree.


## Declarative seccomp policy compiler (source implemented; not activated)

The `seccomp` module compiles an explicit x86_64 syscall allowlist into classic-BPF
instructions. The generated filter checks the audit architecture first (a mismatch
terminates the process), permits only exact syscall-number matches, and returns
`EPERM` for every other syscall. Profiles are bounded to 256 unique syscall numbers;
profile identifiers and syscall-number ranges are validated before compilation.

The resulting policy records that `no_new_privs` is required, but the compiler does
not call `prctl` or `seccomp`, install a filter, select a workload profile, or authorize
execution. An empty allowlist is a valid deny-all policy. The structural validator
checks the compiler's own fixed instruction layout; it is not a general verifier for
arbitrary BPF programs.

This is a policy-construction primitive, not a production sandbox. A reviewed syscall
inventory is still required for each component class, followed by architecture-aware
kernel validation and disposable-process tests for installation, expected denials,
required runtime behavior, and irreversible filter semantics. No filter has been
installed and no Cargo build or test suite has been executed for this change.


## Versioned component isolation profile contract (source implemented; not activated)

The new `profile` module defines a versioned profile envelope for Worker, Storage,
Network and Build component classes. Each profile must explicitly declare its namespace
requirements, bounded cgroup resource policy and exact seccomp syscall inventory. The
compiler validates the profile version, identifier, required user/mount/PID/IPC/UTS
namespaces, resource plan and matching seccomp profile identifier.

No class receives an implicit syscall allowlist. In particular, the example Worker
fixture uses an empty allowlist, which denies all syscalls; it is a structural fixture,
not a runnable worker profile. A profile compilation result always carries
`execution_permitted=false`. Network namespace use is an explicit per-profile choice.

This contract is intentionally not an admission controller: it does not inspect artifacts,
resolve capability grants, probe kernel support, create namespaces, install seccomp,
create cgroups, or start processes. Before any profile becomes runnable, ALPHA must
maintain a reviewed syscall inventory for the exact binary/runtime and test it in a
disposable process against the target kernel. The six profile unit tests have not been
compiled or executed.


## In-memory isolation profile registry (source implemented; not activated)

The `profile_registry` module stores immutable profile versions and explicit component
bindings. A binding pins a component ID to one exact profile ID, version and component
class. Resolution requires the caller to provide the expected class and returns only the
compiled policy for the pinned version. Duplicate profile versions cannot overwrite prior
definitions; publishing a revision requires a new version. Existing bindings remain pinned
until explicitly unbound and rebound.

The registry has bounded capacities (1,024 profiles and 4,096 component bindings), rejects
invalid component IDs, missing profiles, class mismatches and duplicate component bindings,
and does not silently migrate a component to a newer profile. Eight unit tests were added.

This first registry is process-local and in-memory: it is not persistent, concurrent,
cryptographically authenticated, or connected to component activation or ProcessSupervisor.
It does not grant capabilities or authorize execution; resolved profiles retain
`execution_permitted=false`. Persistence and atomic update semantics must be designed
before making this registry authoritative across reboots or multiple services.


## Persistent isolation profile registry (source implemented; validation pending)

The registry now has a `PersistentProfileRegistry<B: StorageBackend>` adapter over the
existing Runtime-owned native storage contract. The isolation crate depends on the local
`alpha-storage-contract` crate; the public Rust alias used by this module is
`alpha_native_storage`.

The adapter stores one versioned JSON state record in a dedicated storage namespace.
Every mutation follows one transaction: read the current snapshot, deserialize and
validate the complete registry, apply exactly one operation, serialize the new state,
enforce the storage value-size limit, then commit with the backend's expected-generation
check. A conflict or backend error prevents a successful update. The journal backend
provides the durable append-and-sync behavior; the registry itself does not open files.

On open and every load, the adapter rejects unknown schema versions, malformed JSON,
duplicate profile versions, invalid component IDs, missing profile references, class
mismatches and capacity violations. Profile definitions remain immutable; bindings pin
an exact profile version. Two persistence tests cover journal reopen/recovery and
unknown-schema rejection.

This is persistence, not a security authorization boundary. The storage backend and
namespace must remain Runtime-owned and inaccessible to components. The adapter does
not authenticate registry authors, verify artifact hashes/signatures, grant capabilities,
or set `execution_permitted`; resolved profiles still carry `false`. No Cargo build or
tests have been executed for this change, and the lockfile was updated from the known
local dependency graph but still requires Cargo validation.


## Fail-closed component admission controller (source implemented; not wired to ProcessSupervisor)

The `admission` module introduces an explicit admission decision after profile resolution.
It requires an `ArtifactVerification` token produced by `verify_artifact_sha256`; callers
can no longer supply a digest string plus an `artifact_integrity_verified` boolean. The
admission digest is derived directly from that token. It also requires a non-forgeable publisher-signature token bound to the same artifact
digest, manifest component ID and manifest version, then checks exact component identity
and class, requested-versus-granted
capabilities, required kernel preflight evidence, and verified cgroup, seccomp, namespace,
filesystem, privilege-drop and process-tree controls.

Admission rejects absent, non-available or duplicate required kernel evidence. Capability
requests must be a subset of the Runtime grants. The resulting permit is bound to the
component ID, artifact digest, profile ID/version and component class; callers can inspect
these fields but cannot construct a permit directly.

The evidence constructor is crate-private by design. Its artifact-integrity input is now
a non-forgeable verifier token; isolation booleans still require future trusted producers inside the crate and must not
be populated from caller assertions. The signature token is currently impossible to mint
in production because the Ed25519 backend is deliberately unavailable. The
module does not validate publisher signatures, install seccomp, create namespaces,
configure cgroups, drop privileges or supervise process trees. It is not yet connected to ProcessSupervisor
and does not launch anything.

Four initial unit tests cover successful gate evaluation, missing capability grants,
missing/unavailable kernel evidence, artifact/isolation failures and identity/class
mismatches; an additional test rejects duplicate kernel evidence. These tests are source
only and have not been run. Until each evidence producer exists and is independently
verified on the target kernel, ALPHA must not construct admission evidence and execution
remains denied.


### Admission fail-closed correction

Admission now rejects a compiled profile when `execution_permitted` is false. Since the
current profile compiler deliberately sets this field to false, profiles produced by the
normal compilation path cannot receive an admission permit yet. The positive unit fixture
sets the field to true only to exercise the gate evaluator; it is not a production profile.
A separate test asserts that a non-executable compiled profile is denied. This intentionally
keeps the runtime closed until a future trusted preparation pipeline can establish all
execution prerequisites.


## Kernel-backed artifact SHA-256 verifier (source implemented; not integrated)

The new `artifact_verifier` module hashes a candidate regular file through Linux
`AF_ALG` using the kernel's `sha256` hash implementation. It introduces no Cargo
dependency and does not shell out to external programs. If AF_ALG or the SHA-256 kernel
algorithm is unavailable, verification returns an error and fails closed.

The verifier rejects malformed expected digests, a supplied final-component symlink,
non-regular files and files larger than 512 MiB. It opens the canonicalized path with
`O_NOFOLLOW | O_CLOEXEC`, streams at most 64 KiB per read, checks for unexpected trailing
bytes, and compares device, inode, size, modification time and change time before/after
the read. Digest comparison is byte-wise and does not return a partial success.

This proves only that the bytes read match the supplied SHA-256 digest. It does not prove
who published the artifact, that the manifest is trusted, or that the file cannot be
changed after verification. Parent-directory race resistance, immutable installation,
signature verification and trust-store management remain separate requirements. The
verifier now supplies the non-forgeable artifact token consumed by `AdmissionEvidence`.
It is not connected to the installer or ProcessSupervisor; no component is authorized
by this module.

Five unit tests cover digest parsing, mismatch, the known SHA-256 vector for `abc`,
symlink rejection and directory rejection. They are source-only and have not been
compiled or executed on the target kernel.


## Publisher trust store and signature contract (source implemented; cryptography unavailable)

The `signature` module defines a bounded in-memory publisher key store for Ed25519
public keys, exact 32-byte key validation, stable key IDs, active/revoked status and
one-way revocation. Key rotation uses a new key ID; a revoked key cannot be reactivated.
The detached signature envelope is bound to the artifact SHA-256, component ID and
component version using a domain-separated canonical message format.

Admission no longer accepts a publisher-signature boolean. It requires a private
`SignatureVerification` token and checks that its digest, component ID and version
match the independently verified artifact and manifest. It also rechecks that the
signing key remains active at admission time, so revocation after signature verification
invalidates the candidate. The token cannot be constructed
by external callers. Unit tests use a clearly test-only constructor solely to exercise
the admission gate; it is not compiled into production builds.

The trust store now uses `PersistentTrustedKeyStore<B, A>` over the
Runtime-owned storage contract and a `MonotonicTrustAnchor`. The protected anchor
binds BOTH a monotonic sequence and the SHA-256 digest of the exact serialized trust
snapshot. The digest is calculated through the Linux kernel AF_ALG SHA-256 backend,
the same backend used by artifact verification; there is no software fallback. Loads
reject either sequence rollback or same-sequence state replacement. Mutations compare
the complete prior anchor state, then advance it atomically before committing ordinary
storage. A crash or storage conflict after anchor advancement can make the store
unavailable, but cannot make an older or altered trust snapshot acceptable.

The provider trait is an `unsafe` platform contract: implementors assert that the
sequence AND digest live in rollback-resistant hardware state and that reads and
compare-and-advance are authentic, atomic and durable. Provider identity is validated
at construction but is not itself proof of hardware security. No hardware-backed
implementation is included, and no software/file/database fallback is provided.
Tests use an in-memory fake solely to exercise state transitions; this is not security
evidence. Until a concrete TPM/Secure Element provider is integrated and independently
validated, persistent trust-store operations cannot be enabled in production.

A crate-private `RuntimeTrustAuthority` facade now centralizes publisher provisioning,
revocation and verification for trusted Runtime code. It is not exposed to components.
The persistent adapter does not own or provision its namespace. Root-key provisioning, a concrete authenticated platform-owner verifier, revocation
distribution and operational key-rotation policy remain outstanding.

**Critical limitation:** no audited Ed25519 implementation is present in the offline
dependency set. `verify_component_signature` therefore always fails closed for an
active key with `CryptographicBackendUnavailable`; it never mints a production
verification token. Unknown keys, revoked keys, malformed digest/identity/version and
wrong signature lengths are rejected before backend invocation. No publisher signature
is currently accepted and no component can become executable through this contract.


### Operation-bound platform-owner approval boundary

Publisher provisioning and revocation now require a signed owner-approval envelope
through the Runtime-only `PlatformOwnerApprovalVerifier` contract. The verifier receives
the exact requested operation: provisioning binds the key ID and SHA-256 digest of the
submitted public key; revocation binds the key ID. Envelopes are bounded to 4 KiB.
The verifier contract requires platform-root authentication, operation binding, expiry
validation and durable, rollback-resistant nonce consumption before it may approve an
operation. The approval is consumed before the trust-store mutation; if the subsequent
storage update fails, the owner must issue a fresh approval.

The verifier is an `unsafe` platform contract because its implementation is part of
the trusted computing base. No concrete verifier, owner-key enrollment flow, signed
envelope format or hardware-backed replay ledger is included. Therefore there is
currently no implementation capable of authorizing publisher changes. Components
cannot implement or call this crate-private interface. This is an enforced integration
boundary, not a claim that owner authentication is already operational.


### Canonical platform-owner approval envelope v1

The Runtime trust facade now parses a bounded binary envelope before passing any
approval to the platform verifier. The wire format is big-endian and canonical:

- 8-byte magic `ALPHAOWN`, followed by a 16-bit version (`1`).
- 8-bit operation code (`1` provision, `2` revoke) and 8-bit key-ID length,
  followed by a 1–96 byte restricted ASCII key ID.
- Provision only: exactly 32 raw bytes containing the SHA-256 digest of the
  public key being registered.
- Exactly 32 nonce bytes, which cannot be all zero.
- A nonzero 64-bit Unix expiry timestamp.
- Exactly 64 signature bytes.

The signed message is the exact envelope prefix from magic through expiry;
the signature is the final 64 bytes. Trailing bytes, truncation, unknown versions
or operations, malformed key IDs, zero nonces, zero expiry and operation/target
mismatches are rejected before the verifier is called. The parser enforces a
4 KiB total envelope limit. The verifier remains responsible for authenticating
the signed prefix and enforcing expiry against a trusted clock, then atomically
consuming the nonce in rollback-resistant state.

This defines the serialization and parsing contract only. It does not implement
Ed25519 verification, trusted time, owner-root provisioning or durable nonce
storage. No production verifier exists; trust administration remains unavailable.


### Composición verificable de aprobación del propietario

La fachada ahora separa tres proveedores: `OwnerApprovalSignatureVerifier` para verificar la firma contra una raíz fijada por la plataforma, `OwnerApprovalClock` para obtener tiempo autenticado y `OwnerApprovalNonceLedger` para consumir nonces de forma atómica y resistente a rollback. `VerifiedOwnerApprovalVerifier` coordina los pasos en este orden estricto:

1. Anteponer el dominio binario `JAZBELX-ALPHA-PLATFORM-OWNER-APPROVAL-V1\0` al prefijo canónico firmado y verificar la firma.
2. Consultar el reloj confiable y rechazar si el tiempo es cero o la aprobación ya expiró (`now >= expires_at`).
3. Consumir el nonce bajo el identificador de la raíz propietaria; el proveedor debe garantizar durabilidad, atomicidad y resistencia a restauraciones/rollback.

Una firma inválida no consulta el reloj ni consume el nonce. Una aprobación expirada no consume el nonce. Los contratos de firma y ledger son `unsafe` deliberadamente porque sus implementaciones forman parte de la base de cómputo confiable. Las pruebas añadidas usan proveedores ficticios solo para comprobar orden y contrato; no constituyen criptografía, reloj seguro ni almacenamiento anti-replay real.

**Estado:** el orquestador está implementado, pero no hay proveedor Ed25519 de producción, fuente de tiempo autenticada ni ledger anti-rollback integrado. La administración de publicadores continúa bloqueada y no debe habilitarse.


### Identidad explícita de la raíz propietaria

El proveedor de firma recibe ahora el `owner_key_id` explícitamente junto con el mensaje canónico y la firma. Ese mismo identificador se utiliza como espacio de nombres del ledger anti-repetición. El proveedor criptográfico debe resolverlo exclusivamente a una clave raíz previamente fijada por la plataforma; no puede aceptar claves suministradas por el envelope ni por componentes. La prueba de contrato comprueba que el identificador llega al proveedor.

Se añadió además una prueba negativa que garantiza que una firma inválida no consulta el reloj ni toca el ledger. Esto refuerza el orden de autenticación antes de cualquier operación con estado.


### Casos negativos adicionales de aprobación del propietario

Se añadieron pruebas de contrato para tres fallos que deben permanecer cerrados:

- Un identificador de raíz propietaria malformado se rechaza antes de invocar al proveedor criptográfico.
- Un reloj que devuelve tiempo cero se considera no confiable; la aprobación se rechaza y el nonce no se consume.
- Un nonce ya utilizado propaga el error Replay sin reintentar ni alterar el resultado.

Estas pruebas verifican el orden y la propagación de errores del orquestador, no la seguridad de proveedores reales. Los proveedores de firma, reloj y ledger continúan siendo contratos sin implementación de producción. El administrador de confianza sigue deshabilitado.


### Vinculación de la aprobación a una clave raíz fijada en la imagen

Se añadió `PlatformOwnerRootKey`, un objeto con campos privados que conserva el identificador, los 32 bytes de clave pública y su huella SHA-256. Su constructor valida el identificador y compara la huella calculada mediante AF_ALG con el digest esperado por el manifiesto de la imagen de plataforma. El proveedor de firma recibe el objeto pin completo y verifica contra esos bytes exactos; el identificador del mismo pin delimita el espacio de nonces.

Esto elimina la resolución ambigua de una clave a partir de un simple ID dentro del proveedor criptográfico. Sin embargo, todavía no existe un manifiesto de imagen firmado ni un punto de bootstrap que invoque el constructor con valores auténticamente fijados. El constructor es `pub(crate)`, por lo que su uso sigue siendo responsabilidad exclusiva del código de plataforma confiable. Las pruebas usan una clave ficticia y solo validan huella/identidad; no prueban Ed25519. No se ha habilitado la administración de confianza.


### Bootstrap autenticado de la raíz propietaria de ALPHA

Se añadió el contrato `ALPHAROT` v1 para cargar la clave raíz propietaria desde un manifiesto de imagen autenticado por una autoridad de instalación separada. El parser exige versión exacta, ID ASCII canónico, clave pública Ed25519 de 32 bytes, firma de 64 bytes, límite de 256 bytes y ausencia total de datos sobrantes. La firma se verifica sobre el prefijo exacto del manifiesto con el dominio `JAZBELX-ALPHA-OWNER-ROOT-MANIFEST-V1\\0`.

`PlatformOwnerRootBootstrap` solo construye `PlatformOwnerRootKey` después de que el proveedor de instalación acepte la firma. La huella SHA-256 se deriva de la clave autenticada; no se acepta un digest entregado por variables de entorno, componentes, approvals ni el trust store. El proveedor de instalación es un contrato `unsafe` y debe usar una clave de instalación fija dentro de la imagen verificada, nunca una clave proporcionada por el propio manifiesto.

Las pruebas agregadas usan un verificador ficticio para comprobar el dominio, el orden de autenticación, la detección de alteraciones, IDs inválidos y bytes sobrantes. **No son una implementación criptográfica ni validan una imagen real.** Todavía faltan la clave pública de instalación realmente fijada durante la construcción de la ISO, el firmador offline del manifiesto, un proveedor Ed25519 auditado y la integración con el arranque verificado. Por ello, el bootstrap no está conectado al arranque y la administración de confianza permanece deshabilitada.


La batería de contrato también rechaza manifiestos truncados, con magic o versión incorrectos, firma que no corresponde al contenido, y tamaños superiores al límite de 256 bytes. Estas pruebas emplean un verificador de fixture y no sustituyen pruebas criptográficas con claves reales.


## Herramienta offline para el manifiesto raíz ALPHAROT

Se añadió `tools/owner_root_manifest.py` para preparar y empaquetar el formato binario ALPHAROT v1 que consume `PlatformOwnerRootBootstrap`. La herramienta usa únicamente la biblioteca estándar de Python y ofrece tres operaciones:

- `prepare`: construye el prefijo canónico (magic, versión, ID y clave pública Ed25519) y el mensaje exacto `DOMAIN || prefijo` que debe firmar la autoridad de instalación.
- `assemble`: adjunta una firma Ed25519 raw de exactamente 64 bytes y valida límites, identidad y ausencia de bytes sobrantes.
- `inspect`: muestra metadatos estructurales y SHA-256 de la clave pública.

Ejemplo de preparación en una estación offline:

```sh
python3 tools/owner_root_manifest.py prepare \
  --key-id jazbelx-installation-root \
  --public-key-hex '<64-hex-chars>' \
  --prefix-out owner-root.prefix \
  --signing-message-out owner-root.signing-message
```

La estación de firma debe firmar **los bytes exactos** de `owner-root.signing-message` con la clave privada de instalación y exportar la firma Ed25519 raw de 64 bytes. Después:

```sh
python3 tools/owner_root_manifest.py assemble \
  --prefix owner-root.prefix \
  --signature owner-root.signature \
  --output owner-root.manifest
python3 tools/owner_root_manifest.py inspect --manifest owner-root.manifest
```

La herramienta no lee, almacena ni genera claves privadas, no verifica firmas y no convierte un manifiesto estructuralmente válido en una raíz confiable. La firma debe verificarse durante el arranque mediante un proveedor criptográfico auditado, contra una clave de instalación independiente fijada en la imagen verificada. No colocar claves privadas en el repositorio, variables de CI ni artefactos de compilación. No hay todavía un hook de imagen/ISO conectado ni una clave raíz real provisionada; por tanto, este flujo prepara artefactos, pero **no habilita confianza de producción ni administración de publishers**.

Las pruebas de formato están en `ci/test-owner-root-manifest-tool.py` y pueden ejecutarse con:

```sh
python3 ci/test-owner-root-manifest-tool.py
```


## Protección efectiva del pipeline ISO

El workflow real `.github/workflows/build-iso.yml` ejecuta ahora `ci/guard-owner-root-image.py` después de aplicar el overlay y antes de instalar live-build. El guard inspecciona tanto el overlay como el árbol `includes.chroot` preparado y rechaza:
- manifiestos `owner-root.manifest` o `platform-owner-root.manifest` aún no verificables durante el arranque;
- archivos de clave privada de instalación con nombres reservados para el root de ALPHA.

La puerta permite construir una ISO candidata **sin** raíz propietaria provisionada y deja explícito que no es una imagen confiable para administración de publishers. Esto evita introducir un manifiesto que solo pase validación estructural, o material privado, dentro de la ISO. Las pruebas del guard y de la herramienta de manifiestos también se ejecutan en el workflow.

Este guard no sustituye la futura verificación Ed25519 ni convierte el arranque en verificado. La habilitación de una ISO de producción requerirá reemplazar esta política de bloqueo por un paso de verificación criptográfica real, enlazado al arranque y a una clave de instalación pública fijada de forma independiente.


## Feature-gated Ed25519 verification provider (source added; not provisioned)

The isolation runtime now contains a concrete Ed25519 verifier backed by
`ed25519-dalek 2.1.1`. It uses strict verification for both trust transitions:
the installation signature over an ALPHAROT manifest is checked against a
compile-time embedded installation public key, while owner approvals are
checked against the exact `PlatformOwnerRootKey` authenticated by that bootstrap.

The provider is isolated behind the opt-in Cargo feature
`owner-root-production`; the default feature set remains empty. Enabling the
feature requires the release process to provision this exact build input:

`alpha-layer/isolation-runtime/config/owner-root/installation-root.pub`

It must contain exactly 32 raw public-key bytes. The file is deliberately not
committed and no key has been generated or invented. A production-feature build
therefore cannot compile until the owner provisions the real public key through
the offline key ceremony. The private key must remain offline and must never
enter Git, CI secrets, the ISO build context, or runtime storage.

The provider includes RFC 8032 test-vector coverage for valid signatures and
negative cases for modified messages/signatures. Those tests are compiled only
when `owner-root-production` is enabled, which itself requires the provisioned
public key file. The repository connector has not compiled or executed these
Rust tests; the source addition is not a claim of cryptographic validation.

This closes the missing algorithm implementation at source level, but it does
**not** activate owner trust: there is still no boot-time callsite, no real
installation key provisioned, no signed production manifest, no trusted clock,
no rollback-resistant nonce ledger, and no complete verified-boot chain. The
ISO workflow remains candidate-only. Do not enable the feature or ship a
production image until the key ceremony, boot integration, trusted time,
anti-rollback provider, and target-device verification are complete.
