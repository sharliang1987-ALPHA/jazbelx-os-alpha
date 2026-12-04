# Auditoría inicial de BrainHUD 0.5.0 para ALPHA MEMORY

- Fecha de revisión: 2026-12-03
- Repositorio auditado: https://github.com/LATINALU/BrainHUD
- Rama: `main`
- Commit auditado: `c51945a9b1c0a9a01b1c5edbf48d6d3cf7a8ec6d`
- Alcance: revisión estática dirigida de permisos, indexación, lectura de archivos, MCP stdio, hooks, HUD HTTP y licencia.
- Estado: **NO APROBADO PARA INTEGRACIÓN NI PARA INDEXAR DATOS REALES**. Esta revisión no ejecutó `cargo test`, fuzzing, análisis dinámico ni pruebas en hardware.

## Resumen ejecutivo

BrainHUD ofrece componentes valiosos para reutilizar: arquitectura Rust por capas, SQLite/FTS5, extracción de símbolos, memoria Markdown, MCP stdio y HUD local. La licencia del repositorio es MIT; cualquier código reutilizado debe conservar el aviso de copyright y el texto de licencia.

La revisión encontró rutas de permisos y lectura que deben corregirse antes de adoptarlo. No se ha demostrado una exfiltración ni una explotación remota; los hallazgos describen comportamientos observables en el código.

## Hallazgos

### BH-01 — Configuración heredada puede conceder permiso global implícito
- Severidad: **Crítica para el modelo de consentimiento de ALPHA**.
- Evidencia: `crates/infraestructura/src/config.rs`, líneas 75–79.
- Comportamiento: si el archivo de configuración existe pero no contiene la clave `permiso`, se asigna `Permiso::todo()`, que habilita todas las fuentes de memoria definidas.
- Riesgo: una instalación antigua puede pasar a leer fuentes de memoria sin una nueva aceptación explícita bajo el modelo de consentimiento actual.
- Requisito ALPHA: migraciones siempre deniegan por defecto. El usuario debe volver a autorizar carpetas y fuentes de memoria de forma explícita y granular.

### BH-02 — Documentos extra se leen sin verificar permiso
- Severidad: **Alta**.
- Evidencia: `crates/infraestructura/src/fuente.rs`, líneas 282–327, especialmente 313–323.
- Comportamiento: el recorrido de `documentos_extra` se ejecuta independientemente del permiso, aunque el comentario de `Config` define el permiso como condición para leer datos de la persona.
- Riesgo: rutas añadidas a la configuración pueden leerse incluso cuando el permiso está ausente o revocado.
- Requisito ALPHA: todos los orígenes de datos deben pasar por una única capa de autorización, sin excepciones ocultas.

### BH-03 — Exclusión de secretos insuficiente en el indexador
- Severidad: **Alta**.
- Evidencia: `crates/infraestructura/src/fuente.rs`, líneas 388–443; `crates/cli/src/lectura.rs`, función `delicado`.
- Comportamiento: el recorrido de código respeta `.gitignore`, excluye directorios pesados y no sigue enlaces simbólicos durante el recorrido normal. Sin embargo, no existe una lista de denegación obligatoria por nombre/ruta para secretos antes de leer cada archivo. La protección de `ver_codigo` solo bloquea algunos nombres delicados y actúa después de la indexación.
- Riesgo: archivos con extensiones de código, configuraciones o credenciales embebidas pueden quedar indexados si no están correctamente ignorados.
- Requisito ALPHA: bloquear nombres y patrones sensibles antes de abrir el archivo; detectar secretos en contenido; permitir reglas adicionales por proyecto; pruebas con falsos positivos y negativos. Nunca confiar exclusivamente en `.gitignore`.

### BH-04 — Las rutas concedidas no se canonicalizan ni se acotan a raíces autorizadas
- Severidad: **Alta**.
- Evidencia: `crates/cli/src/permisos.rs`, líneas 12–24; `crates/infraestructura/src/permiso.rs`, líneas 59–75.
- Comportamiento: se normalizan separadores y se comprueba `is_dir()`, pero no se canonicaliza la ruta ni se valida que rutas derivadas permanezcan dentro de una raíz autorizada.
- Riesgo: rutas ambiguas, enlaces simbólicos o cambios posteriores de destino pueden debilitar el alcance del consentimiento.
- Requisito ALPHA: canonicalizar al conceder y al abrir, guardar identificador de raíz y comprobar contención de ruta en cada lectura; rechazar escapes, rutas relativas inesperadas y symlinks no autorizados.

### BH-05 — MCP stdio no limita el tamaño de línea entrante
- Severidad: **Media**.
- Evidencia: `crates/cli/src/mcp.rs`, líneas 293–303.
- Comportamiento: `BufRead::lines()` lee una línea completa antes de analizar JSON y no impone un máximo de bytes por mensaje.
- Riesgo: consumo excesivo de memoria por una entrada local malformada o desproporcionada.
- Requisito ALPHA: límite estricto de bytes por mensaje, validación JSON-RPC completa, validación de tipos/argumentos, límites de respuesta y pruebas de entradas truncadas y sobredimensionadas.

### BH-06 — Hooks leen stdin sin límite
- Severidad: **Media**.
- Evidencia: `crates/cli/src/hooks.rs`, líneas 60–63.
- Comportamiento: `read_to_string` consume todo stdin antes de analizar el evento.
- Riesgo: consumo innecesario de memoria y latencia en el proceso del agente.
- Requisito ALPHA: límite estricto, timeout y salida rápida; el hook nunca debe bloquear ni impedir la acción principal del agente.

### BH-07 — HUD local tiene defensas útiles, pero requiere endurecimiento y pruebas
- Severidad: **Media / pendiente de validación**.
- Evidencia: `crates/cli/src/hud/mod.rs`, líneas 186–194 y 232–275; `crates/cli/src/hud/http.rs`.
- Controles observados: escucha en loopback IPv4, valida `Host`, requiere cookie para API y valida `Origin` en POST; define CSP y límites para cabeceras/cuerpo.
- Pendientes: generador de clave basado en `RandomState` y tiempo en vez de una API CSPRNG explícita; primera línea HTTP se lee antes de aplicar el límite total de cabeceras; validar atributos `Secure`/caducidad de cookie según el modelo local, límites de conexiones y timeout de escritura/SSE; pruebas automatizadas contra DNS rebinding, CSRF, Host inválido y peticiones lentas.
- Requisito ALPHA: secreto aleatorio del sistema operativo, permisos restrictivos del archivo de sesión, límites de concurrencia/tiempo, bind loopback explícito y suite de seguridad del HUD.

### BH-08 — Lectura posterior no revalida la ruta física
- Severidad: **Media / requiere prueba dinámica**.
- Evidencia: `crates/infraestructura/src/fuente.rs`, líneas 439–443; `crates/cli/src/lectura.rs`.
- Comportamiento: la ruta se recupera del índice y luego se lee con `fs::read`; no se vuelve a comprobar que el destino real permanezca bajo una raíz autorizada.
- Riesgo: un archivo o enlace cambiado después del indexado podría alterar el destino leído.
- Requisito ALPHA: volver a canonicalizar, validar contención y revalidar clasificación sensible inmediatamente antes de cada lectura.

## Controles existentes que conviene conservar

- Separación de dominio, aplicación e infraestructura.
- SQLite con consultas parametrizadas y FTS5.
- `WalkBuilder` usa `follow_links(false)` para el recorrido de archivos de código y respeta `.gitignore`/exclusiones Git.
- `ver_codigo` bloquea varios nombres de archivo delicados.
- Revocación elimina el índice y el aprendizaje asociado, manteniendo la memoria propia de la herramienta.
- HUD limitado a loopback, validación de Host, cookie HttpOnly/SameSite, validación de Origin en POST y CSP.
- CI existente ejecuta `cargo test`, `cargo clippy -- -D warnings` y pruebas de humo en Windows, macOS y Ubuntu.

## Decisión de reutilización

| Componente | Decisión |
|---|---|
| Dominio y modelo de notas/proyectos | Reutilizar tras revisar tipos y licencia |
| SQLite/FTS5 y consultas | Reutilizar tras revisar retención, borrado y autorización |
| Extractores de símbolos | Reutilizar con límites y exclusiones reforzadas |
| MCP stdio | Adaptar y endurecer antes de conectar |
| Hooks automáticos | No activar en primera versión |
| Instalador multiagente | No ejecutar; revisar por separado antes de adoptar |
| HUD web | Mantener como módulo opcional; no exponer a LAN ni a Cloud |
| Indexador de proyectos | No habilitar hasta cerrar BH-01 a BH-04 y BH-08 |

## Puertas de salida obligatorias

1. Migración de permisos con denegación por defecto.
2. Autorización centralizada de todas las fuentes, incluidos documentos y skills configurables.
3. Canonicalización y contención de rutas al conceder y al leer.
4. Exclusión previa de secretos y clasificación sensible de archivos.
5. Límites de tamaño, tiempo y concurrencia para MCP, hooks y HTTP.
6. Pruebas automatizadas para cada hallazgo y regresiones.
7. `cargo test --workspace`, `cargo clippy --workspace --all-targets -- -D warnings`, análisis de dependencias y pruebas en Linux.
8. Revisión final de licencia, atribución y SBOM.

## Límites de esta auditoría

Esta es una auditoría estática inicial de rutas concretas, no una certificación de seguridad. No se ha compilado ni ejecutado el proyecto. No se ha auditado exhaustivamente cada extractor, migración SQLite, instalador, JavaScript del HUD o dependencia. El resultado no autoriza todavía indexar repositorios privados ni memorias reales.
