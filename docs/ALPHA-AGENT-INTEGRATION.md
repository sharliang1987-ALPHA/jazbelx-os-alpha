# ALPHA AGENT — integración en ALPHA OS

**Estado:** código del núcleo integrado en el overlay de escritorio; ejecución y pruebas de extremo a extremo pendientes.  
**Origen:** `jazbelx-cloud-admin/jazbelx-ai-lab`, ref `alpha-agent/0.34-readonly-file-inspection`, commit `ba1bc44668e79a2cf5b1f37d9cf9113e33087075`.  
**Destino:** `jazbelx-cloud-admin/jazbelx-os-alpha:main`.

## Qué se integra

- Núcleo FastAPI ALPHA AGENT y módulos de configuración, autenticación, memoria conversacional SQLite, proveedores, planner, cola de tareas, workflows, Permission Broker, sandbox y recuperación.
- ALPHA ASSISTANT conserva su interfaz y selector de modelos, pero las conversaciones pasan por ALPHA AGENT en lugar de enviar el historial directamente a Jan.
- El supervisor local inicia el API como el usuario de escritorio, en un puerto efímero ligado exclusivamente a `127.0.0.1`.
- La autenticación usa un token local aleatorio, persistido en `~/.local/share/alpha/agent/api.token` con permisos `0600`; las bases SQLite y la conversación se guardan en el mismo directorio privado.
- El workspace queda en `~/.local/share/alpha/agent/workspace`.
- Dependencias Debian Trixie: FastAPI, Uvicorn, HTTPX, Pydantic Settings, dotenv y Bubblewrap.
- El registro de componentes identifica ALPHA AGENT como componente integrado, sin declararlo operativo antes de sus pruebas.

## Límites vigentes

- El proveedor inicial es local y compatible con OpenAI; la lista de modelos se obtiene del endpoint local configurado (Jan por defecto). No se activa proveedor cloud ni fallback silencioso.
- El catálogo de tareas sigue limitado a `workspace_list`, `workspace_read_file` y `workspace_analyze_text`. El planner puede producir vistas previas y los workflows requieren aprobación explícita por paso.
- No se habilitan shell arbitrario, navegador, acceso general a red, borrado ni reemplazo libre de archivos.
- El API local se inicia al enviar el primer mensaje y se cierra al cerrar la aplicación.
- ALPHA MEMORY mantiene un almacén curado separado, y el diario continuo de conversaciones y operaciones se consulta automáticamente en cada turno.
- Voz, móvil, sincronización y proveedores cloud siguen desactivados.

## Validación requerida

El workflow ISO incluye pruebas del runtime local y compilación sintáctica de los módulos Agent, pero no se ha ejecutado. Antes de declarar ALPHA OS funcional se debe:
1. Ejecutar las pruebas del runtime y las pruebas del backend ALPHA AGENT.
2. Confirmar que el motor local devuelve modelos y que ALPHA AGENT completa un chat autenticado.
3. Confirmar persistencia de conversación tras cerrar y reabrir la aplicación.
4. Probar lectura del workspace, aislamiento de rutas y que Bubblewrap falle cerrado si no está disponible.
5. Probar ALPHA MEMORY por separado e integrar su Gateway read-only después de verificar identidad y alcance de proyecto.
6. Construir ISO AMD64, verificar checksum y arrancar BIOS/UEFI.

No se han ejecutado GitHub Actions, builds ISO ni pruebas de hardware con este cambio.


## ALPHA MEMORY Gateway connection

The Agent API includes the read-only Gateway, trusted identity adapter, SQLite ACL registry,
strict stdio response validation, and bounded local-engine transport. This curated Rust
memory source is an optional additional source; the continuous Python conversation and
activity journal is always queried automatically. The desktop checkbox controls only the
curated Rust records and is disabled unless `/usr/bin/alpha-memory` is installed and executable.

The authenticated single-owner bearer fingerprint is the only accepted principal. The API
fixes the project reference to `personal`; the model cannot choose a project or supply identity.
Search is limited to five records. Retrieved content is passed as explicitly untrusted reference
data. No Agent save/delete operation is exposed for this curated store; explicit record edits
remain in the separate ALPHA MEMORY interface.

If the engine or ACL initialization is unavailable, ordinary Agent chat remains available,
but an explicitly requested memory search returns HTTP 503. No silent fallback occurs.


### Packaging gate still pending

The Gateway integration is source-complete, but the live image will keep the memory
checkbox disabled until the Rust engine exists at `/usr/bin/alpha-memory`. The current
offline build script deliberately stops when `alpha-layer/alpha-memory/Cargo.lock` is
missing. That lockfile must be generated, reviewed, committed, and used to validate the
offline Rust build before the engine can be staged into the ISO. No ISO build or GitHub
Actions run has been started as part of this integration.


## Automatic project memory and weekly compaction

Every user and assistant chat turn is journaled automatically in the owner-scoped SQLite
database. Before each response, Alpha searches the hot journal and verified compressed
archives and injects matching records as untrusted historical context. No checkbox is
required for this continuous conversation memory.

Common credential formats are redacted before persistence. At the first Agent startup or
chat after a week boundary, complete prior ISO weeks are grouped by owner and project and
written to `memory-archive/<owner>/<project-hash>/<year>/<year>-Www.jsonl.gz`. The archive
is written atomically, fsynced, read back, and hash-verified before duplicate payloads are
cleared from SQLite. If compaction fails, original rows remain available. Search verifies
archive checksums before using archived records.

The operational journal now also records task creation, approval, rejection and
cancellation; workflow creation, per-step approval/rejection, execution success/failure,
and cancellation. Workflow execution records bounded result metadata: file counts and a
sample of paths for listings, headings and a short preview for text analysis, and byte
count plus SHA-256 and a short preview for file reads. It does not copy complete workspace
files into conversational memory.

The authenticated API middleware continues to record request intent and HTTP outcome.
Before each chat recall, Alpha synchronizes the authenticated owner's task and
workflow event tables from the local task database into the continuous journal. It also
imports deterministic snapshots of current task/workflow/step states, including bounded
worker results and failure metadata. Source event IDs and snapshot fingerprints make
repeated synchronization idempotent; a per-owner cursor avoids rescanning old event rows.
The source SQLite database remains the authoritative execution ledger. The OS cannot read
other ChatGPT conversations unless the user supplies their export file.


The Agent API also journals authenticated operation requests and result status codes. It
stores request intent before executing an API operation, strips credential-like fields
recursively, and rejects the operation if the durable journal is unavailable. Chat message
content is separately recorded as a conversation event. This creates a searchable activity
trail for task, workflow, approval, and workspace operations without storing bearer tokens
or approval tickets.


### Git repository continuity ingestion

The authenticated Agent API exposes `POST /api/v1/repositories/commits` for a
trusted repository connector or an explicitly approved local Git adapter to submit
commit metadata. Alpha records repository, commit SHA, branch, author, timestamp,
message, and bounded changed-file summaries. Commit SHA plus repository identity
forms a deterministic event ID, so repeated delivery is idempotent. Diffs and full
source files are not stored in memory; they remain in Git. The endpoint does not
clone repositories, execute repository code, or grant arbitrary network access.
The caller is responsible for obtaining commit metadata from a trusted Git source.

## Importing previous ChatGPT conversations

The repository includes `scripts/import-chatgpt-export.py` for a one-time import of the
`conversations.json` file from the user's ChatGPT data export. It uses deterministic
event IDs, so repeating the import does not duplicate already imported messages. It
validates the local ALPHA identity file and imports only user/assistant text messages.
The importer does not access ChatGPT accounts or private history on its own; the user
must explicitly provide their export file.


## Scheduled weekly compaction

A persistent systemd user timer runs the compactor every Monday at 03:15 (with a
small randomized delay). If the computer is powered off at the scheduled time,
`Persistent=true` catches up when the user's systemd session next starts. The Agent
also runs compaction at startup and before memory recall. A filesystem lock prevents
the timer and the live Agent from rewriting the same weekly archive simultaneously.


### GitHub repository URL intake (initial connector stage)

The authenticated endpoint `POST /api/v1/repositories/register` accepts only canonical
HTTPS GitHub repository URLs (`github.com/owner/name`, optionally ending in `.git`).
It rejects credentials, alternate hosts, ports, query strings, fragments, and path
shapes other than one repository. The normalized repository identity and selected
branch are persisted in the owner-scoped continuous memory journal with a deterministic
event ID, so repeated registration is idempotent.

This stage records the requested repository; it does not claim to have fetched, cloned,
or imported files. The next connector stage must fetch GitHub metadata/tree through a
trusted read-only integration, validate every path and size, then stage files in an
isolated repository workspace. No repository source is executed, no existing workspace
file is overwritten, and no GitHub write permission is required.


### Controlled GitHub snapshot import

The authenticated endpoint `POST /api/v1/repositories/import` imports a public GitHub
repository snapshot at a resolved commit SHA. It contacts only the fixed HTTPS GitHub API and raw-content hosts, disables redirects
and environment proxy inheritance, and verifies each downloaded file against its Git
object SHA-1 before writing. The recursive tree must be complete.
Imports are capped at 250 regular files, 2 MiB per file, 25 MiB total, and 180 seconds. Symlinks,
submodules, unsupported Git object modes, traversal paths, duplicate paths, and oversized
files stop the import before publication.

Files are written with non-executable permissions into a private staging directory and
published atomically under `workspace/repositories/owner/repository/commit-sha`. Existing
snapshots are never overwritten. A manifest records every imported path, Git blob SHA,
size, repository, ref, and commit. Repository code is never executed. This initial
connector supports public repositories only; private-repository credentials and larger
repository streaming are not enabled.


### Verified static analysis of imported repositories

Every successful public snapshot import is followed by a bounded static analysis. The analyzer revalidates the repository manifest and each Git blob SHA before reading files, rejects path escapes and symlinks, and never imports or executes repository code. It extracts language counts, recognized project manifests, declared dependencies, framework hints, top-level component directories, likely entry points, tests, documentation, and CI configuration. Findings are stored as an idempotent, owner-scoped github.repository.analyzed event in continuous memory, keyed by repository, commit, and analyzer version. The result is metadata discovery, not a semantic code audit or a dependency/security verdict. Analysis is bounded to the same 250-file / 25-MiB snapshot limits and does not install packages or follow project build scripts.
