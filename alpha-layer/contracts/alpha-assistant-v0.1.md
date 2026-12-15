# ALPHA ASSISTANT — implementación inicial v0.1

## Alcance de la implementación inicial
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

## Integración de ALPHA AGENT desde escritorio (rama de activación)

La aplicación incorpora un selector de motor:
- **Jan**: conserva el cliente local OpenAI-compatible en `127.0.0.1:1337`.
- **ALPHA AGENT**: usa `GET /health/ready` y `POST /api/v1/chat` del backend ALPHA AGENT.

Configuración:
- URL opcional: `agent_url` dentro de `[assistant]` en `/etc/alpha/assistant.conf`.
- Valor predeterminado: `http://127.0.0.1:8000`; HTTP solo se acepta en loopback. Para un servidor remoto se exige HTTPS.
- Credencial: variable de entorno `ALPHA_API_TOKEN` o archivo `~/.config/alpha/agent-token` con permisos `0600`. El token debe tener al menos 32 caracteres.
- La credencial nunca se incluye en el repositorio ni en la configuración global.

El ID UUID de conversación local se reutiliza al llamar al backend, que mantiene su propio historial SQLite por propietario. La aplicación también guarda una copia local del historial de escritorio.

### Estado y límites de esta integración
- El cliente HTTP del backend y el selector de motor están implementados en esta rama.
- El backend debe estar instalado, configurado y ejecutándose por separado; esta rama no lo inicia ni lo despliega.
- El proveedor de modelo del backend debe estar configurado y disponible.
- El chat conectado no habilita por sí mismo herramientas, terminal ni ejecución autónoma.
- No se ha probado el intercambio real contra un backend activo ni en hardware.
- La suite offline de clientes está escrita, pero no ejecutada en esta sesión.

## Preparación del servicio local ALPHA AGENT

Esta rama incorpora la infraestructura de instalación, pero no activa el servicio durante la creación de la ISO:

- Unidad systemd `alpha-agent.service`, limitada a `127.0.0.1:8000`.
- Backend ALPHA AGENT empaquetado en `/opt/alpha-agent/backend/alpha/`, procedente del commit fijado `dcad12baef3c195bb65627c8eae15a98d706039a` del repositorio privado; no requiere descargar el código del backend al instalar.
- Entorno virtual Python separado en `/opt/alpha-agent/venv`.
- Datos persistentes bajo `/var/lib/alpha-agent`.
- Token aleatorio de 256 bits, separado entre el servicio y el usuario de escritorio, con permisos privados.
- Preflight `/usr/lib/alpha/check_agent_model.py`: el servicio no inicia si el endpoint local no anuncia el ID de modelo configurado en `GET /v1/models`.
- El servicio escucha solo en loopback; no se publica en la LAN.\n- `/health/ready` verifica además que el proveedor local anuncie el ID de modelo configurado; no confunde backend inicializado con modelo disponible.

### Instalación manual después de iniciar ALPHA OS

Con un proveedor local compatible con la API OpenAI ya iniciado y un modelo cargado:

```bash
sudo bash /usr/lib/alpha/install-agent.sh USUARIO URL_BASE_MODELO ID_MODELO
```

Ejemplo de URL base: `http://127.0.0.1:11434/v1`. El ID debe coincidir exactamente con uno devuelto por `GET /v1/models`. La URL debe ser HTTP loopback; no se permite un host remoto.

Comprobación posterior:

```bash
systemctl status alpha-agent
journalctl -u alpha-agent -n 80 --no-pager
curl http://127.0.0.1:8000/health/ready
```

### Estado y límites

- Los archivos de instalación y la unidad systemd están preparados en esta rama.
- El código del backend ya forma parte del árbol de ALPHA OS; el instalador solo prepara el entorno virtual e instala dependencias Python fijadas, por lo que necesita conexión a Internet y espacio disponible para paquetes.
- No se instala ni descarga automáticamente un modelo de IA. El proveedor local debe estar instalado, activo y tener el modelo cargado antes de ejecutar el instalador.
- Jan puede utilizarse si su servidor API local expone `/v1/models` y `/v1/chat/completions`; no se presupone que esté activo automáticamente.
- El instalador no configura proveedor cloud ni introduce claves de pago.
- No se ha ejecutado en una máquina ALPHA OS ni se ha construido una ISO. La integración requiere pruebas reales de instalación, permisos, servicio y conversación.
