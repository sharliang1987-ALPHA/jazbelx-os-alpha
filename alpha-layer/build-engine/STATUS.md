# BUILD ENGINE — estado de implementación

| Capacidad | Estado |
|---|---|
| Componente dentro de ALPHA OS | Foundation creada |
| Parser TOML y validación del registro | Implementado |
| Verificación SHA-256 del ejecutable | Implementado |
| Validación de plan | Implementado parcialmente |
| Fallback de ejecución en host | Bloqueado explícitamente |
| Namespaces user/mount/PID/network | Pendiente |
| cgroups v2 y límites efectivos | Pendiente |
| seccomp, no_new_privs y capabilities | Pendiente |
| Adquisición de toolchains offline | Pendiente |
| Artefactos, provenance y hashes | Pendiente |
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

Runtime verification now rechecks both the compiler executable hash and the complete sysroot
hash before a build plan can proceed. The runner still refuses all execution because the native
isolation backend is not implemented. Seven adversarial tests are defined in
`tests/test_toolchain_provision.py`; existing core tests were extended. They have not been run.

## Execution admission

| Capability | Estado |
|---|---|
| Contrato de admission v1 y JSON Schema | Definido; validación estructural añadida a CI, pendiente de ejecución CI |
| Emisión firmada por Guardian | Pendiente |
| Verificación Ed25519 de producción para admissions | Pendiente de integración con trust anchor |
| Backend Ed25519 de runtime trust | No disponible: verifier actual falla cerrado con `CryptographicBackendUnavailable` |
| Reutilización de aprobación de instalación | No válida: dominio/envelope distintos y nonce no consumido |
| Nonce ledger durable y anti-replay | Pendiente |
| Enforcement de perfil aislado en runtime | Pendiente |
| Ejecución de compiladores con admission | Bloqueada |

El contrato no es una autorización operativa. El estado fail-closed se conserva hasta que todas las puertas de seguridad estén implementadas y probadas sobre kernel Linux real.
