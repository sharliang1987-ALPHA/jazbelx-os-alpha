# ALPHA OS — Release Gate

**Objetivo:** publicar una ISO AMD64 instalable de ALPHA OS 0.1 con evidencia verificable. Un commit o un ZIP de código fuente no satisface esta puerta.

## Estado al 10 de diciembre de 2026

| Área | Estado | Evidencia requerida |
|---|---|---|
| Fuente upstream | Presente | ZIP original y manifiesto SHA-256 |
| Capa de producto | En rama de estabilización | Revisión estática; todavía no equivale a validación runtime |
| Escritorio Openbox / LightDM | Configurado en overlay | Arranque real y captura del escritorio |
| ALPHA ASSISTANT | Código e interfaz presentes | Abrir app y probar respuesta con proveedor local configurado |
| ALPHA MEMORY | No integrado en runtime | Compilar binario, instalarlo y probar init/save/search/delete |
| ISO AMD64 | No generada/verificada en este estado | Archivo ISO real, tamaño, tipo y SHA-256 |
| BIOS | No verificado | Arranque QEMU/VM y evidencia de sesión |
| UEFI | No verificado | Arranque QEMU/VM con firmware UEFI y evidencia de sesión |
| GitHub Release | No publicada | Release versionada con ISO y checksum |

## Restricciones de ejecución

- No ejecutar GitHub Actions, reruns ni builds remotos mientras la cuota permanezca agotada y el usuario no autorice otra solución.
- No modificar `main`, el ZIP original ni producción.
- No presentar logs, configuración o un artefacto de diagnóstico como ISO instalable.
- No anunciar BIOS/UEFI como compatibles sin pruebas reales de ambos modos.

## Secuencia obligatoria para publicar

1. Preparar un entorno de construcción AMD64 disponible y autorizado, sin activar Actions ni generar cargos.
2. Construir ALPHA MEMORY con dependencias fijadas y verificables; instalar el binario en `/usr/bin/alpha-memory`.
3. Ejecutar pruebas de Rust y pruebas de protocolo `init_project`, `save`, `search` y `delete`.
4. Construir la ISO desde la fuente upstream íntegra, aplicando la capa `alpha-layer/`.
5. Validar el root filesystem, el contenido del medio, el checksum y el arranque BIOS y UEFI.
6. Crear una GitHub Release con la ISO, su SHA-256, notas de versión y limitaciones conocidas.

## Criterio de salida

La versión solo puede llamarse **publicada** cuando existe una GitHub Release accesible con una ISO no vacía y su checksum, y las evidencias de arranque BIOS/UEFI están archivadas. Si una prueba falla o no se ejecuta, se debe declarar explícitamente; no se sustituye por una afirmación de éxito.
