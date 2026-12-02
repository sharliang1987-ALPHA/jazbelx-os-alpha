# ALPHA ASSISTANT — implementación inicial v0.1

## Alcance entregado en esta etapa
- Aplicación de escritorio propia en Python/Tkinter.
- Chat de texto con selección de modelos disponibles en Jan.
- Cliente OpenAI-compatible para `GET /v1/models` y `POST /v1/chat/completions`.
- Conexión limitada a loopback; no permite enviar prompts a hosts de red ni endpoints remotos.
- La interfaz abre y muestra instrucciones aunque Jan no esté disponible.
- Configuración del endpoint en `/etc/alpha/assistant.conf`.

## Requisitos de uso
1. Iniciar Jan Desktop.
2. Descargar/seleccionar un modelo compatible y cargarlo.
3. Iniciar el API Server de Jan.
4. Confirmar que escucha en `127.0.0.1:1337`.
5. Abrir ALPHA ASSISTANT desde el menú.

Jan y los modelos no se descargan ni se ejecutan automáticamente. La presencia del cliente no significa que Jan esté instalado.

## Límites deliberados
- No voz, memoria persistente, herramientas, terminal, Git ni acciones de sistema todavía.
- No se envían secretos ni credenciales.
- No hay acceso a Cloud ni a Alpha Mobile desde esta versión.
- El cliente no expone la API local a la LAN.
- El historial vive solo en memoria durante la sesión y se pierde al cerrar la aplicación.

## Validación
La suite `ci/test-assistant-client.py` prueba validación de endpoint y límites básicos sin requerir Jan ni un modelo. Una prueba de CI no sustituye la validación de la interfaz en hardware real.
