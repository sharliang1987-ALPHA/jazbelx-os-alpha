# ALPHA System Manager — implementación por etapas

## Objetivo
Administrar el ciclo de vida de ALPHA OS desde el propio escritorio, sin reconstruir una ISO por cada integración. La ISO instala una base; los componentes y sus versiones evolucionan mediante repositorios y manifiestos firmados.

## Límites de seguridad
- ALPHA ASSISTANT no obtiene privilegios root.
- Un servicio del sistema ejecuta únicamente operaciones tipadas y permitidas.
- El inventario y la consulta de metadatos pueden automatizarse.
- Instalar, retirar o modificar componentes requiere autorización con alcance visible.
- Kernel, bootloader, particiones, firmware y migraciones destructivas siempre requieren aprobación explícita.
- El servicio no reinicia el equipo. Si una operación autorizada requiere reinicio, informa el motivo y espera confirmación separada.
- Cada transacción registra paquetes, versiones, origen, firma, autorización, resultado y opción de recuperación.

## Hito 0
El comando alpha-system-manager check realiza una simulación APT (apt-get -s upgrade) y guarda /var/lib/alpha/system-manager/update-status.json. Un timer systemd ejecuta únicamente ese inventario una vez al día. No descarga ni instala paquetes, no modifica repositorios y no reinicia.

## Hitos siguientes
1. Interfaz gráfica para mostrar actualizaciones, origen, tamaño, dependencias y riesgo.
2. Catálogo de componentes ALPHA versionado y firmado.
3. Permission Broker con aprobaciones persistentes, de alcance limitado y caducidad.
4. Ejecutor privilegiado con lista permitida de operaciones; primero actualizaciones Debian, después componentes Alpha.
5. Verificación posterior, snapshots/rollback donde el sistema de archivos lo permita y recuperación ante interrupciones.
6. Notificación de reinicio requerido y confirmación independiente antes de reiniciar.

## Instalación inicial
La sesión Live es temporal. La instalación en disco debe crear el usuario administrador durante el asistente de instalación y no reutilizar la cuenta temporal Live. El primer arranque del sistema instalado verifica que exista una cuenta administrativa válida. La sesión Live nunca debe solicitar ni persistir credenciales personales.

## Interfaz gráfica inicial
El lanzador ALPHA SYSTEM MANAGER abre una ventana Tkinter sin privilegios que lee el último informe JSON y muestra fecha, cantidad y nombres de paquetes. La interfaz es deliberadamente de solo lectura: no puede invocar APT, instalar, eliminar ni reiniciar. El siguiente hito conectará las solicitudes de autorización con el Permission Broker y un ejecutor privilegiado restringido.
