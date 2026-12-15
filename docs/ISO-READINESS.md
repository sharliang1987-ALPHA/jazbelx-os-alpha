# ALPHA OS — Control de preparación de la primera ISO

**Fecha de corte:** 15 de diciembre de 2026  
**Rama de trabajo:** main  
**Arquitectura objetivo:** Debian 13 Trixie, AMD64, BIOS + UEFI

Este documento distingue código integrado, validación ejecutada y artefactos reales. Una tarea no se marca como validada por existir un script o una prueba.

## Integración en el código

- [x] Overlay ALPHA OS con identidad, escritorio ligero y aplicaciones propias.
- [x] ALPHA ASSISTANT conectado al runtime local ALPHA AGENT.
- [x] API del Agent limitada a loopback y autenticada con token local.
- [x] Memoria continua SQLite, recuperación histórica y compactación semanal verificable.
- [x] Registro de tareas, workflows, decisiones y resultados operativos.
- [x] Permission Broker inicial y ejecución supervisada de capacidades limitadas.
- [x] Importación de snapshots públicos de GitHub con límites, staging atómico y verificación de Git blob SHA.
- [x] Análisis estático de repositorios importados y persistencia de hallazgos en memoria.
- [x] Pruebas del analizador, importador y registro de componentes incorporadas al workflow.
- [x] Validador de runtime ampliado para comprobar el overlay del Agent, paquetes Debian, lanzador y timer de memoria.

## Validaciones pendientes antes de generar la ISO

- [ ] Ejecutar todos los tests unitarios del workflow sobre el último commit.
- [ ] Corregir cualquier fallo de sintaxis, dependencias, permisos o integración detectado.
- [ ] Ejecutar el preflight del ZIP original y comprobar su manifiesto SHA-256.
- [ ] Confirmar que live-build termina sin errores y genera exactamente una ISO híbrida.
- [ ] Verificar el checksum SHA-256 del artefacto.
- [ ] Confirmar las entradas El Torito BIOS y UEFI.
- [ ] Arrancar la ISO en QEMU BIOS y UEFI y confirmar LightDM, login y escritorio Openbox.
- [ ] Guardar evidencia de CI, logs, capturas y checksum junto al artefacto.
- [ ] Después de QEMU, realizar prueba en hardware físico compatible antes de distribuir.

## Límites conocidos de la primera imagen

- Jan Desktop y los pesos de modelos no se incluyen ni se descargan automáticamente. ALPHA ASSISTANT usa el API local compatible con OpenAI de Jan; el usuario debe instalar/configurar el motor y cargar un modelo.
- La memoria continua del Agent sí forma parte del overlay. El motor Rust curado ALPHA MEMORY no se empaqueta todavía: falta generar y revisar Cargo.lock y validar su build offline. La interfaz de registros curados permanecerá deshabilitada si el binario no existe.
- Voz, control de navegador, percepción de imágenes, sincronización móvil, proveedores cloud y shell arbitrario no están habilitados.
- El importador de GitHub admite repositorios públicos y snapshots acotados; no es un clon Git completo, no incluye historial, LFS ni repositorios privados.

## Política de ejecución

El workflow de construcción es manual (workflow_dispatch) porque consume tiempo y recursos. No se debe iniciar una compilación completa hasta que las pruebas/preflight estén listos y exista autorización explícita. La creación de una ISO por sí sola no equivale a una versión validada.

## Correcciones de validación incorporadas

- Se reparó el validador `ci/validate-project-runtime.sh`: ahora verifica por separado la entrada del menú, el lanzador ejecutable de ALPHA ASSISTANT, las dependencias del escritorio y la ausencia de paquetes SysV incompatibles.
- Se agregó `ci/test-runtime-validator.sh`, con casos positivos y negativos para impedir regresiones en el lanzador y el perfil systemd.
- Se agregó `.github/workflows/validate-alpha.yml`, una validación ligera activada por cambios en `main`, solicitudes de integración o ejecución manual. Comprueba la fuente, el preflight, el overlay y las pruebas sin consumir recursos de compilación ISO.
- La ISO continúa bloqueada hasta que la validación automatizada termine correctamente y después se complete la compilación y el arranque BIOS/UEFI en QEMU.
- Los runners de validación y construcción instalan `python3-tk` en el host porque las pruebas de los módulos de escritorio importan Tkinter; esto no sustituye las dependencias Tkinter que también se empaquetan en la ISO.
