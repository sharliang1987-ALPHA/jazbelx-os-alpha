# ADR-001 — Plataforma unificada y adaptable ALPHA OS

**Estado:** decisión de arquitectura aprobada para desarrollo  
**Fecha:** 2026-12-11  
**Ámbito:** producto, experiencia, núcleo compartido, objetivos de compilación e instalación  
**Rama:** `maintenance/alpha-stabilization`

## Decisión

ALPHA OS será **un solo producto y una sola plataforma**, con identidad, experiencia, modelo de usuario, servicios comunes, contratos, sistema de permisos, agente Alpha, sincronización y gestión de dispositivos compartidos.

No se desarrollarán Alpha Mobile, Alpha Tablet y Alpha Desktop como tres sistemas independientes ni se duplicarán sus agentes, cuentas, memoria, servicios o interfaces principales.

La denominación Mobile, Tablet y Desktop identifica **objetivos de plataforma y perfiles de experiencia/compilación**, no productos separados.

## Qué significa “una sola plataforma”

Se comparte una base de producto común:

- ALPHA CORE: identidad del sistema, sesiones, configuración, eventos, actualizaciones y recuperación.
- ALPHA EXPERIENCE: sistema de diseño, componentes visuales y shell adaptable.
- ALPHA AGENT: agente, contexto de proyectos, herramientas y flujo de órdenes.
- IDENTITY & PERMISSIONS: identidad unificada, autorización por dispositivo y aprobaciones.
- CLOUD & SYNC: conectividad con JAZBELX CLOUD, cola persistente y sincronización.
- HARDWARE ADAPTATION: inventario, evaluación de compatibilidad y selección de capacidades.
- APPLICATION PLATFORM: contratos de aplicaciones, notificaciones, archivos, ajustes y accesibilidad.

Los componentes comunes se implementan una vez siempre que sus dependencias y APIs lo permitan. Las diferencias de plataforma se encapsulan en adaptadores.

## Qué no significa

No se promete una única ISO, un único kernel, un único instalador ni un único binario universal.

Los dispositivos pueden requerir:
- kernels, módulos, firmware, bootloaders y árboles de dispositivo diferentes;
- capas de compatibilidad específicas del fabricante;
- controladores y servicios de hardware particulares;
- empaquetado, actualización y recuperación específicos de cada plataforma;
- perfiles de compilación y artefactos de instalación distintos.

Estas diferencias no justifican bifurcar el producto ni duplicar ALPHA CORE.

## Objetivos de plataforma

| Objetivo | Arquitectura inicial | Adaptación necesaria |
|---|---|---|
| Desktop / Laptop | x86-64; base Debian actual | BIOS/UEFI, gráficos, periféricos, energía y controladores |
| Mobile | ARM64 por dispositivo | bootloader, kernel, device tree, módem, cámara, audio, energía y controladores del fabricante |
| Tablet | ARM64 o x86-64 según equipo | táctil, rotación, sensores, teclado/accesorios y modo de escritorio |

La primera línea de implementación sigue siendo Desktop x86-64. Mobile comienza como port de ALPHA OS sobre dispositivos concretos, no como aplicación Android. La base de bajo nivel para cada teléfono se decidirá después de auditar bootloader, kernel, árbol de dispositivo, firmware, controladores y estado de desbloqueo. No se declara compatibilidad con un modelo por el solo hecho de que use ARM64.

## Interfaz adaptable

ALPHA EXPERIENCE utiliza un sistema de diseño común con layouts adaptativos y puntos de cambio según:
- tamaño físico y lógico de pantalla;
- orientación y relación de aspecto;
- densidad y escala;
- entrada disponible (táctil, puntero, teclado, voz);
- capacidades gráficas y accesibilidad.

Los modos de experiencia son:
- **Handheld:** una columna, navegación táctil, controles espaciados y acciones esenciales.
- **Tablet:** paneles adaptables, multitarea y modos táctil/teclado.
- **Desktop:** ventanas, paneles, teclado/ratón y multitarea avanzada.

La interfaz no se limita a escalar elementos: reorganiza navegación, paneles, ventanas y controles según el contexto. Las aplicaciones usan componentes y contratos comunes y declaran capacidades opcionales.

## Adaptación de hardware durante instalación y primer arranque

El principio existente de ALPHA HARDWARE se extiende a todos los objetivos:
1. identificar arquitectura, firmware, componentes y capacidades disponibles;
2. evaluar compatibilidad de la plataforma y de cada dispositivo;
3. distinguir detectado, no disponible, requiere comprobación e incompatible;
4. seleccionar solo controladores, firmware y componentes validados para ese objetivo;
5. ajustar efectos, servicios opcionales, cachés, concurrencia y cargas locales de IA según recursos;
6. mostrar limitaciones y cambios propuestos antes de aplicarlos;
7. conservar configuración reversible y respetar límites térmicos, seguridad y privacidad.

En móviles también se deben evaluar batería, temperatura, módem, sensores, cámara, audio, suspensión, estados de energía y consumo en reposo. No se instalarán firmware ni controladores propietarios sin consentimiento y procedencia verificable.

## Continuidad de trabajo entre dispositivos y nube

La identidad y los proyectos pertenecen al usuario, no a un dispositivo concreto.

JAZBELX CLOUD podrá conservar y ejecutar trabajos compatibles aunque un dispositivo Alpha esté apagado. Los trabajos que necesiten hardware, archivos o periféricos de un dispositivo desconectado quedarán en estado pendiente; se reanudarán únicamente cuando ese dispositivo se conecte, valide la identidad, el estado del trabajo y los permisos.

La cola será persistente e idempotente. La reconexión **no** ejecutará automáticamente comandos privilegiados, despliegues ni operaciones sensibles que hayan quedado pendientes. Se requiere autorización vigente y específica. Los resultados y cambios se sincronizarán con control de versiones y resolución visible de conflictos.

## Seguridad y límites

- Las sesiones y credenciales se gestionan por usuario y dispositivo; revocar un dispositivo no revoca silenciosamente los demás.
- Los dispositivos se emparejan con credenciales individuales, revocables y de alcance limitado.
- El agente no puede aprobar sus propias acciones.
- Los trabajos remotos se ejecutan en un entorno aislado con identidad de servicio y permisos mínimos.
- Las operaciones destructivas, privilegiadas, de publicación o despliegue requieren aprobación específica.
- No se exponen servicios locales directamente a Internet.
- El modo local debe seguir funcionando sin JAZBELX CLOUD; la pérdida de conexión no debe corromper la cola local.
- No se envía inventario de hardware ni telemetría sin consentimiento explícito.

## Consecuencias para el repositorio

- Mantener un núcleo de producto y contratos comunes.
- Organizar el código por capas compartidas y adaptadores de plataforma; no duplicar el agente ni la lógica de negocio por dispositivo.
- Mantener perfiles y artefactos de compilación separados cuando el kernel, bootloader o firmware lo exijan.
- La línea Desktop x86-64 existente continúa sin cambios destructivos.
- La investigación Mobile debe auditar y reutilizar el trabajo móvil previo, pero integrar sus capacidades al producto común.
- No borrar repositorios, código o prototipos móviles existentes hasta inventariarlos y migrar lo reutilizable.
- No activar CI, builds remotos, despliegues ni compras para materializar esta decisión sin autorización y capacidad disponible.

## Criterios de aceptación

La arquitectura se considerará implementada solo cuando existan:
1. contratos y paquetes compartidos consumidos por al menos dos objetivos de plataforma;
2. interfaz adaptable validada en handheld, tablet y desktop;
3. perfiles de hardware con inventario y pruebas por modelo;
4. identidad, permisos y sincronización interoperables entre dispositivos;
5. cola cloud persistente con idempotencia, cancelación, auditoría y aprobación;
6. pruebas de desconexión, revocación, reconexión y ejecución pendiente;
7. evidencia de hardware físico para cada dispositivo móvil soportado.

Esta decisión define la dirección de ingeniería. No afirma que los objetivos Mobile/Tablet, el servicio Cloud o la ejecución distribuida ya estén implementados.
