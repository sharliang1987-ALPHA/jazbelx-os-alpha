# ALPHA MOBILE OS — Arquitectura de sistema operativo

**Decisión de producto:** ALPHA MOBILE es un sistema operativo para teléfonos y tablets, no una aplicación complementaria.
**Relación con ALPHA OS Desktop:** ambos pertenecen a la misma familia Alpha, comparten identidad, cuenta, servicios de agente y políticas de seguridad, pero usan bases de sistema y capas de hardware apropiadas para cada plataforma.

## 1. Visión
ALPHA MOBILE debe instalarse y arrancar directamente en dispositivos móviles compatibles. Debe adaptar el sistema al hardware real de cada modelo, aprovechar CPU, GPU, NPU, memoria, almacenamiento, pantalla, batería, módem, cámaras, sensores y conectividad, y ejecutar aplicaciones Android distribuidas como APK cuando sean compatibles.

La experiencia mantendrá la identidad visual de Alpha y permitirá instalar APK. La disponibilidad de Google Play Store es un objetivo sujeto a compatibilidad, certificación y licencia de Google; no se debe prometer ni incluir como si fuera software libre de AOSP.

## 2. Base técnica
### Plataforma principal: Android Open Source Project (AOSP)
- Adoptar AOSP como base de ALPHA MOBILE, con una capa de producto Alpha: interfaz, launcher, ajustes, servicios propios, agente, actualizaciones y experiencia.
- Mantener ALPHA OS Desktop basado en Debian como producto separado. No convertir el sistema Debian de escritorio en Android mediante una capa superficial.
- Primera arquitectura móvil objetivo: ARM64 (arm64-v8a). x86_64 será una variante separada solo si existe hardware objetivo y demanda.
- Cada modelo compatible requiere configuración de producto, kernel/device tree, HAL, firmware y blobs de proveedor legalmente disponibles, además de validación de cámara, audio, GPU, módem, Wi-Fi, Bluetooth, sensores, suspensión, carga y consumo.
- No declarar compatibilidad universal. Publicar una matriz explícita de dispositivos, variantes y componentes que funcionen.

### Compatibilidad APK
- Ejecutar APK mediante Android Application Framework, Package Manager y ART de AOSP.
- Permitir instalación local de APK con validación de firma, permisos, procedencia y controles de usuario.
- La compatibilidad depende de ABI, APIs, servicios propietarios requeridos, integridad del dispositivo y hardware.
- No desactivar la verificación de firmas ni permitir instalación silenciosa por parte del agente.
- Las apps que dependan de Google Play Services, Play Integrity, DRM o APIs propietarias pueden no funcionar completamente sin GMS autorizado.

## 3. Google Play Store y GMS
AOSP no incluye Google Mobile Services ni Play Store. La inclusión oficial de Google Play requiere que el producto cumpla el programa de compatibilidad Android aplicable, complete las pruebas exigidas como CTS y satisfaga los requisitos contractuales y de licencia que Google determine.

Plan:
1. Construir primero una imagen AOSP de ALPHA MOBILE sin componentes propietarios no licenciados.
2. Portar a un dispositivo de referencia y completar el Android Compatibility Definition Document (CDD) y suites aplicables (CTS y otras según el tipo de dispositivo).
3. Evaluar el proceso formal de licencia GMS/Google Play con Google.
4. Solo después de autorización contractual, integrar GMS/Play Store en las imágenes y dispositivos autorizados.

No extraer, redistribuir ni preinstalar paquetes de Play Store/GMS de dispositivos ajenos. Mientras no exista licencia, ofrecer instalación APK y evaluar catálogos alternativos legales, aclarando que no reemplazan Play Store ni garantizan compatibilidad con todas las apps.

## 4. Adaptación y rendimiento por dispositivo
Implementar un Hardware Adaptation & Performance Manager que use datos de hardware y telemetría permitida:
- SoC, CPU clusters, governor y extensiones.
- GPU, driver, Vulkan/OpenGL y aceleración.
- NPU/DSP y delegados de inferencia disponibles.
- RAM, presión de memoria, zRAM y almacenamiento.
- Resolución, densidad, frecuencia de refresco, orientación y pantallas externas.
- Batería, carga, temperatura y thermal zones.
- Módem, Wi-Fi, Bluetooth, NFC, GNSS y conectividad.
- Cámara, micrófono, audio y sensores mediante HAL y permisos del sistema.

Políticas:
- Seleccionar rendimiento sostenido, equilibrado o ahorro según estado térmico/energético y preferencias.
- Usar aceleración solo cuando el driver/backend sea compatible y medido.
- Ajustar procesos en segundo plano, sincronización, animaciones y carga de modelos a memoria, temperatura y batería.
- Priorizar fluidez y estabilidad térmica sobre picos breves de benchmark.
- No hacer overclock, undervolt ni cambiar parámetros de bajo nivel sin soporte seguro del fabricante.
- No recopilar identificadores únicos o datos de sensores para inventario si no son necesarios; las funciones que usan sensores requieren permisos explícitos.
- Mantener servicios críticos fuera de políticas agresivas de ahorro.

## 5. Experiencia móvil Alpha
- Launcher y shell propios con identidad Alpha.
- Interfaz táctil adaptativa para teléfono, tablet, plegables y modo escritorio.
- Gestos, navegación, teclado, accesibilidad, orientación y escalado coherentes.
- Ventanas múltiples, pantalla dividida y modo escritorio cuando el hardware y framework lo permitan.
- Centro de control, notificaciones, permisos, archivos, almacenamiento, actualizaciones y privacidad propios o integrados.
- Configuración por dispositivo con detección de capacidades; no mostrar controles de hardware inexistente.
- Primer arranque con asistente de configuración y vinculación opcional a cuenta Alpha.

## 6. ALPHA AGENT — comunicación directa con el escritorio
ALPHA MOBILE se conectará con ALPHA AGENT ejecutándose en ALPHA OS Desktop, mediante una cuenta Alpha vinculada y una sesión de dispositivo autorizada.

Casos de uso:
- Consultar estado y disponibilidad del agente de escritorio.
- Continuar conversaciones y proyectos autorizados.
- Enviar tareas al agente de la computadora y recibir progreso/resultados.
- Recibir notificaciones cuando una tarea termine o requiera aprobación.
- Aprobar/rechazar una operación específica mostrando acción, destino, alcance y riesgo.
- Transferir archivos solo mediante solicitudes explícitas, límites y permisos por recurso.
- Mantener presencia y sesiones multidispositivo, con revocación inmediata.

Arquitectura de conexión:
1. La cuenta Alpha autentica al usuario mediante proveedor de identidad y tokens de corta duración.
2. El escritorio registra ALPHA AGENT como dispositivo vinculado; el móvil se registra como otro dispositivo.
3. Un canal autenticado y cifrado establece mensajería bidireccional mediante conexión directa cuando sea posible o relay/gateway seguro cuando no lo sea.
4. El agente de escritorio conserva ejecución y permisos locales. El móvil nunca hereda privilegios root/admin.
5. Cada solicitud se valida en el escritorio mediante Tool Broker y Permission Broker. Las acciones sensibles requieren aprobación contextual y específica.
6. Las sesiones pueden expirar, cerrarse y revocarse por dispositivo. Se auditan eventos relevantes sin guardar contenido sensible innecesario.

La cuenta vinculada identifica al usuario, pero no sustituye autorización por dispositivo, cifrado ni aprobación local. No exponer puertos de shell, Jan ni servicios internos directamente a Internet.

## 7. Seguridad y actualizaciones
- Verified Boot, cadena de confianza, particiones A/B cuando el hardware/port lo permita, rollback protection y actualizaciones firmadas.
- SELinux enforcing como objetivo de producción, permisos Android y aislamiento por UID.
- Cifrado de datos de usuario y protección de claves respaldada por hardware cuando exista.
- Gestión de vulnerabilidades y parches de kernel/vendor con matriz por dispositivo.
- Actualizaciones OTA escalonadas, verificación de firma, recuperación y política de fin de soporte.
- Permisos separados para APK, sideloading, accesibilidad, notificaciones, micrófono, cámara, ubicación y archivos.
- ALPHA AGENT no puede auto-concederse permisos, instalar APK, desactivar protecciones ni actualizar firmware sin autorización explícita.

## 8. Estrategia de hardware
No comenzar prometiendo docenas de marcas. Elegir un único dispositivo de referencia con bootloader desbloqueable, fuentes/kernel o soporte comunitario mantenido, device tree, vendor blobs disponibles y posibilidad real de restaurar firmware original.

Por cada dispositivo:
- Identificar codename, SoC, variante exacta, particiones, boot chain y firmware.
- Revisar estado de soporte upstream y disponibilidad legal de blobs.
- Construir imagen de prueba sin sobrescribir el sistema del usuario.
- Validar boot, pantalla táctil, llamadas/datos si aplica, Wi-Fi, Bluetooth, audio, cámaras, sensores, GPU, suspensión, carga, cifrado, OTA y recuperación.
- Documentar fallos conocidos y procedimiento de retorno a firmware original.

La compatibilidad se declara por modelo/variante y versión, nunca solo por marca.

## 9. Fases
### M0 — Decisión y selección de plataforma
- Fijar rama AOSP objetivo y política de licencias.
- Elegir dispositivo de referencia y confirmar fuentes/vendor support.
- Crear repositorio y manifiesto de build de ALPHA MOBILE separados del Debian desktop.

### M1 — AOSP arranca en dispositivo de referencia
- Sin branding avanzado ni GMS inicialmente.
- Kernel, vendor image, HAL y particiones correctos.
- Pruebas básicas de hardware y recuperación.

### M2 — Alpha Mobile Experience
- Launcher, SystemUI/ajustes seleccionados, identidad, onboarding y gestor de APK.
- Perfil de rendimiento y políticas térmicas/energéticas.

### M3 — ALPHA AGENT Mobile Link
- Identidad Alpha, vinculación segura y sesiones.
- Conversaciones, tareas remotas, estado, notificaciones y aprobaciones.

### M4 — Compatibilidad y ecosistema de apps
- CTS y pruebas de plataforma aplicables.
- Compatibilidad APK por ABI/APIs.
- Investigación formal de licencia GMS/Play Store; sin prometer disponibilidad antes de obtenerla.

### M5 — Optimización y expansión
- Medición de CPU/GPU/NPU, batería, temperatura y memoria.
- Incorporar nuevos modelos solo tras repetir el port y la matriz de pruebas.

## 10. Criterios de aceptación
- Arranque y recuperación en un modelo y variante declarados.
- Funciones críticas de hardware pasan la matriz de pruebas.
- APK compatibles se instalan y ejecutan con permisos correctos.
- Rendimiento sostenido y temperatura se miden en tareas reales.
- La cuenta Alpha vincula/revoca dispositivos de forma segura.
- El móvil conversa y envía tareas al agente de escritorio sin heredar privilegios.
- Aprobaciones sensibles son específicas, auditables y no reutilizables.
- Actualizaciones firmadas y rollback se validan.
- Play Store se describe honestamente como licenciada o no disponible.

## 11. Fuentes técnicas oficiales
- AOSP CDD: https://source.android.com/docs/compatibility/cdd
- AOSP Compatibility Program: https://source.android.com/docs/compatibility/overview
- AOSP build requirements: https://source.android.com/docs/setup/start/requirements
- Google Mobile Services: https://www.android.com/gms/

Estas referencias son base técnica; la compatibilidad de un dispositivo específico y cualquier licencia comercial deben verificarse por separado.