# ALPHA OS 0.1

Sistema operativo de **Jazbelx Labs**. La primera línea de implementación es escritorio Debian 13 Trixie / AMD64.

**ALPHA OS** es el nombre del producto. **by Jazbelx Labs** es la firma de autoría y desarrollo. No usar JAZBELX OS como nombre del sistema.

El código fuente upstream se conserva como `jazbelx-os-alpha-0.1.zip` en la raíz. La capa versionada del producto se mantiene en `alpha-layer/` y se aplica sobre esa fuente durante la preparación de la compilación.

La dirección de producto aprobada es una **plataforma única, multidispositivo y adaptable**. Desktop, Mobile y Tablet son objetivos de plataforma con adaptadores y artefactos específicos cuando el hardware lo exija; no son sistemas independientes ni aplicaciones separadas. La base móvil requiere port y validación por dispositivo. Consulta [ADR-001 — Plataforma unificada y adaptable](docs/ADR-001-UNIFIED-ALPHA-PLATFORM.md).

## Estado de publicación

Este repositorio todavía **no contiene una ISO final publicada**. La existencia de código, scripts o commits no significa que exista un sistema instalable.

- GitHub Actions permanece desactivado por decisión operativa; no iniciar builds ni reruns.
- El workflow histórico de ISO solo guarda un artefacto temporal de Actions cuando termina correctamente; no crea por sí mismo una GitHub Release.
- No declarar compatibilidad BIOS/UEFI hasta validar el medio y completar pruebas de arranque en ambos modos.
- ALPHA MEMORY tiene código fuente e interfaz, pero su binario Rust aún no está compilado ni instalado en la imagen.
- No considerar ALPHA MEMORY operativo hasta verificar compilación, protocolo y persistencia en el sistema arrancado.

La puerta de publicación y sus evidencias obligatorias están definidas en [RELEASE-GATE.md](docs/RELEASE-GATE.md).

## Arquitectura y contratos

- [ADR-001 — Plataforma unificada y adaptable](docs/ADR-001-UNIFIED-ALPHA-PLATFORM.md)
- [Contrato del motor de interfaz adaptable](docs/ALPHA-ADAPTIVE-EXPERIENCE.md)
- [Arquitectura de plataforma Alpha](docs/ALPHA-PLATFORM-ARCHITECTURE.md)
- [Arquitectura de compatibilidad de hardware](docs/COMPATIBILITY-ARCHITECTURE.md)
- [Mapa maestro de integración y hoja de ruta](docs/ALPHA-INTEGRATION-ROADMAP.md)
- [Contrato de ALPHA ASSISTANT](alpha-layer/contracts/assistant-platform.md)
- [Implementación inicial de ALPHA ASSISTANT v0.1](alpha-layer/contracts/alpha-assistant-v0.1.md)
- [Integración ALPHA ↔ JAZBELX CLOUD](alpha-layer/contracts/jazbelx-cloud-integration.md)

La integración con Cloud es documental y permanece desactivada hasta que Cloud Control API, identidad, permisos y pruebas de seguridad estén implementados.
