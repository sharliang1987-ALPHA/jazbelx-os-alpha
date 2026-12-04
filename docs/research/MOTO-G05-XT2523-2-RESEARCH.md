# Investigación técnica — Motorola moto g05 XT2523-2

**Fecha de investigación:** 2026-12-03  
**Proyecto:** ALPHA OS Mobile  
**Estado:** investigación documental; no se ha compilado ni instalado ninguna imagen.

## 1. Identidad del dispositivo

Datos recibidos en fotografías del propietario:

- Modelo comercial: Motorola moto g05.
- SKU: XT2523-2.
- SoC: MediaTek Helio G81 Extreme.
- RAM: 4 GB.
- Almacenamiento: 128 GB.
- Pantalla: 720 × 1604.
- Android instalado: 15.
- Canal: `attmx`.
- Compilación: `WVTAS35.51-158-2`.
- Batería: etiqueta del dispositivo indica 5100 mAh.

No almacenar IMEI, número telefónico, MAC, seriales ni datos de SIM.

## 2. Soporte de referencia y nomenclatura

La variante 3 de la ficha de LineageOS incluye expresamente XT2523-2, XT2523-3, XT2523-4, XT2523-5, XT2523-9, XT2523-10 y XT2523-11. La ficha indica ARM64, Android 15 como firmware requerido, kernel 6.6, particiones A/B y recovery en `vendor_boot`.

Fuentes:
- Ficha de dispositivo: https://github.com/LineageOS/lineage_wiki/blob/main/_data/devices/lamu_variant3.yml
- Guía de instalación variante 3: https://wiki.lineageos.org/devices/lamu/install/variant3/

**Hallazgo de nomenclatura:** el YAML de Wiki llama al dispositivo `lamu`, pero el README del repositorio oficial `android_device_motorola_lamu` distingue al moto g05 con codename `lamul` y al moto g15/g15 power con `lamu`. El árbol y la ruta de compilación son compartidos. No fijar codename en automatizaciones hasta reconciliar esta nomenclatura. No confundir nombres de marketing, variante YAML y nombre de producto del árbol.

Fuente del árbol:
- https://github.com/LineageOS/android_device_motorola_lamu
- Rama consultada: `lineage-24.0`
- README consultado directamente: identifica moto g05 como `lamul`, SoC MT6769, RAM 4/8 GB, eMMC 5.1 y modelos XT2523-*.
- `BoardConfig.mk`: integra el árbol común MT6768, configura kernel 6.6, DTBO separado y módulos del kernel.

## 3. Componentes de software disponibles

Repositorios públicos consultados:
- Device tree: https://github.com/LineageOS/android_device_motorola_lamu
- Common device tree: https://github.com/LineageOS/android_device_motorola_mt6768-common
- Kernel manifest: https://github.com/LineageOS/android_kernel_motorola_lamu_manifest
- Vendor blobs: https://github.com/TheMuppets/proprietary_vendor_motorola_lamu

El manifiesto de kernel en rama `lineage-24.0` usa base Android 15 / kernel común 6.6 y declara repositorios de módulos Motorola y MediaTek. El BoardConfig del dispositivo utiliza artefactos de kernel 6.6 y módulos precompilados en el árbol de kernels. Esto es una referencia de build de LineageOS, no evidencia de que un build propio de ALPHA OS ya funcione.

Los vendor blobs son componentes propietarios; antes de redistribuirlos o incorporarlos a una imagen ALPHA hay que revisar licencia, procedencia y derechos de uso. Mantenerlos fuera de repositorios ALPHA hasta resolverlo.

## 4. Firmware: bloqueo de seguridad

La guía de instalación consultada exige un firmware stock específico de Android 15 y advierte que usar firmware más nuevo o más antiguo que el requerido puede impedir instalación, causar fallos o dañar el dispositivo. La guía no basta por sí sola para demostrar que la compilación de esta unidad, `WVTAS35.51-158-2`, es exactamente la requerida.

El canal reportado por el teléfono es `attmx`. No se ha encontrado una fuente oficial que mapee de forma concluyente esta cadena de compilación y canal a un paquete exacto recuperable para esta unidad. No asumir que paquetes RETAIL, RETLA, RETMX, TIGO o TELCEL son intercambiables.

**Decisión:** no descargar ni flashear firmware todavía. Obtener una fuente oficial de Motorola/Rescue and Smart Assistant y comprobar SKU, canal, versión, anti-rollback y checksum. No usar paquetes de terceros como base de recuperación sin validación.

## 5. Bootloader

La guía de LineageOS remite a un procedimiento externo de XDA para desbloqueo. La investigación secundaria describe un método comunitario no oficial para esta familia, no el flujo habitual de desbloqueo Motorola. No hay evidencia suficiente para afirmar que la unidad `attmx` pueda desbloquearse de forma segura o que el método aplique sin modificaciones.

El desbloqueo puede borrar los datos. No ejecutarlo en este proyecto hasta:
1. Confirmar elegibilidad del SKU/canal.
2. Disponer de respaldo completo.
3. Obtener firmware oficial de recuperación exacto y checksum.
4. Tener un entorno Linux/ADB/Fastboot controlado.
5. Aprobar explícitamente el riesgo y la pérdida de datos.

No ejecutar exploit, parchear preloader, escribir particiones ni usar herramientas de desbloqueo en esta etapa.

## 6. Guía de instalación como fuente de riesgos, no como plan de ejecución

La guía LineageOS indica:
- Requiere un ordenador con ADB y Fastboot.
- Requiere USB debugging.
- Exige comprobar que llamadas y SMS funcionen en el sistema original antes de instalar.
- Requiere Android 15 específico.
- Advierte que desbloquear bootloader puede borrar todos los datos.
- La secuencia modifica particiones `boot`, `dtbo` y `vendor_boot`, y posteriormente formatea datos.

Por tanto, la guía no es una tarea para ejecutar ahora. Se usa únicamente para comprender la arquitectura de arranque y las dependencias del dispositivo.

## 7. Discrepancias a resolver

- La etiqueta fotografiada indica batería 5100 mAh; las fuentes comunitarias consultadas listan 5200 mAh. Registrar el valor de la etiqueta para esta unidad y no sustituirlo por el dato genérico.
- La Wiki denomina `lamu` a la variante; el README del árbol distingue moto g05 como `lamul`. Mantener ambos como nomenclatura pendiente de reconciliación.
- La compilación `WVTAS35.51-158-2` y el canal `attmx` no están todavía vinculados a un paquete oficial de firmware exacto.
- La disponibilidad de árbol, kernel y blobs no equivale a compatibilidad validada de llamadas, VoLTE, cámaras, sensores, cifrado, OTA o recuperación en esta unidad.

## 8. Próximas tareas seguras

1. Revisar historial, ramas y dependencias del device tree y kernel.
2. Comparar la documentación de la variante 3 con el README y build files.
3. Preparar un manifiesto de fuentes ALPHA con licencias y revisiones fijas.
4. Definir un pipeline de compilación reproducible en infraestructura Linux x86_64; no asumir que el Motorola puede compilar AOSP localmente.
5. Diseñar una prueba de build sin flasheo y conservar artefactos con checksum.
6. Investigar firmware oficial exacto para canal `attmx`.
7. Esperar al siguiente periodo de trabajo del propietario para cualquier lectura adicional del teléfono.

## 9. Estado actual

- Identidad física del dispositivo: **confirmada por fotografía**.
- Variante en Wiki LineageOS: **incluida expresamente**.
- Árbol de dispositivo y manifiesto de kernel: **localizados y revisados documentalmente**.
- Firmware exacto compatible con `WVTAS35.51-158-2`: **no confirmado**.
- Desbloqueo de bootloader para unidad `attmx`: **no confirmado**.
- Build ALPHA OS: **no iniciado**.
- Arranque en hardware: **no probado**.
- Recuperación y rollback: **no preparados**.
