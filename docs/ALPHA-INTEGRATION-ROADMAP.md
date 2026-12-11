# JAZBELX OS Alpha — mapa maestro de integración

**Documento de coordinación:** 1.1
**Línea base técnica complementaria:** [OS Component Engineering Baseline](OS-COMPONENT-ENGINEERING-BASELINE.md)
**Rama de integración actual:** `feature/os-foundation-integration` (aislada; sin cambios a `main` ni ISO)  
**Base de referencia:** rama `main`  
**Objetivo:** convertir los componentes de Alpha en una plataforma coherente, verificable y ampliable sin acoplar el sistema operativo a un único proveedor de IA o nube.

## 1. Reglas de arquitectura

1. Alpha conserva su identidad, interfaz, memoria, permisos y experiencia. Los proyectos upstream (Jan, Debian y otros) son motores o dependencias, no la identidad del producto.
2. Cada capacidad se expone mediante una interfaz/contrato versionado. Ningún módulo accede directamente a datos internos de otro módulo si existe un servicio propietario.
3. El sistema esencial y el escritorio deben funcionar sin Internet. Las capacidades cloud y los proveedores remotos son opcionales.
4. El agente se ejecuta sin privilegios. Un Permission Broker valida alcance, usuario, contexto y aprobación antes de ejecutar acciones sensibles.
5. No se guardan claves, tokens, contraseñas ni datos personales en Git, imágenes ISO, logs o conversaciones de diagnóstico.
6. Una integración permanece desactivada hasta que su servicio exista, pase pruebas de contrato y seguridad, y tenga un procedimiento de reversión.
7. Un componente solo cambia a «implementado» cuando existe código ejecutable, pruebas reproducibles y evidencia. Documentación, accesos .desktop y scaffolds no cuentan como funcionalidad terminada.

## 2. Mapa de componentes

| Componente | Responsabilidad | Situación verificada en el repositorio | Siguiente entregable |
|---|---|---|---|
| Alpha OS Base | Debian 13, arranque, sesión, paquetes y hardware | ISO pipeline y capa inicial; CI en ejecución en la referencia actual | ISO reproducible, instalación y pruebas en hardware físico |
| Alpha Experience | Identidad, shell y experiencia adaptable compartida | Branding inicial y motor de política adaptable v1 implementado; integración del shell pendiente | Consumir tokens comunes en shell Desktop y primer objetivo Mobile real; validar reflow y estado preservado |
| ALPHA ASSISTANT UI | Chat persistente, voz, proyectos, actividad y configuración | Primera aplicación Tkinter y cliente Jan API local implementados; CI pendiente. Sin voz, memoria ni herramientas | Validar build/paquetes, probar Jan real y añadir streaming/cancelación |
| Model Router | Seleccionar motor local/remoto y administrar fallos | Contrato documentado; no implementado | Interfaz de proveedor y pruebas con backend simulado |
| Jan Engine | Motor opcional para modelos locales y API compatible | Decisión arquitectónica; no instalado ni integrado | Evaluación de versión/paquete, dependencias, huella y API en perfil opcional |
| Tool Broker | Ejecutar herramientas aisladas (archivos, terminal, navegador, Git) | Contrato conceptual; no hay broker funcional | Registro de herramientas, esquema de entrada/salida y sandbox |
| Permission Broker | Autorizar acciones por alcance y riesgo | Contrato conceptual; no hay broker funcional. ALPHA MEMORY policy no sustituye este broker | Matriz de permisos, aprobación, caducidad y auditoría |
| ALPHA MEMORY | Contexto, procedencia, índice seguro y decisiones por proyecto | Núcleo Rust de política/consentimiento, SQLite/FTS5, revocación, indexación segura inicial y extractores Rust; CI #67 aprobado. API/MCP/cliente todavía pendientes | API local autenticada, MCP validado, cliente Assistant y pruebas offline/reinicio |
| Objetivo Mobile de ALPHA OS | Port móvil del mismo producto, shell y servicios comunes | Arquitectura unificada aprobada; base móvil y adaptadores por modelo pendientes | Auditar dispositivos/boot chain y portar los contratos compartidos; no crear un segundo Alpha Core ni una app Android independiente |
| JAZBELX CLOUD Adapter | Lectura controlada de recursos Cloud Control | Scaffold Python read-only, desactivado por defecto; pruebas añadidas a CI | Ejecutar pruebas, validar contrato real y mantener feature flag apagado |
| JAZBELX CLOUD | Plano de control de proyectos, entornos, bases y auditoría | Diseño/contrato en repositorio Cloud; API e infraestructura no disponibles | Implementar API/auth/RBAC/auditoría y pruebas antes de conectar Alpha |
| Sync & Offline | Operación local y sincronización segura | Requisitos definidos; sin motor de sincronización | Cola local explícita, resolución de conflictos y política de no ejecutar acciones pendientes automáticamente |
| Security & Updates | Secretos, aislamiento, actualizaciones firmadas y recuperación | Principios documentados; implementación incompleta | Threat model, almacén de secretos, firma, rollback y pruebas de recuperación |

## 3.1 Experiencia adaptable compartida\n\nSe implementó el motor inicial `alpha-adaptive-experience.py` con contrato JSON v1 y pruebas unitarias escritas. Clasifica Handheld/Tablet/Desktop a partir de ancho lógico en dp, orientación y métodos de entrada; solo produce tokens de presentación y no modifica hardware ni permisos. La integración real con el shell sigue pendiente. Especificación: [ALPHA ADAPTIVE EXPERIENCE](ALPHA-ADAPTIVE-EXPERIENCE.md).\n\n## 3. Topología lógica

```text
                         ALPHA MOBILE
                   (pairing, status, approvals)
                              |
                     API de sesión segura
                              |
+----------------------------- ALPHA OS --------------------------------+
|                                                                        |
|  Escritorio Alpha       ALPHA ASSISTANT UI       Centro de actividad   |
|                               |                                        |
|                        Session Gateway                                |
|                               |                                        |
|                         Model Router                                  |
|                         /                                            |
|                 Jan / local     Proveedores remotos                   |
|                                                                        |
|  Project Memory <----> Context Gateway                                |
|                               |                                        |
|                         Tool Broker                                   |
|                               |                                        |
|                       Permission Broker                               |
|                               |                                        |
|           Archivos | Terminal | Navegador | Git | Apps                 |
|                                                                        |
|                  Cloud Adapter (feature flag)                          |
+-------------------------------|----------------------------------------+
                                |
                       JAZBELX CLOUD CONTROL
                 Projects | Environments | Databases
                       Audit | Identity | RBAC
```

El diagrama expresa límites y responsabilidades objetivo, no afirma que todos los servicios ya existan.

## 4. Contratos entre módulos

- **UI ↔ Session Gateway:** sesiones, mensajes, streaming, estado de conexión y eventos.
- **Session Gateway ↔ Model Router:** mensajes normalizados, selección de proveedor/modelo, cancelación, uso y errores.
- **Assistant ↔ Project Memory:** lectura/escritura del proyecto activo con aislamiento por usuario y proyecto.
- **Assistant ↔ Tool Broker:** herramientas registradas con esquemas tipados; el modelo nunca recibe acceso directo al shell.
- **Tool Broker ↔ Permission Broker:** toda operación con efectos laterales incluye acción, alcance, riesgo y recurso objetivo.
- **Desktop ↔ Mobile:** API de sesión autenticada, pairing de un solo uso, revocación y permisos separados. El móvil no recibe credenciales de Cloud ni claves de proveedores.
- **Alpha ↔ Cloud:** únicamente Cloud Control API versionada bajo `/api/v1`, a través del adaptador. No conexión directa a PostgreSQL ni acceso arbitrario a endpoints.
- **Offline ↔ Sync:** datos locales disponibles; los cambios remotos se sincronizan con idempotencia y resolución explícita. Nunca ejecutar al reconectar comandos o despliegues que quedaron pendientes sin nueva autorización.

## 5. Perfiles de hardware

### Alpha Lite
- Escritorio ligero y servicios esenciales.
- No descargar ni iniciar modelos grandes automáticamente.
- Jan/local inference es opcional y condicionado a memoria, CPU, extensiones y almacenamiento detectados.
- Puede utilizar un proveedor remoto si el usuario lo configura y hay conectividad.

### Alpha AI
- Habilita backends locales compatibles y aceleración detectada.
- Límites de memoria, temperatura y almacenamiento visibles.
- Comparte exactamente los mismos contratos, permisos e identidad que Lite.

Los requisitos mínimos y recomendados se publicarán después de pruebas reales; no se inventan cifras antes de medir.

## 6. Orden de integración y puertas de aceptación

### Etapa 0 — Base y control de cambios
- Mantener ISO build reproducible, checksum y arranque BIOS/UEFI.
- Validar overlay, paquetes y scripts antes de cada build.
- No tocar ni formatear medios físicos del usuario sin confirmación explícita.

**Puerta:** pipeline verde y artefacto identificable por commit y checksum.

### Etapa 1 — Escritorio Alpha usable
- Consolidar branding, menú, panel, aplicaciones esenciales, explorador, ajustes y bienvenida.
- Probar red, audio, resolución, suspensión, apagado y funcionamiento offline.

**Puerta:** sesión gráfica real y tareas esenciales verificadas en QEMU y hardware físico.

### Etapa 2 — Núcleo ejecutable de ALPHA ASSISTANT
- Primera UI propia y cliente HTTP local Jan API añadidos al overlay; paquete Tkinter y pruebas de cliente incluidos en el pipeline.
- Pendiente: confirmar CI, validar instalación real y conversar con un modelo Jan cargado.
- Completar Session Gateway y Model Router; añadir streaming, cancelación y selección de proveedores.
- Incorporar Jan como backend opcional después de fijar versión y verificar paquete, dependencias y consumo.
- No instalar ni descargar modelos automáticamente.

**Puerta:** conversación real, streaming, cancelación, indicador de proveedor y degradación limpia cuando el motor no está disponible.

### Etapa 3 — Seguridad y herramientas
- Construir Tool Broker y Permission Broker antes de habilitar herramientas con efectos laterales.
- Empezar por herramientas de solo lectura; luego acciones reversibles y finalmente acciones privilegiadas con aprobación.

**Puerta:** pruebas negativas que demuestren que el modelo no puede saltarse permisos ni ejecutar comandos privilegiados por sí solo.

### Etapa 4 — Memoria y ALPHA MOBILE
- ALPHA MEMORY policy core ya existe en `feature/alpha-memory-foundation`; CI #67 aprobó tests, Clippy y SQLite.
- Pendiente: API local autenticada, adaptador MCP completo, integración cliente Assistant, pruebas dinámicas de permisos y recuperación offline.
- No indexar fuentes de proyectos reales hasta cerrar auditoría dinámica y pruebas de secretos/revocación.
- Almacén local cifrado y aislamiento por proyecto.
- Pairing temporal, API autenticada, revocación y aprobaciones desde móvil.

**Puerta:** prueba de emparejamiento, revocación, pérdida de red y separación de sesiones/dispositivos.

### Etapa 5 — JAZBELX CLOUD
- Implementar Cloud Control API, identidad, RBAC, auditoría y recuperación.
- Probar el adaptador contra entorno de prueba; mantener feature flag desactivado en producción hasta aprobación.

**Puerta:** pruebas de contrato, seguridad, restauración y auditoría satisfactorias.

### Etapa 6 — Voz, sincronización y distribución
- Voz bidireccional con interrupción, indicador de micrófono y ruta local/remota explícita.
- Sincronización idempotente con conflictos visibles.
- Actualizaciones firmadas, rollback y recuperación.

**Puerta:** pruebas offline/online, voz, actualización fallida y recuperación.

## 7. Registro de estado

Cada entrega debe etiquetarse como una de estas categorías:

- **Diseñado:** existe especificación aprobada.
- **Scaffold:** existe estructura inicial, no funcionalidad completa.
- **Implementado:** existe código ejecutable.
- **Probado en CI:** pruebas automatizadas pasan.
- **Validado en hardware:** probado en equipo físico compatible.
- **Aprobado para producción:** seguridad, recuperación y aprobación humana completadas.

No se debe elevar un estado sin evidencia adjunta: commit, ejecución de CI, logs, checksum, prueba o acta de validación.

## 8. Límites de seguridad permanentes

- No exponer Jan API, Session Gateway ni servicios locales a la red sin autenticación.
- No almacenar secretos en configuración versionada.
- No permitir que el modelo decida por sí solo permisos, identidad o aprobación.
- No permitir borrados, pagos, despliegues, publicación o cambios de producción sin autorización específica.
- No sincronizar automáticamente acciones ejecutables pendientes.
- No conectar bases de datos de productos reales a JAZBELX CLOUD hasta superar las puertas de seguridad y restauración.


## 9. Actualización de ingeniería — 2026-12-05

Se añade la línea base comparativa de componentes externos y las decisiones de adopción en `docs/OS-COMPONENT-ENGINEERING-BASELINE.md`.

- LordOS: referencia para separación de capas, broker de permisos, sandbox y helpers aislados; no se copia su compositor ni se integra código sin auditoría.
- Fedora Silverblue: referencia de actualizaciones atómicas y rollback; no se instala rpm-ostree en Debian.
- NixOS: referencia de configuración declarativa y generaciones; primero se implementará un manifiesto reproducible compatible con la base actual.
- Qubes OS: referencia de aislamiento por compartimentos; aplicar aislamiento proporcional y evaluar VMs solo para cargas de riesgo alto.
- Debian 13: permanece como base inicial; no se cambia la distribución para perseguir funciones aisladas.

La rama de integración es de investigación/implementación aislada. Cualquier promoción a la rama principal, reconstrucción ISO o despliegue requiere revisión y autorización separada.
