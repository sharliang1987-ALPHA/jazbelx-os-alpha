# ALPHA OS 0.1

Sistema operativo de escritorio de **Jazbelx Labs** basado en Debian 13 Trixie / AMD64.

**ALPHA OS** es el nombre del producto. **by Jazbelx Labs** es la firma de autoría y desarrollo. No usar JAZBELX OS como nombre del sistema.

El código fuente upstream se incorpora como `jazbelx-os-alpha-0.1.zip` en la raíz. GitHub Actions construye la ISO en un runner Ubuntu; no usa la PC Pentium del usuario.

Estado: primera aplicación ejecutable de ALPHA ASSISTANT incorporada al overlay; validación CI/ISO en curso. La ISO y la integración real con Jan aún no están verificadas.

## Arquitectura y contratos

- [Arquitectura de plataforma Alpha](docs/ALPHA-PLATFORM-ARCHITECTURE.md)
- [Mapa maestro de integración y hoja de ruta](docs/ALPHA-INTEGRATION-ROADMAP.md)
- [Contrato de ALPHA ASSISTANT](alpha-layer/contracts/assistant-platform.md)
- [Implementación inicial de ALPHA ASSISTANT v0.1](alpha-layer/contracts/alpha-assistant-v0.1.md)
- [Integración ALPHA ↔ JAZBELX CLOUD](alpha-layer/contracts/jazbelx-cloud-integration.md)
- [Auditoría de integración Desktop ↔ Mobile](docs/ALPHA-CROSS-PLATFORM-INTEGRATION-AUDIT.md)
- [ALPHA PLATFORM CONTRACTS v1](alpha-layer/contracts/v1/README.md)
- [Estrategia de ALPHA OS Mobile y perfil Motorola](docs/ALPHA-MOBILE-DEVICE-STRATEGY.md)
- [Investigación técnica Motorola moto g05 XT2523-2](docs/research/MOTO-G05-XT2523-2-RESEARCH.md)

La integración con Cloud es documental y permanece desactivada hasta que Cloud Control API, identidad, permisos y pruebas de seguridad estén implementados.
