# ALPHA OS — Arquitectura de compatibilidad de hardware

**Estado:** especificación de ingeniería; no representa compatibilidad ya certificada.  
**Rama:** `maintenance/alpha-stabilization`  
**Objetivo:** evolucionar ALPHA OS desde una ISO AMD64 única hacia una plataforma con núcleo de producto común e imágenes de arranque por arquitectura y clase de dispositivo.

## 1. Principio de compatibilidad

No existe una única imagen que pueda arrancar de forma fiable en todos los equipos. BIOS heredado, UEFI, x86-64, ARM64, controladores propietarios, firmware bloqueado y dispositivos móviles requieren rutas distintas.

ALPHA OS mantendrá una experiencia y un conjunto de servicios comunes, pero publicará artefactos específicos por plataforma. Nunca se anunciará compatibilidad sin evidencia reproducible.

## 2. Clases de plataforma y prioridades

| ID | Plataforma | Objetivo inicial | Estado |
|---|---|---|---|
| PC-x64-LEGACY | PC x86-64 antiguo, BIOS/CSM, RAM limitada y gráficos integrados antiguos | Arranque Live y escritorio básico; modo gráfico conservador y recuperación | Pendiente |
| PC-x64-UEFI | PC x86-64 UEFI | Arranque Live/instalación, Secure Boot cuando se implemente y valide | Pendiente |
| LAPTOP-x64 | Portátiles x86-64 | Teclado, touchpad, Wi-Fi, Bluetooth, audio, batería, suspensión y reanudación | Pendiente |
| WORKSTATION-x64 | Equipos Intel/AMD con GPU integrada o dedicada | Controladores libres primero; controladores propietarios opcionales y documentados | Pendiente |
| ARM64-SBC | Placas ARM64 concretas | Imagen por placa/firmware, no una ISO genérica | Futuro |
| MOBILE-ARM64 | Teléfonos/tablets | Port específico por dispositivo con bootloader, kernel y árbol de dispositivos disponibles | Investigación |

La primera entrega se limita a PC x86-64. ARM64 y móviles no se considerarán cubiertos por esa ISO.

## 3. Capas de arquitectura

### ALPHA CORE
Servicios de sistema, configuración, identidad visual, gestión de sesiones, actualizaciones, registro de eventos, recuperación y contratos de integración. Debe ser independiente de la GPU y del fabricante.

### ALPHA HARDWARE
Inventario y detección de CPU, RAM, firmware, GPU, almacenamiento, red, audio, batería y periféricos. La detección informa capacidades; no debe ejecutar cambios destructivos ni instalar controladores sin consentimiento.

### ALPHA BOOT
Perfiles de arranque separados para BIOS/CSM y UEFI. La disponibilidad de Secure Boot se declara únicamente después de implementar y probar una cadena de confianza firmada. No se debe asumir que la presencia de un cargador EFI equivale a Secure Boot funcional.

### ALPHA KERNEL
Selección explícita de kernel y módulos por arquitectura/plataforma. Mantener un perfil conservador de compatibilidad y perfiles optimizados separados. No agregar parámetros de kernel globales para resolver un solo equipo sin pruebas comparativas.

### ALPHA DESKTOP
Sesión base ligera para hardware limitado y componentes opcionales para equipos modernos. La falta de aceleración 3D no debe impedir un modo de recuperación o escritorio básico cuando el controlador de pantalla lo permita.

### ALPHA RECOVERY
Arranque de recuperación, diagnóstico exportable, comprobación de integridad y restauración segura. No modificar particiones ni el cargador del usuario sin confirmación explícita.

## 4. Perfiles de recursos

Los perfiles son objetivos de diseño, no requisitos mínimos certificados hasta ejecutar pruebas:

- **Legacy:** escritorio ligero, efectos desactivados, servicios opcionales bajo demanda y bajo consumo de RAM.
- **Standard:** escritorio completo, conectividad y servicios habituales.
- **Performance:** aceleración gráfica y servicios avanzados cuando el hardware y sus controladores estén validados.

El instalador debe comprobar CPU, RAM, almacenamiento, arquitectura y firmware antes de ofrecer una instalación. Si el equipo queda fuera de soporte, debe explicar la limitación y conservar la opción de salir sin modificar el disco.

## 5. Matriz obligatoria de validación

Cada release x86-64 debe probar, como mínimo:

1. BIOS/CSM en hardware o emulación representativa.
2. UEFI en hardware o emulación representativa.
3. Arranque con gráficos acelerados y con modo gráfico conservador.
4. CPU antigua dentro del objetivo declarado y CPU moderna.
5. RAM limitada y RAM estándar.
6. Instalación en disco de prueba, actualización y recuperación.
7. Ethernet, Wi-Fi, audio, USB, teclado y ratón.
8. En portátiles: batería, suspensión y reanudación.
9. Verificación del medio, SHA-256 y logs de arranque.

QEMU/OVMF detecta regresiones de firmware y del sistema, pero no certifica compatibilidad con GPU, Wi-Fi, audio ni firmware físico. Se requieren pruebas físicas para esas áreas.

## 6. Niveles públicos de soporte

- **Certificado:** pruebas automatizadas y físicas documentadas para el modelo/configuración concreta.
- **Compatible:** arranque y funciones esenciales probadas, con limitaciones publicadas.
- **Experimental:** pruebas parciales; no recomendado para producción.
- **No compatible:** bloqueo conocido o ausencia de controladores/firmware necesarios.

No utilizar expresiones como “compatible con todas las computadoras” ni “cero errores”. Publicar una matriz verificable de equipos y limitaciones.

## 7. Secuencia de implementación

1. Congelar el alcance inicial en PC x86-64 y definir el contrato de ALPHA HARDWARE.
2. Auditar el arranque actual y separar problemas de firmware, kernel, almacenamiento y gráficos.
3. Crear perfiles BIOS/CSM y UEFI con parámetros mínimos y trazabilidad.
4. Añadir diagnóstico de hardware no destructivo y un modo de recuperación.
5. Automatizar validaciones de medio, rootfs, BIOS y UEFI sin consumir cuotas remotas no autorizadas.
6. Ejecutar pruebas físicas en el PC legado y al menos un PC UEFI moderno.
7. Solo después abrir la línea ARM64 y, por dispositivo, la línea móvil.

## 8. Restricciones de ingeniería

- No modificar `main`, el ZIP upstream ni sistemas de producción.
- No ejecutar GitHub Actions, reruns ni builds remotos mientras la cuota esté agotada y no exista autorización expresa.
- No afirmar que una ISO fue construida, probada o certificada sin artefacto y evidencia.
- No usar parámetros de kernel experimentales como solución permanente sin pruebas A/B y documentación.
- No sobrescribir el sistema operativo ni particiones del usuario durante pruebas.
- Todo cambio debe quedar en una rama de trabajo y pasar revisión estática antes de solicitar una compilación.

## 9. Primer objetivo verificable

Entregar una ISO x86-64 de ALPHA OS que:
- arranque por BIOS/CSM y UEFI;
- llegue a un escritorio funcional en hardware legado dentro del alcance publicado y en hardware UEFI moderno;
- registre diagnósticos suficientes para localizar fallos;
- permita probar recuperación sin instalar ni alterar el disco del usuario.

Hasta que se cumpla este objetivo, la plataforma permanece en desarrollo y no se declara lista para distribución.
