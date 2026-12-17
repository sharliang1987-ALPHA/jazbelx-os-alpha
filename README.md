# ALPHA OS 0.1

Sistema operativo de escritorio de **Jazbelx Labs** basado en Debian 13 Trixie / AMD64.

**ALPHA OS** es el nombre del producto. **by Jazbelx Labs** es la firma de autoría y desarrollo. No usar JAZBELX OS como nombre del sistema.

El código fuente upstream se incorpora como `jazbelx-os-alpha-0.1.zip` en la raíz. GitHub Actions construye la ISO en un runner Ubuntu; no usa la PC Pentium del usuario.

Estado: overlay con ALPHA ASSISTANT, ALPHA AGENT local, memoria continua SQLite, workflows con aprobación, importación de snapshots públicos de GitHub y análisis estático. La candidata ALPHA OS 0.2 se construyó y pasó checksum y arranque BIOS/UEFI en QEMU en el commit `3e62c095`; el `main` actual avanzó después de esa imagen, por lo que falta reconstruir y validar la ISO final desde el commit actualizado. Jan no se ha validado end-to-end en hardware.

## Arquitectura y contratos

- [Arquitectura de plataforma Alpha](docs/ALPHA-PLATFORM-ARCHITECTURE.md)
- [Mapa maestro de integración y hoja de ruta](docs/ALPHA-INTEGRATION-ROADMAP.md)
- [Estado técnico verificado y bloqueos actuales](docs/ALPHA-CURRENT-STATUS.md)
- [Contrato de ALPHA ASSISTANT](alpha-layer/contracts/assistant-platform.md)
- [Implementación inicial de ALPHA ASSISTANT v0.1](alpha-layer/contracts/alpha-assistant-v0.1.md)
- [Integración ALPHA ↔ JAZBELX CLOUD](alpha-layer/contracts/jazbelx-cloud-integration.md)

La integración con Cloud es documental y permanece desactivada hasta que Cloud Control API, identidad, permisos y pruebas de seguridad estén implementados.


## Estado de la primera ISO

- La inferencia local usa la API compatible con OpenAI de Jan en loopback. Jan y los modelos no se incluyen ni descargan automáticamente; deben instalarse y configurarse aparte.
- La memoria continua de conversaciones y operaciones usa SQLite y archivos semanales comprimidos con verificación SHA-256.
- El motor Rust curado ALPHA MEMORY sigue siendo opcional y no se empaqueta en esta primera imagen; falta generar y revisar Cargo.lock y validar su build offline. La memoria continua del Agent no depende de ese binario.
- Voz, control de navegador, percepción de imágenes, sincronización móvil y proveedores cloud no están habilitados.
- La ISO solo se considerará lista después de ejecutar las pruebas, construir el medio, verificar SHA-256 y completar arranque BIOS y UEFI en QEMU.
