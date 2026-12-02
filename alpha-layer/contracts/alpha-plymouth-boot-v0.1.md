# ALPHA OS — contrato de arranque Plymouth v0.1

## Fuente visual
- El MP4 aprobado por el propietario es el maestro inmutable.
- La secuencia se deriva a PNG indexado para el plugin script de Plymouth.
- Salida objetivo: 1280x720, 30 FPS, relación de aspecto preservada con bandas si hicieran falta.
- El orden de fotogramas y la duración del clip deben mantenerse.

## Límites técnicos
- Plymouth reproduce la secuencia visual; no reproduce la pista AAC del MP4.
- El audio permanece en el archivo maestro, sin alterarlo.
- La conversión no modifica el MP4 fuente.
- No se activa el tema en la ISO hasta que estén disponibles los fotogramas, se valide el script Plymouth y pasen pruebas BIOS y UEFI en QEMU.

## Seguridad de compilación
- No descargar fuentes de video desde URLs externas durante el build.
- El pipeline debe fallar claramente si se solicita el tema animado y faltan los activos.
- El tema está sujeto a validación visual; el video maestro se conserva como rollback.
