# Alpha Cloud Adapter — implementación inicial

**Estado:** scaffold local incorporable al ISO; no conectado ni probado contra Cloud.
**Feature flag:** `/etc/alpha/cloud.conf` → `enabled = false`.

## Qué queda preparado
- Un único punto de integración en `/usr/lib/alpha/cloud_adapter.py`; la UI y ALPHA ASSISTANT no deben llamar Cloud directamente.
- Cliente HTTP de biblioteca estándar, TLS verificado, timeout corto y límite de respuesta.
- Allowlist cerrada de consultas GET previstas para Cloud Control API v1.
- Configuración local sin endpoint real, tokens ni secretos.
- Diagnóstico offline `python3 /usr/lib/alpha/cloud_adapter.py status`.
- Pruebas locales que verifican estado desactivado, rechazo de HTTP, rechazo de credenciales embebidas y bloqueo de rutas no autorizadas.

## Límites de seguridad
- No hay escritura, aprovisionamiento, borrado, ejecución remota ni acceso directo a bases de datos.
- No se almacenan ni solicitan tokens. La futura autenticación deberá integrarse con un almacén de credenciales del sistema y el Permission Broker.
- No hay reintentos en segundo plano ni cola de mutaciones offline.
- La desconexión de Cloud no afecta al escritorio ni a las funciones locales de Alpha.
- No conectar proyectos ni bases existentes en esta fase.

## Criterios para activar en el futuro
1. Cloud Control API desplegada y contrato OpenAPI/versionado disponible.
2. Identidad, RBAC, aislamiento por organización y auditoría probados.
3. Credenciales de servicio/dispositivo con mínimo privilegio, rotación y revocación.
4. Permission Broker integrado y pruebas de aprobación/rechazo.
5. Pruebas de contrato, TLS, timeout, respuestas inválidas y pérdida de conectividad.
6. Aprobación explícita antes de configurar un endpoint real.

Este scaffold es infraestructura de cliente; no significa que JAZBELX CLOUD ya esté disponible.
