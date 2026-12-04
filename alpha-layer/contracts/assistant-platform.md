# ALPHA ASSISTANT — contrato de plataforma

## Objetivo
Experiencia propia persistente de ALPHA ASSISTANT integrada en ALPHA OS Desktop y ALPHA OS Mobile. En ambas plataformas debe seguir funcionando la interfaz y el historial local aunque el proveedor de IA esté desconectado; debe indicar el estado de conectividad y del modelo.

## Componentes
- UI de escritorio: chat, voz, historial, proyectos, ajustes y panel de actividad.
- Session Gateway: sesión autenticada, streaming de eventos y sincronización de conversaciones.
- Model Router: backend local compatible OpenAI (Jan/llama.cpp) o proveedor remoto opt-in.
- Project Memory: almacenamiento local cifrado y sincronización selectiva; no compartir secretos por defecto.
- Tool Broker: adaptadores de archivos, terminal, navegador, Git y aplicaciones.
- Permission Broker: permisos por herramienta y alcance; confirmación obligatoria para acciones destructivas, privilegiadas, publicación y despliegue.

## API común Desktop / ALPHA OS Mobile (v1)

La especificación normativa, OpenAPI y JSON Schemas se mantienen en [ALPHA PLATFORM CONTRACTS v1](v1/README.md). Este contrato de plataforma está en borrador y aún no corresponde a un servicio implementado.

Estas rutas son contratos de servicios del sistema para las dos plataformas nativas; no definen una aplicación Android complementaria.
- GET /v1/device/status — estado de dispositivo, conectividad y capacidades autorizadas.
- GET /v1/projects — proyectos visibles para el usuario.
- GET /v1/conversations?project_id=... — conversaciones autorizadas.
- POST /v1/conversations — crear conversación.
- POST /v1/conversations/{id}/messages — enviar mensaje; respuesta/eventos por stream.
- GET /v1/approvals — acciones que esperan aprobación.
- POST /v1/approvals/{id}/decision — aprobar/rechazar con decisión explícita.
- POST /v1/devices/pair — emparejamiento con código de un solo uso y caducidad.

## Seguridad
- Nunca exponer el servidor local de modelos a 0.0.0.0 sin autenticación.
- El agente corre sin privilegios; el broker valida cada herramienta y ruta.
- No ejecutar salida del modelo como shell privilegiado.
- La comunicación entre dispositivos usa TLS, identidad de dispositivo, revocación y permisos separados. El teléfono ejecuta ALPHA OS Mobile de forma nativa; no se distribuyen credenciales de Cloud ni claves de proveedores al dispositivo.
- Las claves de proveedores se guardan en almacén seguro; nunca en repositorio ni logs.

## Live voice
La voz en vivo usa streaming bidireccional, cancelación/interrupción, indicador de micrófono y botón de silencio. La voz remota requiere Internet; la ruta local solo se habilita cuando estén instalados modelos STT/TTS compatibles y se haya medido su rendimiento.

## Jan
Jan se integra como backend local opcional, no como UI ni identidad principal. Su API local compatible OpenAI se configura en loopback. La versión y licencia de cada componente/modelo se registran en el manifiesto de distribución.
