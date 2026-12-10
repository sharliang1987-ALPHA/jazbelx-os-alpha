# ALPHA MEMORY — estado de compilación e integración

Fecha de revisión: 2026-12-10  
Rama: `maintenance/alpha-stabilization`

## Estado comprobado en el repositorio

- El crate Rust contiene una biblioteca y un binario `alpha-memory`.
- El binario usa un protocolo JSON por stdin/stdout; no abre puertos TCP.
- La interfaz de escritorio incluye un cliente Python y una ventana para guardar, buscar y eliminar recuerdos de forma explícita.
- La interfaz no persiste automáticamente el historial del chat.
- El paquete de escritorio actual incluye Python y Tk, pero no instala Rust/Cargo ni el ejecutable `/usr/bin/alpha-memory`.
- No se encontró `Cargo.lock`, directorio `vendor/` ni hook de live-build que compile e instale el binario.
- No se ejecutó compilación Rust, pruebas unitarias ni arranque de ISO durante esta revisión.

## Bloqueo de integración

No se debe presentar ALPHA MEMORY como funcional en la ISO mientras falte el ejecutable. Tampoco se debe añadir un hook que dependa de descargar crates durante la construcción sin fijar versiones y validar la cadena de suministro.

La integración reproducible requiere, como mínimo:

1. Generar y revisar `Cargo.lock` con una versión de Cargo compatible.
2. Fijar el origen y checksum de dependencias; preferir vendor reproducible o paquetes Debian verificados.
3. Definir una compilación AMD64 reproducible para Debian 13, sin dejar Rust/Cargo en el sistema final.
4. Instalar el binario en `/usr/bin/alpha-memory` con permisos correctos.
5. Verificar permisos y protección contra enlaces simbólicos de `~/.local/share/alpha-os` y del archivo SQLite.
6. Ejecutar pruebas del protocolo (init/save/search/delete), pruebas Rust y validación de la imagen resultante.

## Restricciones operativas

- No usar GitHub Actions ni iniciar builds/reruns: el usuario solicitó detener el consumo de cuota.
- No modificar `main` ni producción.
- No afirmar que la ISO arranca en BIOS/UEFI hasta ejecutar ambas pruebas.
- Mantener el comportamiento de consentimiento explícito: ninguna exploración de carpetas ni guardado automático.
