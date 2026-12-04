# ALPHA MEMORY — arquitectura maestra e integración incremental

Estado: diseño aprobado para implementación aislada; integración en la ISO todavía bloqueada por la auditoría de seguridad.

## 1. Objetivo

ALPHA MEMORY será el servicio local-first de memoria y conocimiento de JAZBELX OS. Mantendrá contexto por proyecto y permitirá que ALPHA ASSISTANT y agentes autorizados consulten conocimiento aprobado desde una interfaz estable.

Debe funcionar sin que una computadora externa permanezca encendida, sin contratar servicios nuevos y sin modificar proyectos de producción de forma automática.

## 2. Principios no negociables

- Denegar por defecto: ninguna carpeta o memoria se lee hasta recibir autorización explícita.
- Consentimiento granular: cada carpeta, proyecto y fuente de memoria tiene permiso propio, revocable.
- Local-first y offline: las consultas y el índice funcionan sin Internet.
- Separación de datos: índice, memoria del usuario, configuración, logs y credenciales se almacenan por separado.
- Secretos fuera del índice: no se indexan tokens, claves, certificados, archivos .env, datos bancarios, credenciales ni archivos de sesión.
- Evidencia y procedencia: cada registro indica de dónde salió, cuándo se observó y si fue confirmado.
- No ejecutar código de los proyectos para indexarlos.
- No sincronizar código fuente a JAZBELX CLOUD por defecto.
- Sincronización futura solo de registros expresamente aprobados y cifrados de extremo a extremo.
- Aislamiento de cambios: rama de desarrollo, pruebas y revisión antes de tocar la ISO principal.

## 3. Modelo de conocimiento

Cada registro tendrá, como mínimo:

- `id`: identificador estable.
- `project_id`: proyecto asociado, opcional para notas globales.
- `kind`: `fact`, `confirmed_decision`, `proposal`, `pending_task`, `verified_event`, `user_preference` o `reference`.
- `status`: `active`, `superseded`, `completed`, `rejected` o `needs_verification`.
- `title` y `content`.
- `source_type`, `source_ref` y `source_commit` cuando aplique.
- `observed_at`, `recorded_at` y `updated_at`.
- `confidence` y `verification_method`.
- `approved_for_sync`: falso por defecto.
- `supersedes_id`: relación explícita para decisiones reemplazadas.

No se fusionarán automáticamente hechos contradictorios. Una decisión confirmada prevalece sobre propuestas anteriores; una propuesta nunca se presenta como un hecho. Los cambios de estado deben conservar historial.

## 4. Arquitectura lógica

```text
JAZBELX OS
  ├── ALPHA ASSISTANT (interfaz)
  │     └── ALPHA MEMORY CLIENT
  │             │
  │             ├── API local versionada
  │             └── MCP stdio adapter
  │
  ├── ALPHA MEMORY SERVICE (Rust)
  │     ├── Consent & Policy Engine
  │     ├── Project Registry
  │     ├── Safe Indexer
  │     ├── Knowledge / Decision Store
  │     ├── Search & Retrieval
  │     ├── Provenance & Audit Log
  │     └── SQLite + FTS5
  │
  └── ALPHA MOBILE / JAZBELX CLOUD (fase posterior)
        └── solo eventos y memorias aprobados; nunca acceso directo al índice local
```

El servicio será independiente de la interfaz gráfica. ALPHA ASSISTANT no tendrá acceso directo a SQLite ni a rutas arbitrarias: consultará el contrato local autenticado. MCP será un adaptador de transporte, no el lugar donde se implementan permisos.

## 5. Integración con la base BrainHUD

Repositorio de referencia: `LATINALU/BrainHUD`, versión 0.5.0, commit auditado `c51945a9b1c0a9a01b1c5edbf48d6d3cf7a8ec6d`.

Se reutilizarán de forma selectiva el dominio de notas/proyectos, consultas FTS5, extracción de símbolos y conceptos de mapa de dependencias. No se copiará el instalador ni se activarán hooks automáticos en la primera entrega.

La auditoría inicial está en `docs/audits/BRAINHUD-0.5.0-AUDIT.md`. La integración queda bloqueada hasta cerrar los hallazgos de permisos, rutas y secretos.

## 6. Contrato inicial de API

Versión: `alpha-memory.v1`.

Operaciones previstas:
- `health`: estado del servicio y versión de esquema.
- `projects.list` / `projects.get`: proyectos autorizados.
- `memory.search`: búsqueda semántica/FTS y filtros de proyecto/tipo.
- `memory.get`: recuperar registro con procedencia.
- `memory.propose`: crear propuesta; no confirma una decisión.
- `memory.confirm`: confirmar una decisión con origen y usuario aprobador.
- `memory.supersede`: sustituir una decisión preservando historial.
- `permissions.list`, `permissions.grant`, `permissions.revoke`.
- `index.status`, `index.run`, `index.cancel`.
- `audit.events`: consultar cambios de permisos, indexación y sincronización.

Las operaciones de escritura requieren autorización explícita y dejan un evento de auditoría. Ninguna herramienta podrá cambiar permisos alegando que el agente ya los conoce.

## 7. Seguridad y privacidad

- Todas las rutas se canonicalizan y se verifican contra raíces permitidas antes de abrir archivos.
- No se siguen symlinks; se detectan cambios entre indexado y lectura.
- Lista de denegación obligatoria para secretos, certificados, llaves, perfiles de navegador, sesiones, backups y archivos de entorno.
- Detector de patrones de secretos antes de persistir contenido; el contenido sensible se descarta, no solo se oculta en la interfaz.
- Límites de bytes por archivo, proyecto, solicitud, respuesta y tiempo de procesamiento.
- El servidor local escucha solo en loopback; nunca en 0.0.0.0.
- Autenticación local con secreto aleatorio criptográfico y permisos restrictivos del archivo.
- Protección CSRF, validación de Host/Origin, CSP y salida HTML segura.
- SQLite con consultas parametrizadas, transacciones, migraciones y borrado verificable.
- Revocar permiso detiene trabajos activos, elimina datos indexados de esa fuente y registra el resultado.
- Los logs nunca contienen cuerpos de prompts, secretos ni contenido completo de archivos.

El cifrado de disco se apoyará inicialmente en las capacidades de Debian (por ejemplo, cifrado de volumen configurado por el usuario). El cifrado de sincronización será un proyecto separado y no se habilitará hasta definir gestión y recuperación de claves.

## 8. Ciclo de vida de datos

1. Descubrir proyectos candidatos sin leer el contenido.
2. Mostrar rutas y metadatos mínimos al usuario.
3. Recibir aprobación explícita por raíz.
4. Canonicalizar y guardar el permiso.
5. Indexar solo archivos permitidos y no sensibles.
6. Guardar procedencia, commit y hash para detectar cambios.
7. Consultar únicamente registros autorizados.
8. Revocar: detener indexación, borrar índice derivado de esa fuente y verificar que no queden referencias.
9. Exportar/importar respaldo cifrado mediante acción explícita.

## 9. Despliegue y operación

- Desarrollo y pruebas en `feature/alpha-memory-foundation`.
- No se activa la compilación completa de ISO por cambios documentales.
- Primero se entregará un binario Linux AMD64 reproducible desde CI y un paquete instalable sin exigir Rust en el equipo final.
- El servicio será opcional en la primera ISO; no bloqueará el escritorio ni el arranque.
- Presupuesto de recursos inicial: indexación por lotes, cancelable, CPU limitada, memoria acotada y prioridad baja.
- Si el servicio falla, ALPHA ASSISTANT seguirá abriendo y funcionará sin memoria.

## 10. Estado de implementación al 2026-12-04

La rama `feature/alpha-memory-foundation` contiene el primer núcleo funcional. La ejecución CI `47284809913` pasó: 16 pruebas Rust, Clippy y 5 pruebas SQLite. El servicio todavía no está conectado a un indexador, a ALPHA ASSISTANT ni a la ISO. El lector controlado es una frontera de seguridad inicial, no una sandbox completa; el cierre de carreras de rutas y el aislamiento del proceso siguen siendo requisitos antes de datos reales.

## 11. Fases

### Fase 0 — Auditoría
- [x] Identificar estructura y licencia.
- [x] Revisar rutas de consentimiento, indexador, MCP, hooks y HUD.
- [x] Registrar hallazgos iniciales.
- [ ] Ejecutar compilación, pruebas, clippy, análisis de dependencias y pruebas dinámicas.

### Fase 1 — Núcleo seguro
- [x] Modelo inicial de datos y migración SQLite/FTS5.
- [x] Motor de permisos deny-by-default con consentimiento persistente.
- [x] Canonicalización, contención y huella de identidad de carpetas autorizadas.
- [x] Filtros iniciales de rutas/contenido sensible y límite de lectura de archivos.
- [x] Revocación transaccional: cancelar trabajos registrados y purgar registros, versiones y FTS derivados.
- [x] Lector MCP con límite de bytes por trama.
- [x] CI Linux: 16 pruebas Rust, Clippy sin advertencias y 5 pruebas SQLite.
- [ ] Endurecimiento final contra TOCTOU con primitivas OS específicas (openat2 en Linux), pruebas de estrés y fuzzing.
- [ ] Conectar el motor de permisos con un indexador real; aún no se indexan proyectos.

### Fase 2 — Servicio y adaptadores
- [ ] API local versionada y autenticada.
- [ ] Adaptador MCP con límites estrictos.
- [ ] Cliente de ALPHA ASSISTANT.
- [ ] Pruebas offline y recuperación tras reinicio.

### Fase 3 — Contexto operativo
- [ ] Registro de decisiones confirmadas, propuestas y tareas.
- [ ] Historial por proyecto.
- [ ] Detección de commits, pruebas, despliegues y errores desde fuentes autorizadas.
- [ ] Alertas y resúmenes para ALPHA Mobile.

### Fase 4 — Integración con el sistema
- [ ] Paquete Debian y servicio systemd opcional.
- [ ] HUD ALPHA opcional.
- [ ] Pruebas en VM BIOS/UEFI y hardware.
- [ ] Incluir en ISO solo tras superar todas las puertas de calidad.

### Fase 5 — Sincronización opcional
- [ ] Diseño de cifrado de extremo a extremo y gestión de claves.
- [ ] Aprobación por registro.
- [ ] Sincronización incremental y conflicto explícito.
- [ ] Sin sincronización de repositorios ni secretos.

## 12. Criterios de aceptación

ALPHA MEMORY no se considera listo hasta que:
- Ninguna fuente personal se lea antes de consentimiento explícito.
- Todas las rutas permanezcan dentro de raíces autorizadas.
- Ningún secreto de las pruebas se almacene en SQLite/FTS.
- Revocación detenga trabajos y elimine los datos derivados.
- MCP y API rechacen mensajes excesivos o inválidos.
- El servicio funcione offline y se recupere de reinicios.
- Las pruebas automáticas pasen en Linux.
- ALPHA ASSISTANT siga funcionando cuando el servicio esté apagado.
- La integración no modifique ni ejecute acciones en producción.
