# BUILD ENGINE — estado de implementación

| Capacidad | Estado |
|---|---|
| Componente dentro de ALPHA OS | Foundation creada |
| Parser TOML y validación del registro | Implementado |
| Verificación SHA-256 del ejecutable | Implementado |
| Validación de plan | Implementado parcialmente |
| Fallback de ejecución en host | Bloqueado explícitamente |
| Namespaces user/mount/PID/network | Pendiente de enforcement integrado |
| cgroups v2 y límites efectivos | Pendiente de enforcement integrado |
| seccomp, no_new_privs y capabilities | Pendiente de enforcement integrado |
| Adquisición de toolchains offline | Verificador de bundle implementado; toolchain confiable aún no provisionada |
| Artefactos, provenance y hashes | Verificación parcial; recolección segura pendiente |
| Recuperación tras interrupción | Pendiente |
| Adaptador de ISO | Pendiente |
| Integración de build ISO | Pendiente |

No habilitar ejecución hasta superar aislamiento, recuperación y pruebas negativas sobre kernel Linux real.

## Offline Toolchain Bundle Verifier

`alpha_build_engine.toolchain_provision` validates a manually staged toolchain bundle using
an explicit TOML manifest. It verifies SHA-256 for the original archive, compiler executable,
and the complete extracted sysroot tree. Symlinks and special files inside the sysroot are
rejected; compiler and archive paths must remain inside the staged bundle. It can atomically
write a registry entry with the verified digests.

This is deliberately a verifier, not an installer: it does not download, extract, install,
execute, or compile anything. The original archive must be staged by the operator and its
trusted digest must be obtained independently. A self-authored manifest is not a trust anchor;
ALPHA must compare its values with a trusted release or reproducible build record before
accepting a toolchain. The registry remains empty until a real bundle is independently verified.

Runtime verification rechecks both the compiler executable hash and the complete sysroot hash
before a build plan can proceed. The runner still refuses all execution because the native
isolation backend is not implemented. The native build-engine test suite passed in GitHub
Actions run 912; this verifies the implemented checks, not the presence of a trusted toolchain
or permission to execute a compiler.

## Execution admission

| Capacidad | Estado |
|---|---|
| Contrato de admission v1 y JSON Schema | Definido; validación estructural pasó en CI run 912 |
| Emisión firmada por Guardian | Pendiente |
| Verificación Ed25519 de producción para admissions | Pendiente |
| Backend Ed25519 de runtime trust | No disponible en el binario actual; el verifier de firmas de publisher falla cerrado con `CryptographicBackendUnavailable` |
| Reutilización de aprobación de instalación | No válida: dominio/envelope distintos y nonce no consumido |
| Nonce ledger durable y anti-replay para build admission | Pendiente |
| Enforcement de perfil aislado en runtime | Pendiente |
| Ejecución de compiladores con admission | Bloqueada |

### Frontera con el runtime de confianza existente

El runtime ya contiene `admission.rs`, que evalúa evidencia de admisión de componentes
(identidad, firma de artefacto, perfil, capacidades y pruebas de kernel). Esa API no valida
el envelope de BUILD EXECUTION ADMISSION v1 y no debe tratarse como sustituto del verificador
de compilaciones.

También existe código fuente preparado en `runtime_trust/crypto.rs` que usa
`ed25519-dalek` y una clave raíz de instalación incluida en la imagen. No está conectado
al crate compilado: `Cargo.toml` y `Cargo.lock` actuales no declaran esa dependencia, y el
archivo de clave de instalación requerido no está presente en el repositorio. Por tanto, no
se debe habilitar ese módulo ni introducir una clave de prueba para hacer pasar CI. La
integración requiere completar primero la ceremonia de provisionamiento de la raíz de
instalación y añadir la dependencia/lockfile de forma revisada.

El contrato de BUILD EXECUTION ADMISSION define otro dominio criptográfico y vincula la
autorización al request, policy revision, runtime, toolchain, recursos, workspace y política
de artefactos. La integración debe reutilizar la raíz autenticada y el almacén persistente de
confianza existentes, pero implementar un verificador específico para ese envelope y su
ledger anti-replay; no debe crear un trust store paralelo ni reutilizar la aprobación de
instalación como autorización de build.

La validación estructural del schema no valida firmas, no consume nonces y no concede
autoridad. El estado fail-closed se conserva hasta que todas las puertas estén implementadas
y probadas sobre kernel Linux real.

## BUILD EXECUTION ADMISSION verifier boundary

| Capability | Estado |
|---|---|
| Parser estricto del envelope v1 | Implementado |
| Rechazo de claves JSON duplicadas y campos desconocidos | Implementado |
| Validación de tipos, límites, rutas y encoding de firma | Implementado |
| Freshness máxima de cinco minutos y bindings en vivo | Implementado |
| Construcción del mensaje canónico con domain separation | Implementado |
| Adaptador hacia Guardian trust provider | Interfaz definida; no conectado |
| Verificación Ed25519 de producción | Pendiente |
| Consumo durable y anti-replay del nonce | Implementado sobre el estado persistente de Runtime Trust; requiere CI y validación del proveedor de ancla real |
| Permiso de ejecución | Bloqueado explícitamente |

El módulo `alpha_build_engine.execution_admission` solo devuelve un objeto
con firma verificada cuando un proveedor de confianza externo al módulo acepta
la firma. No crea ni administra claves. Los tests usan un proveedor simulado
para comprobar el contrato y los rechazos; no son evidencia de criptografía
de producción. El resultado mantiene `nonce_consumed=false` y
`execution_authorized=false`. No habilita el runner ni cambia el estado
no-ejecutable del BUILD ENGINE.

## Ledger de nonces de BUILD EXECUTION ADMISSION

Se añadió consumo de nonces de un solo uso dentro del mismo estado persistente
y autenticado del Runtime Trust. No se creó un segundo almacén ni una segunda
raíz de confianza. El ledger usa la transacción de storage y la misma secuencia
y digest protegidos por `MonotonicTrustAnchor` que el trust store de publishers.

- El nonce queda asociado al identificador de la raíz propietaria.
- La inserción y actualización del estado son atómicas a través del contrato
  transaccional de storage y del compare-and-advance del ancla.
- Una repetición devuelve denegación.
- Un conflicto, fallo de persistencia, fallo del ancla o capacidad agotada
  produce denegación; no hay fallback en memoria.
- El test persistente comprueba repetición después de cerrar y reabrir el store.

El límite actual es de 100 000 nonces; al alcanzarlo el sistema falla cerrado.
No se purgan nonces automáticamente, porque hacerlo sin una política de
retención autenticada podría reabrir una autorización antigua.

Esto todavía no demuestra rollback resistance de producción: el proveedor
hardware/firmware real de `MonotonicTrustAnchor` no está integrado. Las pruebas
con ancla en memoria solo validan el contrato. La ejecución de compiladores
permanece bloqueada.

### Live build admission bindings (2027-01-02)

- The Rust build-admission verifier now requires a typed `BuildExecutionBindings` value supplied separately from the signed envelope.
- Before signature verification or nonce consumption, it compares every execution-relevant signed claim against those live bindings: request digest, policy revision, runtime identity/protocol/profile/evidence, toolchain identity and digests, resource quotas, workspace/source/output policy, disabled network/egress, exact capabilities, and artifact limits/paths.
- A mismatch fails closed with `WrongOperation`; signature verification and nonce ledger are not called.
- A Rust regression test covers a quota mismatch and asserts both signature and nonce providers remain untouched.
- Important: this is a verifier contract boundary, not proof that production composition currently obtains each binding from independently trusted live state. The caller wiring, production Ed25519 provider, trusted clock/root bootstrap, hardware-backed rollback resistance, and complete kernel isolation remain unvalidated. No build execution is authorized.

### Production crypto integration clarification (2027-01-02)

- A source file `alpha-layer/isolation-runtime/src/runtime_trust/crypto.rs` contains an Ed25519 implementation using `ed25519-dalek` and an RFC 8032 known-answer test, but it is not declared as a module in `runtime_trust.rs` and is not compiled by the current crate.
- The current `Cargo.toml` does not declare `ed25519-dalek`; the source also references an installation-root public-key file under `isolation-runtime/config/owner-root/installation-root.pub`, which is not present in the repository tree.
- Therefore this file is an unintegrated implementation draft, not a production provider and not covered by current CI. Production crypto remains unavailable until the dependency, provisioned root-key artifact, build feature/configuration, bootstrap path, and tests are integrated and validated without embedding a development key.

### Owner-root bootstrap boundary hardening (2027-01-02)

- The generic `InstallationManifestVerifier` trait and `PlatformOwnerRootBootstrap` constructor/path are now compiled only under `cfg(test)`.
- This prevents production crate code from supplying an arbitrary verifier implementation to the generic bootstrap and deriving a `PlatformOwnerRootKey` before the real installation-root verifier is integrated.
- The static CI guard asserts that the trait, bootstrap type, and implementation remain test-only.
- The production constructor for an authenticated owner-root pin remains private. The staged `crypto.rs` implementation is still not linked or trusted, and no root key has been provisioned.
- This is an intentional closed state, not a completed production bootstrap. Production bootstrap remains unavailable until a reviewed verifier is linked to the actual image-pinned installation root and covered by real cryptographic tests.

## Read-only toolchain inventory (2027-01-02)

- `alpha_build_engine.toolchain_inventory.inspect_toolchains` reports only entries declared in the configured TOML registry.
- Each declared compiler and sysroot is checked against the registered SHA-256 digests; no compiler is executed and no PATH search, download, installation, or registry mutation occurs.
- A registry entry is classified as `integrity_verified` or `declared_but_unverified`. Hash consistency is not provenance authentication and does not authorize execution.
- The current repository registry is intentionally empty, so the inventory must report zero toolchains.
- CLI: `PYTHONPATH=alpha-layer/build-engine python3 -m alpha_build_engine inspect-toolchains`.
- `compiler_execution_performed` and `build_execution_permitted` remain false in every report.

## Declarative development capability planning (2027-01-02)

- Added `development-capabilities.toml`, a schema-v1 catalog for Rust, Python, C, C++, assembly, native linking, packaging, and build orchestration.
- The catalog is descriptive only. It does not assert that tools are installed, trusted, or usable on the current host.
- Added `alpha_build_engine.capability_catalog`, a strict parser that rejects unknown/missing fields, duplicate IDs/roles, unknown dependencies, and any policy drift that could enable execution.
- Added `alpha_build_engine.development_planner`, which maps an already validated request to declared capabilities and emits a deterministic dependency order. It does not inspect PATH, resolve packages, select a compiler, or execute tools.
- The current Component SDK request contract supports Rust only; the planner explicitly rejects unsupported languages instead of guessing.
- The planner marks toolchain resolution as `not_resolved` and records that no tool was selected, installed, invoked, or built.
- Regression tests cover catalog validation, dependency order, missing/unknown dependencies, dependency cycles, unsupported languages, and invalid inventory metadata.
- CI run 977 exposed a catalog typo: C/C++ referenced `assembler.native` while the declared capability ID is `assembly`. The catalog was corrected to reference `assembly`; run 977 remains a failed historical run, not a passing validation.
- Intermediate workflows were cancelled by concurrency while files were being added. A completed run on the final feature commit is required before marking the planner validated.
- Build execution remains prohibited; the toolchain registry remains empty and native isolation/trust production gates remain unresolved.
