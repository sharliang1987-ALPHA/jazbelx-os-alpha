# Auditoría de integración ALPHA OS Desktop ↔ ALPHA OS Mobile

**Rama:** `feature/alpha-mobile-v0.1`  
**Base comparada:** `main`  
**Estado:** auditoría documental basada en el repositorio y decisiones previas del proyecto. No implica implementación funcional.

## 1. Objetivo

Evitar dos productos desconectados. ALPHA OS Desktop y ALPHA OS Mobile deben ser plataformas nativas con experiencias adaptadas al hardware, pero compartir identidad, contratos, modelo de permisos, memoria por proyecto, eventos y servicios de Assistant cuando sea técnicamente viable.

ALPHA OS Mobile no es una aplicación Android que controle otro sistema. Es un sistema operativo móvil que arranca directamente en el dispositivo. La primera validación objetivo es Motorola moto g05 XT2523-2; la siguiente, una tableta Lenovo cuyo SKU exacto está pendiente.

## 2. Evidencia revisada

Se inspeccionaron directamente en GitHub:
- `README.md`
- `docs/ALPHA-PLATFORM-ARCHITECTURE.md`
- `docs/ALPHA-INTEGRATION-ROADMAP.md`
- `alpha-layer/contracts/assistant-platform.md`
- `alpha-layer/contracts/alpha-assistant-v0.1.md`
- `alpha-layer/contracts/jazbelx-cloud-integration.md`
- `.github/workflows/build-iso.yml`
- estructura de `alpha-layer/branding`, `alpha-layer/config` y `ci/`

Comparación de ramas al momento de esta auditoría:
- `feature/alpha-mobile-v0.1` está 6 commits adelante de `main`, 0 detrás.
- Los cambios de la rama son cuatro documentos (dos añadidos y dos modificados).
- No hay ejecuciones de Actions asociadas a esta rama.
- No se ha modificado el archivo ZIP upstream ni la capa de código del escritorio.

## 3. Inventario real de capacidades

| Capacidad | Evidencia actual | Estado correcto | Reutilización prevista en Mobile |
|---|---|---|---|
| Identidad ALPHA | `alpha-mark.svg`, wallpaper SVG y capa Plymouth | Recursos de marca existentes; experiencia completa pendiente | Reutilizar identidad, adaptar splash y densidad/resolución |
| Sistema Desktop | Debian 13 Trixie AMD64, live-build y pipeline ISO | Base de escritorio en construcción | No reutilizar binarios AMD64 como base móvil |
| ALPHA ASSISTANT | UI Python/Tkinter, cliente Jan compatible OpenAI | Implementación inicial; sin memoria, voz, tools ni Cloud | Reutilizar contratos y experiencia; implementar cliente/servicios nativos ARM64 |
| Jan Engine | API local configurada en loopback | Dependencia opcional documentada; no verificada en ejecución real | Backend opcional; no asumir que el mismo binario/servidor corre en Android |
| Model Router | Descrito en arquitectura | No implementado | Servicio común por contrato; adaptadores locales por plataforma |
| Session Gateway | Descrito en arquitectura/contrato | No implementado | Servicio común con transporte y credenciales por dispositivo |
| Project Memory | Diseñado | No implementado | Diseñar formato/contrato común; implementar almacén cifrado nativo en cada plataforma |
| Tool Broker | Conceptual | No implementado | Reglas comunes; adaptadores de herramientas distintos por plataforma |
| Permission Broker | Conceptual | No implementado | Política común obligatoria; backend privilegiado específico por OS |
| ALPHA NOTIFY / WATCHER | Conceptos de plataforma | No implementados como servicios completos | Eventos tipados y notificaciones nativas en cada OS |
| JAZBELX CLOUD Adapter | Scaffold Python read-only, desactivado | No listo para integración | Mantener detrás de feature flag y sin secretos en Mobile |
| Offline / Sync | Requisitos documentados | Sin motor implementado | Protocolo común, cola local y resolución explícita de conflictos |

## 4. Qué se comparte y qué no

### Compartir como contratos y datos versionados
- Identidad del producto y design system.
- Esquemas de proyectos, conversaciones, mensajes, eventos y aprobaciones.
- Modelo de identidad de usuario/dispositivo y permisos.
- Contrato de memoria por proyecto y exportación.
- Registro de capacidades, estados de salud y diagnósticos.
- Protocolo de sincronización idempotente y conflictos.
- Políticas de seguridad, auditoría y consentimiento.

### Implementar por separado según sistema operativo
- Kernel, boot chain, init, HAL/BSP, drivers y firmware.
- Shell/launcher, navegación, ajustes y accesibilidad.
- Gestión de aplicaciones, sandbox y permisos del OS.
- Notificaciones, servicios en segundo plano y ciclo de energía.
- Almacén de claves del sistema.
- Adaptadores de cámara, telefonía, sensores, audio, GPS, biometría y conectividad.
- Actualizador, particiones A/B, recuperación y rollback.

### No reutilizar directamente
- Paquetes Debian AMD64 en un dispositivo ARM64.
- Aplicación Tkinter como UI móvil.
- Configuración Jan de loopback de Desktop como servicio de red.
- Credenciales de Cloud o de proveedores de IA dentro del móvil.
- Binarios, vendor blobs o firmware de una variante distinta del hardware.

## 5. Arquitectura objetivo de integración

```text
             ALPHA OS DESKTOP                 ALPHA OS MOBILE
          (Debian / AMD64)                 (AOSP / ARM64 / BSP)
                  |                                  |
          Desktop adapters                    Mobile adapters
                  |                                  |
          +-------+----------------------------------+-------+
          |             ALPHA PLATFORM CONTRACTS             |
          | Identity | Projects | Conversations | Events     |
          | Memory schema | Approvals | Capabilities | Sync   |
          +-------------------------+------------------------+
                                    |
                         ALPHA CORE SERVICES
             Session Gateway | Model Router | Project Memory
                Tool Broker | Permission Broker | Watcher
                                    |
                       Optional Cloud Adapter
                                    |
                         JAZBELX CLOUD CONTROL
```

Este diagrama es el objetivo de diseño. No afirma que ALPHA CORE o sus servicios estén implementados.

## 6. Decisiones técnicas recomendadas

1. Mantener Desktop Debian y Mobile AOSP como bases diferentes, unidas por contratos versionados.
2. Separar repositorios/capas de producto móvil del overlay Debian; compartir únicamente contratos, recursos de marca y herramientas neutrales.
3. Definir un paquete de contratos independiente (por ejemplo, `alpha-platform-contracts`) con JSON Schema/OpenAPI y versiones semánticas antes de implementar servicios.
4. Definir un Session Gateway común con autenticación mutua de dispositivos, rotación/revocación y sesiones limitadas; nunca exponer Jan sin autenticación.
5. Definir el formato de memoria independiente del motor y del OS; cifrado local, aislamiento por proyecto y exportación controlada.
6. Mantener Permission Broker como autoridad de aprobación. Los agentes pueden proponer acciones, nunca aprobarse a sí mismos.
7. Separar API local de servicios remotos: Mobile debe seguir siendo útil sin Cloud, red o modelo remoto.
8. Crear perfiles de hardware explícitos y pruebas por modelo. “Compatible con todos los teléfonos” es una meta de cobertura progresiva, no una promesa de una sola imagen universal.
9. Usar CI separada: Desktop ISO y Mobile build/test no deben activar una compilación ISO cuando solo cambien documentos o código móvil.
10. Fijar dependencias por tag/commit, conservar licencias y checksums, y documentar procedencia de cada blob/vendor.

## 7. Puertas técnicas antes de escribir la primera imagen móvil

### Puerta A — fuentes
- Repositorio AOSP/manifest y versión base elegidos.
- Device tree, kernel y vendor de la variante exacta identificados.
- Nomenclatura `lamu` / `lamul` reconciliada con documentación upstream.
- Licencias y restricciones de redistribución revisadas.
- Firmware stock exacto y procedimiento oficial de recuperación identificados.

### Puerta B — compilación reproducible
- Entorno Linux x86_64 de build confirmado.
- Dependencias y espacio de almacenamiento dimensionados.
- Manifiesto fijado a commits concretos.
- Build de referencia reproducible en CI.
- Artefactos y checksums conservados.
- No se necesita el teléfono para iniciar esta etapa documental y de build.

### Puerta C — seguridad de dispositivo
- Elegibilidad de desbloqueo del XT2523-2 / canal ATTMX confirmada.
- Backup completo y firmware oficial recuperable.
- Procedimiento de recuperación/rollback verificado.
- Aprobación explícita del propietario antes de cualquier borrado o flasheo.

### Puerta D — hardware
- Arranque y pantalla/táctil.
- Wi-Fi, Bluetooth, SIM, llamadas y datos.
- Audio, micrófonos, cámara, GPS y sensores.
- Huella, USB, carga, suspensión, consumo y temperatura.
- Cifrado, OTA, recovery y rollback.

## 8. Riesgos y discrepancias conocidas

- La compilación reportada del teléfono es `WVTAS35.51-158-2`, canal `attmx`; no se ha demostrado que sea el firmware exacto exigido por la guía comunitaria.
- La Wiki de dispositivo usa `lamu`, mientras que el README del árbol compartido identifica al moto g05 como `lamul`; no automatizar hasta resolver.
- La etiqueta física indica 5100 mAh, mientras una tabla comunitaria indica 5200 mAh; usar el dato de la unidad para el inventario.
- El árbol comunitario y los blobs no prueban que cámara, VoLTE, cifrado, sensores o recuperación funcionen en esta unidad de operador.
- El dispositivo tiene 4 GB de RAM: el perfil móvil debe priorizar servicios eficientes y no asumir inferencia local de modelos grandes.
- No se ha demostrado que la tableta Lenovo pueda usar el mismo perfil; hace falta el SKU exacto.

## 9. Estado de la rama y CI

La comparación actual muestra seis commits exclusivos de la rama y ningún commit pendiente de integrar desde `main`. La rama contiene cambios documentales. No hay ejecuciones de Actions para la rama.

El workflow `.github/workflows/build-iso.yml` se activa manualmente o en push a `main` cuando cambian `jazbelx-os-alpha-0.1.zip` o `alpha-layer/**`. Por tanto, los commits documentales de esta rama no han lanzado una ISO y no deben presentarse como una compilación probada.

No se debe fusionar esta rama a `main` hasta revisar los documentos y decidir cuándo integrar los cambios de arquitectura.

## 10. Próxima secuencia de trabajo

1. Aprobar y congelar el contrato común de plataforma v1 (proyectos, conversaciones, eventos, approvals, capabilities, memory y sync).
2. Definir los límites del Session Gateway y del Permission Broker sin implementarlos prematuramente.
3. Separar la futura capa móvil del overlay Desktop.
4. Reconciliar fuentes del dispositivo XT2523-2 y fijar el manifiesto de build.
5. Preparar CI móvil independiente del pipeline ISO.
6. Construir primero y probar sin flashear; después preparar el plan de validación de hardware.

## 11. Declaración de estado

- Auditoría documental de repositorio: **realizada**.
- Cambios de integración documentados: **en rama de trabajo**.
- Contratos comunes formales versionados con schemas: **pendiente**.
- ALPHA CORE funcional: **no demostrado**.
- Mobile AOSP build: **no iniciado**.
- Mobile boot en XT2523-2: **no probado**.
- Integración Desktop/Mobile real: **no implementada**.
