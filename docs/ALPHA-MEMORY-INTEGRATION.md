# ALPHA MEMORY — integración en JAZBELX OS Alpha

## Qué se incorpora
- Motor Rust local con SQLite/FTS5, migración, consentimiento por raíz, indexador seguro y extractor estructural.
- Protocolo stdio JSON v1 con límites de trama, correlación de solicitudes y operaciones por proyecto.
- Cliente Python de escritorio que ejecuta únicamente `/usr/bin/alpha-memory`, sin shell ni red.
- Ventana ALPHA MEMORY accesible desde ALPHA ASSISTANT para guardar, buscar y eliminar recuerdos explícitamente.
- Pruebas de esquema, protocolo y contrato de integración.
- Scripts de compilación offline AMD64 y colocación del binario en el overlay live-build.

## Límites funcionales actuales
La ventana guarda recuerdos explícitos en el proyecto local `personal`. No guarda automáticamente el chat, no indexa carpetas por sí sola y no inyecta automáticamente resultados de memoria en las respuestas del modelo. El indexador y extractor Rust existen como componentes de biblioteca, pero el CLI actual solo expone `init_project`, `save`, `search` y `delete`; el flujo de consentimiento/indexación todavía no está conectado a la interfaz.

ALPHA MEMORY es opcional: si el binario no está instalado, el escritorio y ALPHA ASSISTANT deben seguir iniciando; la ventana informa que el motor no está disponible.

## Compilación e instalación local
No se incluye un `Cargo.lock` porque no se ha generado y revisado con Cargo real. No se debe inventar. En un host Linux AMD64 con Rust instalado y dependencias ya almacenadas en caché:
1. Generar y revisar `alpha-layer/alpha-memory/Cargo.lock` una sola vez con Cargo.
2. Ejecutar `bash scripts/build-alpha-memory-offline.sh /tmp/alpha-memory-stage`.
3. Extraer el árbol de live-build original y ejecutar `bash scripts/install-alpha-memory-overlay.sh /tmp/alpha-memory-stage /ruta/al/jazbelx-os-alpha/build`.
4. Confirmar que existe `build/config/includes.chroot/usr/bin/alpha-memory`, es ejecutable y su ELF es x86_64.
5. Construir y probar la ISO localmente; verificar BIOS y UEFI.

El script falla cerrado si falta el lockfile o el caché offline. No instala Rust/Cargo en la ISO final y no descarga dependencias.

## Estado de validación
Código incorporado a `main`; compilación Rust, pruebas Rust, protocolo real con binario, ISO y arranque BIOS/UEFI siguen pendientes de ejecución. No se declara ALPHA MEMORY plenamente funcional en la ISO hasta cerrar esas pruebas.
