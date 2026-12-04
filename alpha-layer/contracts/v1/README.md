# ALPHA PLATFORM CONTRACTS v1

**Estado:** borrador normativo para revisión; no implementado en servicios.  
**Compatibilidad:** Desktop Debian/AMD64 y Mobile AOSP/ARM64.  
**Fuente de verdad:** este directorio. El contrato previo `../assistant-platform.md` queda como resumen de alto nivel.

## Propósito

Definir un lenguaje interoperable para identidad de dispositivo, estado/capacidades, proyectos, conversaciones, mensajes, eventos y aprobaciones. Las implementaciones de cada sistema operativo pueden ser diferentes; sus datos y semántica deben ser compatibles.

## Archivos

- `openapi.yaml`: API HTTP v1 y modelos de transporte.
- `schemas/platform-v1.schema.json`: esquemas JSON Schema Draft 2020-12 para objetos persistibles/intercambiables.

## Reglas normativas

1. Todos los identificadores son UUID en formato string, salvo `schema_version` y valores de enumeraciones.
2. Timestamps se expresan como RFC 3339 UTC.
3. Los campos desconocidos deben ignorarse cuando no afecten seguridad; los campos requeridos no pueden omitirse.
4. Un cliente no puede elevar permisos enviando roles, claims o scopes en el body. La identidad y autorización se resuelven en el servidor.
5. Cada mensaje de creación con efectos persistentes debe incluir `Idempotency-Key`; el servidor conserva la clave dentro del ámbito del usuario y endpoint.
6. El servidor es autoridad para estados, propiedad, permisos, decisiones y auditoría.
7. La desconexión no convierte una acción pendiente en autorizada. Al reconectar, las acciones sensibles requieren nueva aprobación.
8. La API no transporta claves de proveedores, secretos de Cloud ni credenciales de infraestructura a clientes móviles.
9. Las conversaciones y proyectos solo se devuelven si el usuario autenticado tiene acceso vigente.
10. Las capacidades anunciadas por un dispositivo son informativas; nunca constituyen autorización para una operación.

## Convenciones de seguridad

- TLS obligatorio para cualquier transporte fuera del loopback.
- Access tokens de corta duración; refresh tokens almacenados únicamente en almacén seguro del sistema.
- Emparejamiento con código aleatorio de un solo uso, expiración y límite de intentos.
- El código de emparejamiento no es una contraseña ni debe escribirse en logs.
- Las decisiones de aprobación deben incluir la versión/revisión de la solicitud que se aprobó; si cambió, rechazar y solicitar nueva aprobación.
- El cliente muestra claramente actor, acción, recurso, entorno y consecuencias antes de aprobar.
- Los errores no revelan tokens, secretos, rutas privadas ni contenido de otros proyectos.

## Modelo de estado

- `draft`: propuesta aún no enviada.
- `pending`: recibida y esperando proceso o aprobación.
- `approved` / `rejected`: decisión humana registrada.
- `running`: ejecución iniciada por servicio autorizado.
- `succeeded` / `failed` / `cancelled` / `expired`: resultado terminal.

Una aprobación no implica que la ejecución haya ocurrido. El cliente debe mostrar por separado decisión y resultado.

## Compatibilidad

Cambios aditivos opcionales pueden publicarse dentro de v1. Cambios que alteren significado, obligatoriedad o autorización requieren nueva versión mayor (/v2). Los clientes deben rechazar versiones mayores no soportadas y no degradar silenciosamente controles de seguridad.

## Estado de implementación

Este paquete especifica el contrato. No crea por sí mismo Session Gateway, autenticación, almacenamiento, sincronización, Project Memory ni Permission Broker. Cada implementación debe aportar pruebas de contrato y seguridad antes de declararse funcional.
