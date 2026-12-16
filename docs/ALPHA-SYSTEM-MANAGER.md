# ALPHA System Manager — ejecución autorizada por lote

## Objetivo
Administrar el ciclo de vida de ALPHA OS desde el escritorio. La ISO instala una base; los componentes y sus versiones evolucionan mediante repositorios y manifiestos firmados.

## Flujo disponible en esta versión
1. Un temporizador systemd consulta diariamente APT en modo simulación; no instala ni reinicia.
2. El escritorio muestra los paquetes y el identificador criptográfico del lote calculado sobre la lista ordenada.
3. El usuario pulsa "Autorizar e instalar lote" y confirma el lote completo en una sola acción.
4. pkexec solicita autenticación administrativa una vez para ejecutar el comando fijo de ALPHA.
5. El ejecutor vuelve a simular APT y compara la huella del plan. Si la lista cambió, aborta sin instalar.
6. Si coincide, ejecuta únicamente apt-get upgrade -y; no ejecuta full-upgrade, dist-upgrade, autoremove, comandos arbitrarios ni reinicia.
7. Al terminar, vuelve a consultar APT y registra el resultado. El reinicio, si llegara a ser necesario, queda fuera de esta operación y requiere decisión separada.

## Límites de seguridad
- La interfaz gráfica se ejecuta sin privilegios.
- La interfaz no acepta comandos ni rutas aportados por el usuario; usa una ruta fija del ejecutor y una huella hexadecimal de 64 caracteres.
- El ejecutor rechaza llamadas que no se ejecuten como root.
- Una huella obsoleta o inválida se rechaza antes de instalar.
- La autenticación de pkexec depende de una cuenta administrativa y de un agente gráfico PolicyKit activo. ALPHA incluye pkexec y lxpolkit, y arranca el agente en Openbox.
- La comprobación diaria es autónoma; la instalación no lo es: requiere la autorización explícita del lote.
- Kernel, bootloader, firmware, particiones, migraciones destructivas y reinicio no se incluyen en esta autorización de actualizaciones APT.

## Alcance y limitaciones conocidas
Esta implementación es el primer ejecutor controlado de actualizaciones Debian, no el Permission Broker completo de ALPHA. Aún no hay catálogo firmado de componentes ALPHA, aprobación persistente programable, snapshots/rollback ni política avanzada de riesgo. La actualización APT puede fallar a mitad de una transacción; el gestor registra el fallo de forma visible, pero no promete rollback automático.

## Pruebas
Las pruebas unitarias verifican rechazo de usuario no root, rechazo de huella obsoleta, una sola invocación de instalación tras coincidencia, y ausencia de shell en la interfaz. CI compila los módulos y ejecuta estas pruebas. La integración de autenticación gráfica y APT debe validarse posteriormente en la ISO de pruebas QEMU.

## Instalación inicial
La sesión Live es temporal. La instalación en disco debe crear la cuenta personal durante el asistente de instalación y no reutilizar la cuenta temporal Live. El primer arranque instalado verifica la cuenta administrativa. El instalador Calamares continúa siendo prototipo hasta superar sus pruebas de medios, copia, cuentas, almacenamiento y arranque.
