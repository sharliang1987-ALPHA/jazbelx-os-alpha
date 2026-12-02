# JAZBELX OS Alpha 0.1

Repositorio privado de construcción de JAZBELX OS Alpha para Debian 13 Trixie / AMD64.

El código fuente del proyecto se incorporará como `jazbelx-os-alpha-0.1.zip` en la raíz. El workflow de GitHub Actions lo extrae y construye la ISO en un runner Ubuntu; no usa la PC Pentium del usuario.

Estado: infraestructura de compilación preparada; ISO pendiente de ejecutar y verificar.

## Arquitectura y contratos

- [Arquitectura de plataforma Alpha](docs/ALPHA-PLATFORM-ARCHITECTURE.md)
- [Mapa maestro de integración y hoja de ruta](docs/ALPHA-INTEGRATION-ROADMAP.md)
- [Contrato de ALPHA ASSISTANT](alpha-layer/contracts/assistant-platform.md)
- [Integración ALPHA ↔ JAZBELX CLOUD](alpha-layer/contracts/jazbelx-cloud-integration.md)

La integración con Cloud es documental y permanece desactivada hasta que Cloud Control API, identidad, permisos y pruebas de seguridad estén implementados.
