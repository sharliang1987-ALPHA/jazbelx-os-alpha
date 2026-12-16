# ALPHA OS — Adaptación por factor de forma

Este documento cubre la adaptación de ALPHA OS Desktop (Debian) a escritorio, laptop y equipos convertibles. **La plataforma móvil no es una aplicación complementaria:** ALPHA MOBILE es un sistema operativo independiente basado en AOSP para teléfonos y tablets.

La arquitectura móvil completa, incluyendo ejecución APK, estrategia de Google Play/GMS, adaptación de hardware y enlace seguro con ALPHA AGENT de escritorio, está definida en:

- [ALPHA MOBILE OS Architecture](ALPHA-MOBILE-OS-ARCHITECTURE.md)

## Adaptación de ALPHA OS Desktop

El detector de capacidades Linux del escritorio aporta información local para ajustar:
- CPU, memoria, gráficos y aceleración;
- resolución, escala y pantallas;
- teclado, puntero y pantalla táctil;
- batería y conectividad.

El recolector es de solo lectura, no debe bloquear el arranque si algún dato falta y no debe recolectar identificadores únicos. La detección de capacidades no concede permisos para usar cámara, micrófono, ubicación ni otros sensores.

## Perfiles de escritorio

- **Desktop:** ventanas, teclado/ratón, multitarea y pantallas externas.
- **Laptop:** escritorio completo con políticas de batería, suspensión y energía.
- **Convertible:** cambio dinámico entre teclado/puntero y entrada táctil, con adaptación a rotación y cambios de tamaño.

## Límites

El perfil actual del repositorio es una primera base de inventario Linux; todavía no gobierna el layout del escritorio ni ajusta dinámicamente los servicios. No declarar la adaptación implementada hasta que el motor de perfiles esté conectado y tenga pruebas de hardware.

ALPHA MOBILE se desarrolla y valida como producto AOSP separado; no se deriva de la ISO Debian AMD64.
