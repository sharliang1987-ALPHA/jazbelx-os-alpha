# ALPHA OS — estado técnico verificado

**Corte:** 17 de diciembre de 2026  
**Rama:** `main`  
**Último commit validado por CI:** `30a0a5ef36cceee35b3074c2bb5a2255b1ba8c3f`

Este documento separa implementación, pruebas automatizadas y validación del producto. Un contrato o archivo presente no se considera una capacidad operativa.

## Evidencia reciente

| Evidencia | Resultado | Alcance |
|---|---|---|
| GitHub Actions `50135284442` | **Success** | Validación del código en el último commit indicado; incluye pruebas Python, BUILD ENGINE, adquisición, runtime Rust y overlay de escritorio. |
| GitHub Actions `49735284205` | **Success** | Construyó ALPHA OS 0.2, verificó SHA-256 y pasó arranque QEMU BIOS y UEFI. |
| Artefacto `jazbelx-os-alpha-0.2-iso` | Disponible al corte | 1,398,694,331 bytes; SHA-256 `f3f4be9b92c926303fae5591dc98f80a4115f0c208b37dfa68bebd535bfedd99`. |
| GitHub Actions `49717793689` | **Success** | Validación de configuración y carga de módulos Calamares en Debian Trixie; no ejecutó una instalación real. |

**Importante:** la ISO 0.2 se construyó desde el commit `3e62c095d9c5ecbe266ed93bee09057c8ce93034`, anterior al último commit de `main`. Por tanto, esa ISO es una candidata que sí pasó BIOS/UEFI en QEMU, pero no representa todavía el estado final del código actual. Debe reconstruirse y volver a probarse después de cerrar los bloqueos de integración.

## Inventario por subsistema

| Subsistema | Estado verificado | Lo que falta |
|---|---|---|
| Base Debian 13 / AMD64 | Overlay y configuración live-build presentes; preflight y validaciones automatizadas pasan. | Rebuild de la ISO desde el commit final y prueba física posterior a QEMU. |
| Escritorio / instalador | Openbox, LightDM, ALPHA branding y configuración Calamares integrados. CI de Calamares pasó. | Instalación real completa en disco y pruebas de recuperación del instalador. |
| ALPHA ASSISTANT | Aplicación de escritorio y cliente local integrados. | Validación end-to-end en la ISO actual; integración de capacidades aún no habilitadas (voz, navegador, visión y cloud). |
| ALPHA AGENT | API local, cola, workflows, broker de permisos y worker de una tarea; no hay fallback sin aislamiento. | Migrar del sandbox legado Bubblewrap al runtime nativo propio después de validarlo; pruebas end-to-end en el sistema instalado. |
| ALPHA MEMORY continua | Memoria SQLite del Agent, archivo/compactación y gateway Python incorporados. | Validar persistencia/restore en ISO actual y verificar límites de integración con el motor Rust. |
| ALPHA MEMORY Rust | Crate, CLI, migraciones, indexador y pruebas de biblioteca presentes. | No tiene `Cargo.lock` propio; CI no ejecuta su suite Rust; compilación offline, protocolo con binario y empaquetado siguen pendientes. |
| Isolation Runtime Rust | Preflight de solo lectura, framing, JSON estricto, transporte de un request, parsers UID/GID y resultado tipado; `cargo test --locked` pasa en CI. | Supervisor re-exec, PDEATHSIG, user namespace activo, mapas UID/GID verificados, timeout/reap, IPC autenticado, cgroups v2, mount/PID/network namespaces, seccomp, capabilities y pruebas negativas de kernel. |
| BUILD ENGINE | Registro TOML, validación de planes, hash de toolchain y runner fail-closed; pruebas Python pasan. | Toolchains offline, backend nativo, workspace efímero, límites efectivos, artefactos/provenance y recuperación. No ejecuta compilaciones. |
| Repository Acquisition | Validación de fuentes, allowlist, política DNS y coordinador de staging; pruebas unitarias pasan. | Transporte HTTPS real con IP fijada, TLS/SNI, control de redirects, Git/LFS/submódulos y almacenamiento. Descargas permanecen bloqueadas sin backend. |
| Update Engine | Descubre releases firmadas, valida manifiesto/CI/hash y extrae a staging. La credencial ahora rechaza symlinks y los redirects no reenvían bearer tokens; pruebas nuevas pasan en CI. | Publicador de bundles, provisioning de trust root/credencial, verificación de compatibilidad e integración, activación transaccional, rollback, migraciones y continuidad de identidad. Activación sigue deshabilitada. |
| Integración móvil | Arquitectura y requisitos documentados. | Implementación y validación real en teléfono/tablet; APK y compatibilidad Android no están acreditados por esta ISO AMD64. |

## Bloqueos que impiden declarar ALPHA lista

1. Implementar y probar el supervisor real del Isolation Runtime. El preflight y los parsers no prueban aislamiento del kernel.
2. Completar las puertas de aislamiento: namespaces, cgroups v2 delegados, seccomp, no_new_privs, drop de capabilities, rootfs/workspace y cleanup/recovery.
3. Conectar BUILD ENGINE y ALPHA AGENT al mismo runtime nativo; no crear runtimes paralelos ni habilitar fallback host.
4. Completar pruebas y empaquetado de ALPHA MEMORY Rust con lockfile revisado y build offline reproducible.
5. Completar el transporte nativo de adquisición de repositorios.
6. Completar el ciclo transaccional del Update Engine antes de permitir instalación automática.
7. Rehacer la ISO desde el commit final y volver a validar checksum, medio, BIOS y UEFI en QEMU; después probar hardware físico compatible.

## Política de seguridad y entrega

- No Docker ni dependencia obligatoria de Docker.
- No ejecutar compilaciones o código no confiable en el host.
- No habilitar BUILD ENGINE por tener un plan válido o un preflight positivo.
- No declarar disponible una capacidad que solo tenga especificación o pruebas unitarias.
- No activar actualizaciones automáticas hasta tener rollback e identidad/datos preservados y probados.
- No distribuir una ISO nueva hasta que el artefacto corresponda al commit final y pase todas las pruebas de arranque.

