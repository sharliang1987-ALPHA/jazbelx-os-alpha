# JAZBELX OS Alpha — Arquitectura de producto

## Propósito

JAZBELX OS Alpha es un sistema operativo de escritorio basado en Debian 13 Trixie, con identidad visual, experiencia de usuario, servicios y asistente propios de JAZBELX. Debian es la base técnica; no es la identidad del producto.

La meta no es entregar una instalación de Debian con un tema. Alpha debe sentirse como un producto coherente desde el encendido hasta el apagado y ofrecer una plataforma de trabajo asistida por IA.

## Principios no negociables

1. **Identidad integral:** marca Alpha en firmware/bootloader cuando sea técnicamente posible, splash de arranque, pantalla de inicio de sesión, escritorio, gestor de ventanas, paneles, iconos, aplicaciones propias, instalador, bienvenida y actualizaciones.
2. **Sistema utilizable sin IA:** el escritorio, archivos, ajustes y aplicaciones esenciales deben funcionar aunque no haya Internet, proveedor externo o modelo descargado.
3. **Asistente siempre disponible:** ALPHA ASSISTANT debe poder permanecer abierto como ventana, panel lateral o interfaz flotante sin obligar al usuario a abandonar la aplicación en la que trabaja.
4. **Privacidad y control:** ejecución local cuando el hardware lo permita; conexiones externas opcionales y visibles; permisos explícitos para operaciones sensibles.
5. **Escalabilidad de hardware:** perfiles Lite y AI comparten identidad y funciones esenciales, pero adaptan modelos, servicios y efectos gráficos al equipo.
6. **Verificación antes de declarar terminado:** cada hito requiere pruebas reproducibles y evidencia de CI; crear una ISO no equivale a validar el producto.

## Capas del sistema

### 1. Base del sistema

- Debian 13 Trixie AMD64 como base inicial.
- Kernel, firmware, controladores, systemd, paquetes y gestión de software procedentes de Debian.
- Repositorio y pipeline de construcción aislados en un entorno Debian coherente. No mezclar paquetes base Ubuntu y Debian en el mismo root del constructor.
- Instalación reproducible y manifiesto de paquetes versionado.

### 2. Identidad y experiencia Alpha

- Tema visual propio basado en el logotipo aprobado: fondo oscuro, cian/azul eléctrico, violeta y acentos verde lima.
- Splash/arranque, Plymouth, GRUB/ISOLINUX, LightDM, Openbox o escritorio seleccionado, Tint2/Rofi, cursores, iconos, tipografía y sonidos coherentes.
- Fondos, bloqueo de pantalla, paneles, menú de aplicaciones, explorador y ajustes con identidad Alpha.
- Aplicaciones y ventanas deben usar nombre, icono y metadatos Alpha cuando sean componentes propios. No se debe falsear la autoría de aplicaciones de terceros.
- Instalador, bienvenida y actualizador propios.

### 3. ALPHA ASSISTANT

Aplicación de escritorio propia, independiente del escritorio y de los proveedores de modelos.

Capacidades objetivo:
- Ventana persistente, modo lateral y modo flotante.
- Texto y voz; conversación manos libres con controles claros de micrófono y privacidad.
- Historial y memoria organizados por usuario y proyecto.
- Contexto de la aplicación o proyecto activo solo después de conceder permisos.
- Herramientas para archivos, terminal, navegador, repositorios y aplicaciones mediante adaptadores.
- Confirmación antes de borrar, sobrescribir, instalar paquetes, ejecutar comandos privilegiados, publicar o desplegar.
- Indicador visible de qué modelo se usa, si procesa localmente o en la nube, y qué herramientas están activas.
- Modo sin conexión con funciones y límites explicados claramente.

La conversación en vivo con modelos de nube requiere Internet y credenciales del proveedor. La voz y el razonamiento local dependerán de los modelos y del hardware instalados.

### 4. Motor de IA modular

- Evaluar e integrar Jan como upstream/componente opcional para inferencia local, administración de modelos y API compatible con OpenAI.
- Evaluar llama.cpp como backend local, con adaptadores para distintos formatos y aceleradores.
- Conectores opcionales a proveedores remotos (por ejemplo, OpenAI o Anthropic) sin hacerlos requisito del sistema.
- ALPHA ASSISTANT conserva la interfaz, memoria, permisos, herramientas y experiencia de usuario; no depende de adoptar la marca o la interfaz de Jan.
- Mantener avisos de licencia, atribución y obligaciones de cada dependencia. Jan publica su repositorio bajo Apache 2.0; revisar también licencias de modelos, motores y dependencias antes de distribuirlos.

### 5. Perfiles de hardware

**Alpha Lite**
- Prioriza arranque rápido, bajo consumo de RAM/CPU y escritorio ligero.
- No descarga modelos grandes por defecto.
- Permite modelos pequeños compatibles si el procesador, RAM y extensiones disponibles lo permiten.
- Mantiene el asistente conectado a proveedores remotos como opción, si hay Internet.

**Alpha AI**
- Habilita detección de GPU/CPU y aceleración compatible.
- Permite modelos locales mayores según memoria disponible.
- Incluye controles de rendimiento, temperatura, memoria y almacenamiento.
- Mantiene las mismas interfaces y políticas de permisos que Lite.

Los requisitos exactos no se fijan por marketing: se publicarán después de medir equipos reales y pruebas de inferencia.

## Seguridad y permisos del agente

- El asistente se ejecuta como usuario sin privilegios por defecto.
- Las operaciones administrativas se delegan a un servicio limitado que solicita autorización.
- No ejecutar texto generado por el modelo como comando privilegiado sin revisión y consentimiento.
- Aislar herramientas y restringir rutas de archivos según permisos.
- Secretos y claves API se almacenan en el almacén seguro disponible; nunca en repositorios ni logs.
- Registrar acciones relevantes y ofrecer al usuario historial y revocación de permisos.
- El servidor de inferencia local escucha en loopback por defecto. Exponerlo a la red requiere autenticación y autorización explícitas.

## Fases de entrega

### Fase A — Base reproducible
- Corregir el constructor en entorno Debian Trixie limpio.
- Construir ISO AMD64 con BIOS y UEFI.
- Validar catálogo El Torito, archivos EFI, checksum y arranque QEMU BIOS/UEFI.
- Publicar artefacto y manifiesto.

### Fase B — Identidad completa
- Implementar branding de arranque, login, escritorio, ventanas, iconos, fondos, sonidos e instalador.
- Verificar consistencia visual en resoluciones habituales y hardware modesto.

### Fase C — Escritorio Alpha usable
- Menú, explorador, ajustes, centro de aplicaciones, actualizaciones y bienvenida.
- Pruebas de instalación limpia, primer arranque, usuario, red, audio, suspensión y apagado.

### Fase D — ALPHA ASSISTANT inicial
- Aplicación propia con chat, historial, panel lateral/flotante y conexión a motor local.
- Integración opcional con Jan/llama.cpp y API local protegida.
- Primer conjunto de herramientas con permisos y confirmaciones.

### Fase E — Asistente en vivo
- Voz de entrada/salida, conversación de baja latencia, interrupción y reanudación.
- Proveedores locales y remotos intercambiables.
- Contexto por proyecto y acciones auditables.

### Fase F — Perfiles, compatibilidad y distribución
- Alpha Lite y Alpha AI.
- Matriz de hardware y pruebas de rendimiento.
- Actualizaciones firmadas, recuperación y documentación para usuarios.

## Criterios de aceptación

No declarar Alpha listo para uso general hasta que:
- La ISO instale y arranque en BIOS y UEFI.
- La identidad Alpha aparezca de forma coherente desde el arranque hasta el escritorio.
- Las funciones esenciales del sistema funcionen sin conexión.
- El asistente pueda abrirse y permanecer disponible sin bloquear otras aplicaciones.
- Las operaciones de riesgo pidan confirmación y respeten permisos.
- El modo local funcione con un modelo compatible y se identifiquen claramente los límites del equipo.
- Se documenten compatibilidad, consumo de recursos, licencias y limitaciones.
