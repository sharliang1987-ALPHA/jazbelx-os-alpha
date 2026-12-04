# ALPHA OS Mobile — estrategia de sistema operativo nativo

**Estado:** arquitectura inicial / investigación de hardware  
**Primer dispositivo:** Motorola moto g05 XT2523-2  
**Nombre interno de dispositivo:** `lamul` (identificador de producto en README del árbol; el árbol compartido usa la ruta `device/motorola/lamu`; confirmar nomenclatura antes de fijar scripts)  
**Rama de trabajo:** `feature/alpha-mobile-v0.1`

## 1. Definición del producto

ALPHA OS Mobile es un **sistema operativo móvil nativo**, no una aplicación Android ni un panel que dependa de otro sistema operativo anfitrión.

Debe arrancar directamente en el dispositivo y proporcionar su propia experiencia de sistema: interfaz, servicios base, gestión de aplicaciones, seguridad, actualizaciones, conectividad, energía, almacenamiento e integración de ALPHA ASSISTANT.

La meta de compatibilidad es una plataforma común con una capa de adaptación por dispositivo (BSP/device configuration). No se promete una imagen universal para cualquier teléfono: cada modelo debe superar una matriz de compatibilidad y validación.

## 2. Estrategia de plataforma

- Base de sistema: AOSP y componentes Android Open Source compatibles, con evaluación de una base comunitaria de referencia cuando reduzca el trabajo de bring-up.
- Capa ALPHA: identidad visual, launcher/shell, configuración, servicios, asistente, políticas, actualizador y herramientas propias.
- Capa de dispositivo: kernel, device tree, vendor interface/blobs, HAL, particiones, firmware y configuración específica del modelo.
- Compatibilidad: mantener una base común y perfiles separados para teléfonos y tabletas.
- No depender de Google Mobile Services para arrancar el sistema esencial. Su eventual integración se evaluará por separado, con licencias y compatibilidad verificadas.

LineageOS se utilizará como referencia técnica y fuente de información del soporte de dispositivo, no como identidad ni producto final de ALPHA OS.

## 3. Primer perfil de hardware: Motorola moto g05

### Identificación confirmada por el propietario

| Campo | Valor |
|---|---|
| Fabricante / modelo comercial | Motorola moto g05 |
| Número de modelo | XT2523-2 |
| Codename de producto indicado por el árbol | `lamul` (el árbol compartido y la ficha Wiki también usan `lamu`; tratar como alias/nomenclatura pendiente de reconciliación) |
| SoC | MediaTek Helio G81 Extreme |
| RAM | 4 GB |
| Almacenamiento | 128 GB |
| Pantalla | 720 × 1604 |
| Android de fábrica reportado | Android 15 |
| Canal de software reportado | `attmx` |
| Número de compilación reportado | `WVTAS35.51-158-2` |
| Batería indicada en etiqueta | 5100 mAh (la ficha comunitaria indica 5200 mAh; prevalece la etiqueta física de esta unidad hasta verificar la discrepancia) |

No registrar IMEI, número telefónico, MAC, seriales ni otros identificadores personales en Git.

### Referencia técnica externa verificada

La ficha de LineageOS incluye expresamente XT2523-2 en la variante 3 del moto g05. La ficha YAML usa `lamu`, mientras que el README del árbol de dispositivo distingue al moto g05 con el nombre `lamul` y al g15/g15 power como `lamu`; por ello, no fijar el codename en scripts hasta reconciliar el alias y el árbol compartido. La ficha declara arquitectura ARM64, kernel 6.6, particiones A/B, método de instalación fastboot personalizado, partición de recovery `vendor_boot` y requisito de firmware Android 15 específico antes de instalar. La ficha consultada indica LineageOS 23.2 / Android 16 como versión actual del dispositivo.

Referencias:
- https://wiki.lineageos.org/devices/lamu/variant3/
- https://github.com/LineageOS/lineage_wiki/blob/main/_data/devices/lamu_variant3.yml

Estos datos son evidencia de que existe soporte comunitario para la familia y variante exacta; **no prueban todavía** que el bootloader de esta unidad de operador pueda desbloquearse, que el firmware `attmx` sea intercambiable o que todas las funciones estén validadas en esta unidad.

## 4. Riesgos y restricciones antes de instalar

1. No desbloquear bootloader, flashear, borrar particiones ni cambiar firmware durante la fase de identificación.
2. Confirmar elegibilidad de desbloqueo para el SKU/canal exacto. El canal `attmx` puede tener restricciones de operador; no asumir que el procedimiento genérico de Motorola aplica.
3. Identificar versión completa de compilación, región, estado de anti-rollback y firmware requerido por la guía exacta del dispositivo.
4. Obtener firmware oficial de recuperación para XT2523-2 / canal correcto y verificar checksum antes de cualquier modificación.
5. Preparar respaldo completo y procedimiento probado de restauración.
6. Verificar en una matriz funcional: arranque, pantalla/táctil, Wi-Fi, Bluetooth, SIM/datos, llamadas/VoLTE, audio/micrófonos, cámaras, GPS, sensores, huella, USB, carga, suspensión y consumo.
7. No usar imágenes, particiones ni instrucciones destinadas a variantes distintas sin evidencia explícita de compatibilidad.

## 5. Ruta de desarrollo

### Fase A — inventario sin modificar el teléfono
- Confirmar SKU XT2523-2 (completado por fotografía).
- Obtener versión completa de compilación y parches desde Ajustes.
- Consultar estado de bootloader mediante herramientas oficiales/lectura no destructiva, sin ejecutar desbloqueo.
- Confirmar firmware y restricciones del canal `attmx`.
- Registrar hardware sin datos personales.

### Fase B — laboratorio de compilación
- Estudiar los repositorios públicos de device tree, kernel y vendor asociados a `lamu`.
- Revisar licencias, procedencia, historial, ramas y correspondencia exacta con XT2523-2.
- Reproducir una compilación de referencia en entorno de CI/laboratorio antes de considerar el teléfono.
- Generar imágenes de prueba y checksums; no distribuir ni instalar todavía.

### Fase C — primer arranque controlado
- Solo después de superar las fases anteriores y disponer de recuperación comprobada.
- Seguir exclusivamente instrucciones específicas de XT2523-2 y firmware requerido.
- Probar primero arranque temporal/no destructivo si el dispositivo y su cadena de arranque lo permiten.
- No relockear el bootloader en una instalación modificada salvo procedimiento oficial y validado.

### Fase D — ALPHA OS Mobile
- Sustituir progresivamente la experiencia de referencia por la capa ALPHA.
- Mantener compatibilidad con el hardware validado.
- Separar componentes comunes de perfiles específicos.

### Fase E — Lenovo tablet
- Crear un perfil independiente para el modelo exacto de tableta Lenovo.
- Reutilizar núcleo, servicios y experiencia ALPHA; adaptar pantalla, entrada, energía, cámaras, sensores y firmware.
- No asumir compatibilidad por marca: se requiere modelo y variante exactos.

## 6. Criterios de aceptación del primer dispositivo

El moto g05 XT2523-2 se considera **perfil soportado por ALPHA OS** solo cuando:
- La compilación es reproducible y trazable a un commit.
- El arranque se valida sin errores críticos.
- Las funciones esenciales del teléfono pasan pruebas.
- Existe procedimiento documentado de recuperación.
- Actualización y rollback se prueban.
- No se filtran datos personales ni credenciales.
- El estado se registra con evidencia como «CI probado», «arranque validado» o «hardware validado», sin confundirlos.

## 7. Próximo dato necesario

La versión completa de compilación ya fue recibida: `WVTAS35.51-158-2`. Sigue pendiente comprobar en fuentes oficiales si corresponde al firmware requerido por la guía comunitaria para XT2523-2. La guía solo exige una versión específica de Android 15 y advierte que una versión incorrecta puede provocar fallos o daño; no asumir que cualquier Android 15 cumple. No compartir IMEI, número telefónico ni identificadores de SIM.
