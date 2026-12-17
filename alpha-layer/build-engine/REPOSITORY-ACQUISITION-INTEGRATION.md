# Integración de REPOSITORY ACQUISITION en ALPHA OS

Estado: diseño de adaptación — no integrado ni ejecutable todavía.

## Objetivo

Aprovechar el núcleo REPOSITORY ACQUISITION del checkpoint JAZBELX BUILD ENGINE 1.1.0-dev dentro de ALPHA OS, sin importar su despliegue Docker, su motor de builds ni sus servicios paralelos.

La integración será un subsistema de ALPHA OS, no un servicio autónomo.

## Límites arquitectónicos obligatorios

- Repositorio de destino: `sharliang1987-ALPHA/jazbelx-os-alpha`, rama `main`.
- Sistema objetivo: Debian 13 Trixie AMD64.
- Sin Docker, Docker Compose ni dependencia de contenedores.
- No crear un segundo motor de aislamiento. Toda operación que ejecute procesos potencialmente hostiles deberá pasar por el runtime nativo compartido de ALPHA OS.
- La adquisición de código fuente no ejecuta el código adquirido.
- No permitir fallback de ejecución en el host.
- No incorporar secretos, tokens, credenciales ni datos privados del checkpoint.
- Mantener el checkpoint original intacto como referencia de auditoría.
- No declarar integración funcional hasta disponer de pruebas reproducibles en el entorno objetivo.

## Inventario de reutilización

| Componente de origen | Decisión | Adaptación requerida |
|---|---|---|
| `acquisition.py` | Reutilizar por partes | Separar lógica de adquisición del acceso directo a DB, Config, Jobs y credenciales. |
| `gitops.py` | Reutilizar por partes | Mantener operaciones Git e integridad; revisar cada invocación de proceso, límites y entorno. |
| `gitbin.py` | Reutilizar concepto | Resolver Git mediante configuración explícita y ejecutable verificado; no alterar PATH global. |
| `acq_security.py` | Reutilizar y endurecer | Conservar canonicalización, allowlist y protección SSRF; revalidar DNS y destinos en cada conexión/redirección. |
| `importer.py` | Reutilizar por partes | Separar snapshots/ref inspection de publicación remota; publicación exige autorización explícita. |
| `backup.py` | Adaptar | Integrar con el sistema de respaldo/recuperación de ALPHA, evitando una segunda política de backup. |
| `vault.py` | No copiar directamente | Delegar secretos al almacén seguro de ALPHA. Si no existe, deshabilitar credenciales privadas; nunca inventar cifrado propio. |
| `db.py` | No importar como servicio | Diseñar migración/adaptador hacia el almacenamiento oficial de ALPHA. |
| `config.py` | No importar como servicio | Usar configuración central de ALPHA y perfiles explícitos. |
| `jobs.py` | No duplicar | Integrar trabajos en el planificador/cola oficial de ALPHA cuando esté disponible. |
| `sandbox.py` | Rechazar como runtime | Sustituir por el runtime nativo compartido. No usar su aislamiento parcial como garantía. |
| `analysis.py` | No reutilizar implementación | El archivo es un marcador; diseñar el analizador de ALPHA por separado. |
| Flask/Waitress/Docker/Compose | No importar | No son dependencias del subsistema nativo de adquisición. |

## Capacidades que se deben conservar

1. Adquisición Git con ejecutable explícito.
2. Captura de referencias y commits.
3. Verificación de integridad Git.
4. Límites de tamaño y tiempo durante descarga.
5. Cuarentena y promoción versionada e inmutable.
6. Detección y estado explícito de Git LFS incompleto.
7. Detección y adquisición controlada de submódulos.
8. Respaldo, verificación y restauración.
9. Revisión de actualizaciones antes de promover una nueva versión.
10. Registro de procedencia y evidencias.

## Contrato objetivo de ALPHA

La capa de adquisición expondrá operaciones de dominio sin acoplarse a la base de datos ni al planificador:

- `validate_source(source) -> SourceDescriptor`
- `inspect_remote(source, policy) -> RemoteSnapshot`
- `acquire(source, destination, limits, policy) -> AcquisitionResult`
- `verify(repository) -> IntegrityReport`
- `inspect_submodules(repository) -> SubmoduleReport`
- `inspect_lfs(repository) -> LfsReport`
- `promote(staging, immutable_store, provenance) -> VersionRecord`
- `prepare_update(current, candidate) -> UpdateDiff`
- `restore(version, destination) -> RestoreReport`

Los tipos son contratos conceptuales; no se han implementado todavía.

### Reglas de seguridad del contrato

- Rechazar por defecto esquemas, hosts, puertos y destinos no permitidos.
- Bloquear SSRF, loopback, link-local, redes privadas no autorizadas y cambios de destino por DNS o redirecciones.
- No incluir tokens en URLs, logs, errores ni metadatos.
- No ejecutar hooks, filtros ni código del repositorio adquirido.
- Tratar LFS y submódulos como contenido externo independiente, sujeto a la misma política.
- Si falta contenido LFS, hay submódulos no adquiridos o el escaneo está truncado, informar estado incompleto; nunca declarar adquisición completa.
- Aplicar límites de CPU, memoria, procesos, disco y tiempo mediante mecanismos del sistema; si no están disponibles, fallar de forma segura.
- Separar staging temporal del almacén versionado.
- Verificar hashes y referencias antes de promover.
- No sobrescribir versiones previas.
- Toda publicación remota requiere autorización explícita y una operación distinta de adquirir.

## Dependencias y servicios

La adquisición Git básica debe poder funcionar con Python estándar y el Git del sistema previamente identificado y verificado.

Capacidades opcionales:
- Git LFS: solo si el binario está disponible y validado; ausencia o fallo produce estado incompleto cuando el repositorio lo requiere.
- Credenciales privadas: solo cuando ALPHA disponga de un almacén de secretos aprobado. Hasta entonces, adquisición pública únicamente.
- Persistencia: adaptador del almacenamiento oficial de ALPHA; no crear una base paralela por conveniencia.
- Trabajos largos: planificador oficial de ALPHA; no mantener un worker independiente.

## Fases de implementación

### A — extracción limpia
Separar las funciones puras de validación, snapshots, referencias, integridad, LFS y submódulos. Eliminar dependencias implícitas del paquete original. No ejecutar código adquirido.

### B — adaptadores ALPHA
Conectar almacenamiento, configuración, auditoría, secretos y planificación oficiales. No duplicar servicios.

### C — seguridad operativa
Conectar límites de proceso y supervisión al runtime nativo compartido. La adquisición de red tendrá una política explícita y separada de la ejecución de builds.

### D — validación
Pruebas con repositorios locales controlados y fixtures: integridad, referencias, límites, interrupción, recuperación, symlinks, URLs maliciosas, LFS ausente/corrupto, submódulos y promoción inmutable.

### E — integración
Conectar el subsistema con ALPHA AGENT y BUILD ENGINE mediante contratos versionados. Solo después evaluar su inclusión en la ISO.

## Criterios de aceptación

- No Docker ni dependencias de contenedores.
- No motor de aislamiento duplicado.
- No ejecución de código adquirido.
- No secretos en claro ni credenciales privadas sin almacén aprobado.
- Adquisiciones reproducibles con hashes y procedencia.
- Estados completos/incompletos inequívocos.
- Recuperación segura tras interrupciones.
- Pruebas negativas y positivas reproducibles.
- Integración con los servicios oficiales de ALPHA demostrada.

## Estado actual

- Checkpoint A inspeccionado estáticamente.
- No se ha copiado código del checkpoint al sistema.
- No se han ejecutado sus pruebas ni su instalador.
- No se ha integrado adquisición en ALPHA OS.
- No se ha validado el aislamiento del checkpoint.
- El BUILD ENGINE de ALPHA continúa bloqueando ejecución hasta disponer del runtime nativo verificado.
