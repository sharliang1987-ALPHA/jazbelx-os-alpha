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
| Ledger durable y anti-replay de nonce para build admission | Interfaz implementada; proveedor de ancla real pendiente |
| Enforcement de perfil aislado en runtime | Pendiente |
| Ejecución de compiladores con admission | Bloqueada |

La validación estructural del schema no valida firmas, no consume nonces y no concede
autoridad. El estado fail-closed se conserva hasta que todas las puertas estén implementadas
y probadas sobre kernel Linux real.

## Read-only toolchain inventory (2027-01-02)

- `alpha_build_engine.toolchain_inventory.inspect_toolchains` reports only entries declared in the configured TOML registry.
- Each declared compiler and sysroot is checked against registered SHA-256 digests; no compiler is executed and no PATH search, download, installation, or registry mutation occurs.
- Hash consistency is not provenance authentication and does not authorize execution.
- The repository registry is intentionally empty, so the inventory reports zero toolchains.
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
- CI run 977 exposed a catalog typo: C/C++ referenced `assembler.native` while the declared capability ID is `assembly`. The catalog was corrected to reference `assembly`; run 977 therefore remains a failed historical run, not a passing validation.
- CI runs triggered by intermediate commits were cancelled by workflow concurrency. The next completed run on the final feature commit must be used to determine validation status.
- Build execution remains prohibited; the toolchain registry remains empty and the native isolation/trust production gates remain unresolved.
