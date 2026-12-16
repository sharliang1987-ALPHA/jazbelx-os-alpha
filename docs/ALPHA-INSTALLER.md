# ALPHA Installer — diseño de instalación en dispositivo

## Decisión técnica
Evaluar e integrar Calamares 3.3.x desde los repositorios oficiales Debian 13 Trixie como framework del instalador gráfico. No se activa en la ISO hasta que exista una configuración ALPHA completa y pruebas de instalación en discos virtuales. Calamares requiere configuración propia de distribución; instalar el paquete por sí solo no crea un instalador funcional.

## Separación de sesiones
- Live: usuario temporal de sesión, sin solicitar credenciales personales. La cuenta Live no se copia al sistema instalado.
- Instalación: el módulo de usuarios solicita nombre visible, nombre de usuario y contraseña antes de ejecutar la instalación. La contraseña se maneja mediante el módulo de usuarios del instalador, nunca en scripts de shell, logs ni archivos del repositorio.
- Sistema instalado: se crea la cuenta local elegida, se asignan grupos y privilegios administrativos mediante configuración declarativa. El primer arranque comprueba que existe una cuenta administrativa válida y no inicia sesión con la cuenta Live.
- Cancelación/fallo: no debe dejar una instalación parcialmente declarada como completada; el instalador debe informar el fallo y permitir revisar logs sin mostrar secretos.

## Flujo previsto
1. Bienvenida y requisitos de energía/espacio.
2. Idioma y teclado.
3. Selección del disco y esquema de particiones con resumen explícito.
4. Creación de usuario y contraseña.
5. Zona horaria.
6. Resumen final de cambios de disco y cuenta.
7. Confirmación expresa antes de escribir particiones.
8. Copia del sistema base, configuración de arranque y creación de usuario.
9. Validación del destino y opción de reiniciar después de autorización.

## Puertas de seguridad
- No ejecutar particionado automático sin mostrar el disco físico exacto y el efecto de cada operación.
- No reutilizar la cuenta Live como usuario final.
- No establecer contraseñas genéricas, temporales conocidas ni autologin en el sistema instalado.
- No almacenar credenciales en el repositorio, artefactos CI ni logs.
- Probar BIOS/MBR y UEFI/GPT en discos virtuales desechables antes de permitir la instalación en hardware.
- El reinicio posterior a la instalación requiere acción afirmativa del usuario.

## Implementación pendiente
- Paquete y módulos Calamares compatibles con el perfil Openbox/LightDM de ALPHA.
- Configuración settings.conf, módulos de particionado, unpackfs, users, locale, keyboard, bootloader y servicios.
- Tema visual ALPHA.
- Lanzador de instalación en el escritorio Live.
- Pruebas de instalación automatizadas con QEMU y validación del usuario final.
