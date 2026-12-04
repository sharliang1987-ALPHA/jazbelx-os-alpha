# Session Gateway — contrato operativo v1 (borrador)

**Estado:** especificación; no implementado ni desplegado.  
**Ámbito:** sesiones entre ALPHA OS Desktop, ALPHA OS Mobile y servicios de plataforma.

## 1. Autoridad y límites

- El Gateway es la única frontera de sesión para clientes Alpha; las UIs no se conectan directamente a proveedores de modelos, JAZBELX CLOUD ni bases de datos.
- La identidad se valida en el servidor. El cliente nunca declara por sí mismo su usuario, roles o permisos efectivos.
- Cada sesión queda vinculada a usuario, dispositivo, plataforma, versión de cliente y conjunto de scopes.
- Los permisos del usuario y del dispositivo se intersectan; un dispositivo no puede elevar los permisos de su propietario.
- Los tokens de proveedor, credenciales Cloud, claves API y secretos de infraestructura nunca se entregan al cliente móvil.

## 2. Ciclo de emparejamiento

1. Un usuario autenticado desde un dispositivo ya confiable solicita un código de emparejamiento.
2. El código se genera criptográficamente, tiene al menos 128 bits de entropía efectiva, vence en un máximo de 5 minutos y se consume una sola vez.
3. El servidor limita intentos por código, cuenta, dispositivo y origen; aplica enfriamiento progresivo y registra los intentos sin registrar el código.
4. El nuevo dispositivo presenta código y metadatos mínimos. El servidor verifica que el código fue emitido por la identidad que se pretende vincular y que no fue revocado, vencido o consumido.
5. El usuario confirma el nuevo dispositivo desde una sesión confiable. El emparejamiento no puede aprobarse desde el propio dispositivo pendiente.
6. El servidor emite una sesión limitada al dispositivo. El cliente guarda el refresh token únicamente en almacenamiento seguro del sistema operativo.

OpenAPI define endpoints separados para emitir el código, intercambiarlo por un registro pendiente y confirmar desde otro dispositivo confiable. El prototipo de persistencia implementa el estado pendiente y la confirmación, pero todavía no existe servicio HTTP ni identidad autenticada que los invoque.

## 3. Tokens y renovación

- Access token: duración objetivo de 10 minutos; firmado por el servidor, audiencia específica, sujeto, device_id, session_id, scopes y expiración.
- Refresh token: opaco, aleatorio, rotatorio y almacenado como hash en servidor. Uso exitoso invalida el token anterior y emite uno nuevo.
- Reutilizar un refresh token ya rotado revoca la familia de tokens y genera alerta de seguridad.
- La renovación exige sesión y dispositivo activos. No amplía scopes ni cambia roles.
- Cerrar sesión revoca la sesión actual; revocar dispositivo invalida todas sus sesiones y refresh tokens.
- Los clientes deben borrar tokens locales al cerrar sesión, detectar revocación y no reintentar indefinidamente con credenciales inválidas.

Los tiempos son valores iniciales propuestos; deben confirmarse en threat model y pruebas antes de producción.

## 4. Sesiones y controles

- Aplicar TLS moderno y validación estricta de certificado. No aceptar HTTP en redes externas.
- Validar issuer, audience, firma, expiración, not-before, session_id y estado de revocación.
- Limitar frecuencia por usuario, dispositivo, IP/origen y endpoint; devolver 429 con Retry-After.
- No incluir tokens en URL, telemetría, crash reports, logs ni eventos.
- Exigir reautenticación reciente para cambiar factores de identidad, revocar otros dispositivos o modificar permisos.
- SSE debe validar la sesión al abrir y limitar duración/reconexión; los eventos se filtran por permisos en servidor.
- Los cursores de eventos son opacos y no sustituyen autorización.

## 5. Scopes iniciales

Scopes orientativos, sujetos a autorización del usuario y política del servidor:
- `device:read`
- `projects:read`
- `conversations:read`
- `conversations:write`
- `events:read`
- `approvals:read`
- `approvals:decide`
- `devices:revoke`

No crear scopes genéricos como `admin:all` para clientes móviles. Los scopes no sustituyen verificaciones por recurso/proyecto.

## 6. Auditoría y privacidad

Registrar actor, device_id, session_id, acción, resultado, timestamp, correlation_id y motivo de revocación. Nunca registrar secretos, tokens completos, códigos de emparejamiento ni contenido privado innecesario. Definir retención y acceso a auditoría antes de producción.

## 7. Criterios de aceptación

- Código vencido, reutilizado, adivinado o revocado no empareja.
- Un dispositivo pendiente no puede confirmarse a sí mismo.
- Rotación y reutilización de refresh token se comportan como se especifica.
- Revocar dispositivo invalida inmediatamente sus sesiones.
- Un token de otro usuario, audiencia o dispositivo no autoriza la petición.
- Un cliente móvil no recibe credenciales Cloud/proveedor.
- Límites de frecuencia y registros de auditoría se prueban automáticamente.

## 8. Trabajo pendiente

Definir endpoints de emisión/confirmación de código, renovación, cierre de sesión y revocación; implementar almacén de sesiones, firma/rotación de tokens, rate limiting, auditoría y pruebas de seguridad. Este documento no representa una implementación.


## Ciclo de vida del emparejamiento pendiente

- Al consumir un código válido, el dispositivo queda en estado `pending` durante un máximo de 10 minutos.
- La confirmación debe proceder de otro dispositivo activo del mismo usuario; la confirmación posterior a la caducidad se rechaza y revoca el pendiente.
- El usuario puede cancelar el pendiente desde una sesión confiable con scope `devices:cancel-pairing`; la cancelación no emite credenciales.
- Un proceso interno puede ejecutar la limpieza de pendientes expirados de forma repetible. La limpieza no crea sesiones ni refresh tokens.
- La consulta/cancelación de un dispositivo ajeno no debe revelar su existencia.
- La persistencia SQLite actual es un prototipo local: la limpieza requiere un scheduler del servicio cuando exista, y aún no hay endpoint HTTP ejecutable.


## Verificador criptográfico inicial (prototipo)

Se añadió un verificador HS256 estricto basado en la biblioteca estándar de Python. Valida firma HMAC-SHA256 con comparación constante, algoritmo permitido, encabezados admitidos, issuer, audience, expiración, not-before, sujeto, sesión, dispositivo y scopes. La clave debe tener al menos 32 bytes y se inyecta desde el entorno del servicio; nunca debe incluirse en clientes ni repositorio.

**Límites:** esta pieza verifica tokens, pero no los emite, no gestiona rotación de claves ni reemplaza un proveedor de identidad. HS256 exige proteger la clave compartida exclusivamente en el servidor. La elección final de algoritmo, gestión de claves y emisor debe revisarse en el threat model de ALPHA/JAZBELX CLOUD antes de habilitar HTTP o producción. Las pruebas usan claves ficticias y no demuestran despliegue seguro.
