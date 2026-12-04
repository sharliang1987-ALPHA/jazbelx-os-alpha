# Permission Broker — contrato operativo v1 (borrador)

**Estado:** política y contrato; broker ejecutable no implementado.  
**Principio:** ALPHA ASSISTANT puede proponer y preparar acciones, pero no concede permisos ni se aprueba a sí mismo.

## 1. Modelo de autorización

Cada operación con efectos laterales debe convertirse en una solicitud tipada con:
- actor humano y actor técnico (agente/herramienta);
- dispositivo y sesión de origen;
- acción exacta y versión/revisión de la solicitud;
- recurso objetivo, proyecto y entorno;
- alcance solicitado y duración;
- clasificación de riesgo;
- resumen comprensible, consecuencias y plan de reversión cuando exista;
- idempotency key y correlation_id.

El Broker verifica identidad, propiedad del recurso, scopes, política, estado, límites y aprobación. La autorización se vuelve a comprobar inmediatamente antes de ejecutar; una aprobación antigua no es un permiso permanente.

## 2. Niveles de riesgo y política mínima

| Riesgo | Ejemplos | Política |
|---|---|---|
| Bajo | Lecturas autorizadas, consultar estado, listar proyectos | Puede permitirse dentro de scopes explícitos; registrar acceso |
| Medio | Crear borrador, modificar configuración local reversible, abrir PR | Confirmación según política y alcance; mostrar diff/impacto |
| Alto | Cambios remotos, modificar datos, exportar datos, cambiar permisos, publicar | Aprobación humana explícita, ligada a recurso y revisión |
| Crítico | Desplegar a producción, borrar datos/recursos, pagos, rotar secretos, flashear firmware, operaciones irreversibles | Aprobación humana reforzada y reciente; mostrar entorno, objetivo, consecuencias y rollback; aplicar controles adicionales |

La clasificación efectiva es la más alta entre acción, recurso y entorno. Una acción en producción no puede degradarse a riesgo bajo por cómo la nombre una herramienta.

## 3. Invariantes

1. El modelo/agente nunca crea, aprueba ni firma su propia aprobación.
2. La decisión debe proceder de una sesión humana autenticada con scope `approvals:decide`.
3. El usuario ve acción, recurso exacto, entorno, diff o parámetros, riesgo, consecuencias y caducidad antes de decidir.
4. La aprobación se liga a `request_revision`; cualquier cambio en acción, parámetros, recurso, entorno o plan invalida la aprobación y requiere una nueva.
5. Aprobar significa autorizar la ejecución de esa revisión, no afirmar que ya se ejecutó.
6. Rechazar, cancelar o expirar impide la ejecución.
7. La ejecución vuelve a validar permisos, estado del recurso, revisión y ventana temporal.
8. Ninguna acción pendiente offline se ejecuta automáticamente al recuperar conexión.
9. Una aprobación no concede scopes permanentes ni autoriza operaciones futuras similares.
10. Las acciones críticas requieren doble control cuando la política del proyecto lo establezca; el mismo actor no puede satisfacer dos aprobaciones.

## 4. Estados y transiciones

- `draft → pending`: solicitud completa y validada.
- `pending → approved | rejected | expired | cancelled`: decisión humana, caducidad o cancelación.
- `approved → running`: ejecución inicia tras revalidación.
- `running → succeeded | failed | cancelled`: resultado de ejecución.
- Estados terminales no se reabren; una nueva ejecución crea una nueva solicitud.

El registro debe separar `decision_actor`, `decided_at`, `execution_actor`, `started_at`, `completed_at` y resultado. La API v1 actual modela parte del ciclo, pero requiere ampliar el esquema para conservar estos campos.

## 5. Caducidad, idempotencia y concurrencia

- Solicitudes normales: caducidad máxima inicial de 15 minutos; operaciones críticas: 5 minutos. La política puede acortar estos plazos.
- Toda creación y decisión usa Idempotency-Key.
- El Broker realiza compare-and-swap sobre estado y request_revision para evitar doble aprobación o doble ejecución.
- Una misma clave con contenido distinto devuelve conflicto.
- Reintentos de ejecución solo se permiten si el ejecutor demuestra idempotencia o si se confirma que la operación anterior no produjo efectos.
- Si el recurso cambió desde la revisión aprobada, detener y solicitar aprobación nueva.

## 6. Auditoría

Guardar de forma inmutable: solicitud original, revisión/hash, decisión, actor humano, dispositivo/sesión, política aplicada, verificaciones, herramienta/ejecutor, timestamps, resultado y correlation_id. No almacenar secretos en el registro. Las modificaciones de auditoría deben estar restringidas y ser detectables.

## 7. UX de aprobación

La pantalla debe mostrar:
- verbo y acción concreta;
- recurso y proyecto exactos;
- entorno (local/desarrollo/staging/producción);
- cambios/parámetros completos o diff;
- nivel de riesgo y motivo;
- consecuencias y reversión;
- quién solicita y desde qué dispositivo;
- tiempo restante y revisión que se está aprobando.

No usar botones ambiguos como “Continuar” para acciones críticas. La decisión debe ser inequívoca: Aprobar o Rechazar.

## 8. Criterios de aceptación

- Un agente no puede aprobar su propia solicitud ni simular identidad humana.
- Alterar un parámetro después de aprobar invalida la decisión.
- Un usuario sin scope o sin acceso al recurso no puede decidir.
- Doble envío concurrente no causa doble ejecución.
- Caducidad, revocación de sesión y cambio del recurso bloquean ejecución.
- Toda acción crítica genera auditoría completa.
- La cola offline no ejecuta acciones al reconectar.
- Las pruebas negativas cubren bypass de UI, API directa y llamadas de herramienta.

## 9. Trabajo pendiente

Implementar motor de políticas, persistencia transaccional, endpoint de decisión robusto, integración con Tool Broker, auditoría inmutable, UI de aprobación y pruebas de abuso. La documentación no habilita acciones.
