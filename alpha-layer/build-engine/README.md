# ALPHA BUILD ENGINE

**Estado: foundation v0.1 — scaffold ejecutable, todavía no apto para ejecutar compilaciones.**

BUILD ENGINE es un componente interno de ALPHA OS, no un repositorio ni servicio independiente.

- Python estándar; sin Docker ni dependencias Python externas.
- Registro TOML estricto para toolchains.
- Plan de build validado y determinista.
- NativeBuildRunner bloquea toda ejecución hasta que exista un backend Linux aislado y verificado.
- Nunca se ejecuta una compilación directamente en el host como fallback.

## Comprobación

Desde la raíz del repositorio:

```sh
PYTHONPATH=alpha-layer/build-engine python3 -m alpha_build_engine validate-registry
PYTHONPATH=alpha-layer/build-engine python3 -m unittest discover -s alpha-layer/build-engine/tests -v
```

El registro no declara toolchains todavía. No se inventan versiones, rutas ni hashes.

## Puertas pendientes

1. Toolchains offline con hashes de archivos, ejecutables y sysroot.
2. Aislamiento Linux real: user/mount/PID/network namespaces, cgroups v2, seccomp, no_new_privs y drop de capabilities.
3. Workspace efímero, cuotas, timeout monotónico y terminación por cgroup.
4. Recolección segura de artefactos, provenance y SHA-256.
5. Recuperación idempotente tras SIGKILL/reinicio.
6. Pruebas negativas en kernel real; mocks no acreditan aislamiento.
7. Adaptador de construcción ISO y migración gradual del pipeline.

No invocar este scaffold para compilar la ISO. La ejecución está bloqueada deliberadamente.


## Adquisición de repositorios (núcleo inicial)

El paquete `alpha_repository_acquisition` contiene la validación determinista de fuentes Git.
- No descarga ni ejecuta código.
- Solo admite HTTPS y hosts incluidos en una allowlist proporcionada por ALPHA.
- Rechaza credenciales en URL, puertos no estándar, IPs literales, query/fragmentos y rutas no reconocidas.
- No resuelve DNS ni abre conexiones: el futuro adaptador de transporte deberá validar y fijar destinos públicos en cada conexión/redirección para impedir SSRF y DNS rebinding.

Pruebas añadidas: `alpha-layer/build-engine/tests/test_repository_source.py`.

Estado: código inicial incorporado; las pruebas todavía no se han ejecutado ni validado en Debian 13. No hay aún descarga, Git transport, LFS, submódulos, almacenamiento, credenciales ni integración con ALPHA AGENT.


### Verificación explícita del ejecutable Git

El módulo `alpha_repository_acquisition.git_binary` añade una comprobación previa del binario:
- Exige una ruta absoluta configurada; no busca `git` en PATH.
- Rechaza enlaces simbólicos en el archivo final, archivos no regulares y archivos sin permiso de ejecución.
- Rechaza permisos de escritura para grupo/otros y propietarios distintos de root o del usuario efectivo.
- Compara SHA-256 con el valor aprobado por la configuración de ALPHA.
- No ejecuta Git ni abre conexiones.

Pruebas añadidas: `alpha-layer/build-engine/tests/test_git_binary.py`.

Límite importante: esta verificación es una comprobación de identidad en el momento de inspección, no una protección completa contra sustitución posterior del archivo. Antes de habilitar ejecución, el futuro adaptador deberá cerrar esa ventana de sustitución y lanzar Git exclusivamente bajo supervisión del runtime nativo compartido. No se ha implementado todavía el transporte Git ni la política DNS/IP.


### Política de red de adquisición (validación, aún sin transporte)

El módulo `alpha_repository_acquisition.network_policy`:
- Resuelve únicamente hosts de una allowlist explícita.
- Rechaza la respuesta DNS completa si contiene una dirección no global, privada, loopback, link-local, multicast, reservada o no especificada.
- Rechaza respuestas vacías o mal formadas.
- Valida cada redirección como una fuente HTTPS nueva y limita la cadena a tres saltos como máximo.
- No abre sockets, no realiza HTTP y no ejecuta Git.

**Límite de seguridad:** la validación DNS por sí sola no evita DNS rebinding. El futuro transporte debe conectar directamente a una IP aprobada de `ApprovedDestination`, conservar el hostname original para TLS/SNI/Host y repetir la validación para cada redirección; nunca debe volver a resolver el nombre entre la aprobación y la conexión. Hasta que ese transporte exista, la adquisición de red permanece deshabilitada.

Pruebas añadidas: `alpha-layer/build-engine/tests/test_network_policy.py`. No se han ejecutado todavía.


### Coordinador de descarga (fail-closed)

El módulo `alpha_repository_acquisition.transport` incorpora la orquestación de descarga hacia staging:
- Aplica límites configurables de bytes, timeouts y hasta tres redirecciones.
- Revalida DNS/allowlist en cada salto y rechaza destinos no públicos.
- Exige respuesta HTTP 200 final; controla Content-Length y también el tamaño real del stream.
- Calcula SHA-256 durante la escritura y crea un archivo temporal con permisos privados; nunca sobrescribe un artefacto con el mismo hash.
- Si no se inyecta un backend HTTPS explícito, falla cerrado con `TransportUnavailable`.

**No es todavía un transporte de red operativo.** El protocolo `PinnedHttpsTransport` especifica que el futuro backend debe conectar directamente a una IP aprobada, conservar el hostname para SNI/validación TLS/Host, ignorar proxies del entorno, aplicar timeouts y no seguir redirecciones por su cuenta. Ningún backend real está implementado ni conectado; por tanto, las descargas continúan deshabilitadas.

La zona de staging debe existir previamente, usar ruta absoluta y no permitir escritura a grupo/otros. El coordinador no crea ni modifica permisos de esa zona.


### Contrato del transporte HTTPS nativo

La especificación `alpha_repository_acquisition/NATIVE-TRANSPORT-CONTRACT.md` fija los requisitos obligatorios del backend: conexión directa a IP aprobada, TLS/SNI contra hostname original, sin proxies, sin DNS adicional, redirects devueltos al coordinador y controles estrictos del stream. También define staging, publicación atómica sin reemplazo y pruebas adversariales requeridas.

Pruebas focalizadas del coordinador: `tests/test_repository_transport.py` (backend simulado). Estas pruebas solo cubren lógica de staging, hash, límites y fail-closed; **no acreditan TLS, pinning DNS/IP ni seguridad del runtime**. No se han ejecutado.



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

## Isolation Runtime protocol v1 client

The `alpha_build_engine.runtime_protocol` module implements the BUILD ENGINE side of the existing Isolation Runtime v1 **read-only preflight** stream contract:
- Reuses the runtime's 4-byte big-endian length prefix and 64 KiB payload ceiling.
- Emits exactly one strict `preflight` request and validates the response schema, duplicate fields, request correlation, protocol version, states, and bounded check evidence.
- Accepts caller-supplied binary streams only. The caller is responsible for a monotonic I/O deadline and cancellation.
- Recomputes aggregate status from individual checks and rejects contradictory status/permission summaries.
- Does not open sockets, spawn the runtime, invoke a compiler, or treat `execution_permitted` as authorization to build.

This is a tested protocol client boundary, **not live IPC integration**. The Rust runtime's `serve_one` adapter also accepts caller-provided streams; a supervised transport/process boundary and verified native isolation backend remain prerequisites. BUILD ENGINE continues to deny host execution.

Tests: `PYTHONPATH=alpha-layer/build-engine python3 -m unittest alpha-layer/build-engine/tests/test_runtime_protocol.py -v`.


## Supervised Isolation Runtime preflight (one-shot, read-only)

The BUILD ENGINE now has a one-shot supervisor adapter in
`alpha_build_engine.runtime_supervisor`. It:
- Requires an absolute regular ELF executable, rejects symlinks, requires the configured owner UID and read-only mode, and verifies the exact SHA-256 supplied by trusted configuration. It executes through the same already-verified open file descriptor to close the path-replacement window.
- Starts only the fixed `serve-stdio` operation; it does not accept caller-selected commands, arguments, profiles, environment variables, or working directories.
- Uses a minimal environment, closed inherited descriptors, a fresh process group, bounded framed output, a monotonic deadline, and kill/reap cleanup on failure.
- Validates the protocol version, request correlation, response schema, aggregate state, and frame boundaries before returning diagnostic preflight evidence.

The Isolation Runtime binary exposes `serve-stdio` as a single-request mode backed by the existing strict transport adapter. It handles one read-only preflight request and exits. This is private parent/child pipe IPC, not a listening socket or a general runtime daemon.

**Security boundary:** the returned `execution_permitted` field remains diagnostic and is not a build authorization token. The supervisor does not launch compilers or components. The current isolation runtime still lacks verified namespaces, cgroups, seccomp, privilege dropping, durable recovery, and production admission evidence. BUILD ENGINE remains fail-closed.

Tests: `PYTHONPATH=alpha-layer/build-engine python3 -m unittest discover -s alpha-layer/build-engine/tests -v`.

## Execution Admission Contract v1 (contract only)

`EXECUTION-ADMISSION-CONTRACT.md` and `execution-admission-v1.schema.json` define the future signed, one-use build admission boundary. The contract binds the exact build request, Guardian policy revision, runtime and isolation evidence digests, toolchain digests, resource limits, workspace, disabled network, capabilities, and artifact policy. The JSON Schema is structural validation only: it does not verify signatures, consume nonces, issue authority, enforce isolation, or enable builds. `ci/test-alpha-build-admission-contract.py` covers valid and fail-closed structural fixtures. The existing runtime trust-anchor infrastructure is the intended cryptographic integration point; no parallel trust store is introduced.

**Execution remains disabled.** Guardian issuance, production Ed25519 verification, rollback-resistant nonce consumption, real isolation enforcement, kernel-negative tests, and recovery are still mandatory before any compiler can run.


## BUILD EXECUTION ADMISSION verifier boundary

The `alpha_build_engine.execution_admission` module now performs strict v1
envelope parsing and delegates signature verification to an injected Guardian
trust-provider interface. It rejects duplicate JSON keys, unknown/missing
fields, invalid types and bounds, unsupported algorithms, unsafe artifact
paths, non-canonical signature encoding, stale/future/overlong envelopes, and
live binding mismatches. The signed message uses the contract's domain prefix
and sorted compact UTF-8 JSON without the signature field.

This is intentionally not a complete execution admission. No production trust provider is currently wired to the authenticated runtime root. The Rust Runtime Trust layer now has a one-use nonce ledger in the existing anchored trust state, but the production monotonic-anchor provider and Ed25519 backend are not available. The Python boundary still returns `nonce_consumed=false` and `execution_authorized=false`. The module creates no key store and contains no
cryptographic fallback. BUILD ENGINE remains non-executing. Unit tests use a
test double only to exercise the interface and negative validation; they do not
claim production Ed25519 verification.


The Runtime Trust integration now stores consumed build-admission nonces inside
the existing publisher trust-state document, protected by the same storage
transaction, sequence, digest, and monotonic-anchor contract. It does not create
a parallel trust store. Replays are rejected, and persistence/anchor errors fail
closed. The current tests use a memory anchor and are contract tests only; they
do not establish hardware-backed rollback resistance. The ledger has a fixed
capacity and refuses further admissions when full rather than deleting history.
