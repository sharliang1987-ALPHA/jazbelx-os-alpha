# Session Gateway — persistencia y pruebas de seguridad v1

**Estado:** diseño técnico; no hay migraciones ni servicio desplegado.  
**Objetivo:** fijar requisitos verificables para implementar el Gateway sin acoplar el contrato a un proveedor de base de datos.

## 1. Entidades persistentes

### users
Identidad canónica administrada por el proveedor de identidad. El Gateway conserva solo el identificador externo estable y metadatos mínimos necesarios. No duplica contraseñas ni factores de autenticación.

### devices
- `id` UUID, clave primaria.
- `user_id` referencia a identidad propietaria.
- `platform`, `os_version`, `app_version`, `display_name`.
- `status`: pending, active, revoked.
- `paired_at`, `last_seen_at`, `revoked_at`, `revocation_reason`.
- Restricción: un device_id no puede cambiar de propietario mediante una actualización ordinaria.

### pairing_codes
- `id` UUID; `code_hash` único; `owner_user_id`; `target_platform`.
- `created_by_device_id`; `expires_at`; `attempt_count`; `max_attempts`.
- `consumed_at`; `cancelled_at`; `created_at`.
- Guardar solo hash del código; nunca texto plano.
- Consumo atómico: comprobar propietario/expiración/intentos/no consumido y marcar consumido dentro de una transacción.
- Índice por hash y expiración; limpieza periódica de registros vencidos respetando retención de auditoría.

### sessions
- `id` UUID; `user_id`; `device_id`; `status`; `scopes`.
- `created_at`; `last_seen_at`; `expires_at`; `revoked_at`.
- `token_family_id` UUID para vincular rotaciones.
- Restricción referencial: device_id debe pertenecer al mismo user_id.
- No almacenar access tokens en claro.

### refresh_tokens
- `id` UUID; `session_id`; `family_id`; `token_hash` único.
- `issued_at`; `expires_at`; `consumed_at`; `revoked_at`; `replaced_by_id`.
- Guardar hash de token aleatorio de alta entropía, con pepper fuera de la base de datos cuando la infraestructura lo permita.
- Rotación con bloqueo/compare-and-swap transaccional. Una segunda presentación del token consumido revoca la familia completa y genera evento de seguridad.

### audit_events
- `id` UUID; `occurred_at`; `actor_user_id`; `device_id`; `session_id`.
- `event_type`; `result`; `correlation_id`; `metadata_redacted`.
- Append-only para el rol de aplicación; las correcciones se registran como nuevos eventos.
- Prohibido guardar códigos, tokens, secretos, contraseñas o payloads privados completos.

## 2. Invariantes transaccionales

1. Emparejamiento: el código se consume una sola vez; creación/activación del dispositivo y sesión se confirman juntas o ninguna se confirma.
2. Código: generar al menos 128 bits de entropía efectiva; almacenar hash con comparación constante cuando aplique; limitar intentos por código, cuenta, dispositivo y origen.
3. Renovación: un refresh token solo puede consumirse una vez. La rotación del anterior, emisión del siguiente y actualización de sesión son una transacción.
4. Reutilización: si se presenta un token consumido, revocar todas las sesiones/tokens de la familia, registrar alerta y requerir nuevo emparejamiento/autenticación.
5. Revocación de dispositivo: revocar dispositivo, sesiones y refresh tokens asociados en una operación transaccional; invalidar access tokens mediante consulta de estado o mecanismo de revocación con latencia acotada.
6. Idempotencia: persistir hash de la petición, actor, endpoint, resultado y expiración de la clave; misma clave y mismo contenido devuelve el mismo resultado; mismo key con contenido diferente devuelve 409.
7. Ningún dato enviado por cliente define user_id, roles, scopes efectivos ni estado de aprobación.

## 3. Índices y unicidad mínimos

- `devices(user_id, status)`.
- `pairing_codes(code_hash UNIQUE)`, `pairing_codes(expires_at)`.
- `sessions(device_id, status)`, `sessions(user_id, status)`.
- `refresh_tokens(token_hash UNIQUE)`, `refresh_tokens(family_id)`.
- `audit_events(occurred_at)`, `audit_events(correlation_id)`.
- Tabla de idempotencia con unicidad compuesta por actor + endpoint + key.

Los nombres son lógicos; el adaptador de persistencia puede mapearlos a tablas equivalentes.

## 4. Pruebas automatizadas obligatorias

### Emparejamiento
- Código válido y emitido por usuario propietario: éxito una vez.
- Código vencido, cancelado, consumido, desconocido o con intentos agotados: rechazo.
- Dispositivo pendiente no puede confirmar su propio emparejamiento.
- Código de usuario A no vincula dispositivo bajo usuario B.
- Dos solicitudes concurrentes con el mismo código producen como máximo una sesión.

### Sesión y refresh
- Token expirado, revocado, firma inválida, issuer/audience incorrectos: rechazo.
- Token de dispositivo A no autoriza dispositivo B.
- Rotación exitosa invalida token anterior.
- Reutilización concurrente/ posterior del token anterior revoca familia.
- Refresh token no puede ampliar scopes ni cambiar propietario.

### Revocación
- Cerrar sesión invalida refresh token de esa sesión.
- Revocar dispositivo invalida todas sus sesiones.
- Un dispositivo revocado no puede renovar sesión ni abrir SSE.
- Revocación de otro usuario o sin scope devices:revoke devuelve 403/404 según política anti-enumeración.

### Abuso y observabilidad
- Rate limit retorna 429 y Retry-After.
- Ningún log contiene token, código ni secreto de prueba.
- Los eventos de auditoría contienen actor, dispositivo, resultado y correlation_id.
- Idempotency-Key repetida no duplica emparejamiento, rotación o revocación.

## 5. Criterios de salida antes de producción

- Migraciones revisadas y probadas en base vacía y actualización.
- Pruebas concurrentes y de abuso aprobadas.
- Revisión de threat model, retención, backups y recuperación.
- Gestión de claves/pepper y rotación documentadas.
- Revocación comprobada con latencia máxima definida.
- Ninguna credencial de Cloud/proveedor disponible en cliente móvil.
- Pruebas de integración ejecutadas contra implementación real; mocks no cuentan como validación de producción.

## 6. Decisiones aún abiertas

- Motor de persistencia y adaptador definitivo.
- Proveedor de identidad y estrategia de MFA/reautenticación.
- Firma de access tokens y gestión/rotación de claves.
- Retención exacta de auditoría y pairing records.
- Mecanismo de revocación inmediata de access tokens.
- Política de múltiples dispositivos y límites por usuario.

No seleccionar estas decisiones por conveniencia de implementación: deben alinearse con JAZBELX CLOUD cuando su arquitectura de identidad y persistencia esté lista. Hasta entonces, este contrato no habilita sesiones reales.
