# ALPHA OS — ingeniería de componentes y línea base de integración

Estado: decisiones de arquitectura para implementación incremental. No autoriza cambios en `main`, producción ni ISO.

## 1. Identidad y objetivo

El producto del repositorio se denomina **ALPHA OS**; JAZBELX Labs es su autor y desarrollador. JAZBELX OS se mantiene como nombre del ecosistema/plataforma en conversaciones de arquitectura, sin cambiar la identidad de producto registrada en el repositorio.

Objetivo: convertir ALPHA OS en un sistema de escritorio coherente, offline-first para funciones esenciales, con asistente híbrido local/remoto, memoria local con consentimiento, seguridad por capacidades y recuperación verificable.

## 2. Decisiones adoptadas

| Área | Decisión para ALPHA OS | Fundamento |
|---|---|---|
| Base | Debian 13 Trixie AMD64 inicialmente; no mezclar repositorios ni paquetes base Ubuntu/Debian | Compatibilidad, ecosistema y mantenimiento |
| Kernel/servicios | Reutilizar Linux, systemd, udev, firmware y controladores de Debian | No mantener un kernel propio en la primera entrega |
| Escritorio MVP | Mantener la sesión actual Openbox/LightDM hasta completar pruebas de hardware; evaluar Wayland como migración separada | Evitar romper el arranque y la ISO por un cambio de compositor |
| Interfaz propia | ALPHA Shell progresivo: launcher, panel, actividad, ajustes y bienvenida propios; no escribir aún un compositor propio | La identidad de producto no exige reimplementar KMS/Wayland |
| Apps | Flatpak/portals cuando estén disponibles; aplicaciones del sistema por APT firmado; no conceder permisos amplios por defecto | Aislamiento y control de recursos |
| Sandboxing | Evaluar bubblewrap + seccomp + Landlock + namespaces/cgroups; política deny-by-default para herramientas del agente | Defensa en profundidad |
| Permisos | Permission Broker central, acciones tipadas, alcance mínimo, caducidad, aprobación y auditoría | El modelo nunca ejecuta shell privilegiado directamente |
| Actualizaciones | APT firmado con staging, verificación, mantenimiento de kernel anterior y recuperación documentada en MVP; prototipo A/B/OSTree en laboratorio separado | No introducir rpm-ostree en Debian ni prometer atomicidad inexistente |
| Configuración | Manifiesto declarativo versionado de paquetes, servicios, overlays y opciones; construir desde entorno Debian limpio | Reproducibilidad |
| IA | Model Router con backend local opcional (Jan/llama.cpp) y proveedores remotos opt-in; credenciales en almacén del SO | Arquitectura híbrida y autonomía local gradual |
| Memoria | ALPHA MEMORY como servicio Rust separado; cliente por API versionada; no acceso directo UI/assistant a SQLite | Aislamiento y procedencia |
| Arquitecturas | AMD64 primero; ARM64 como perfil posterior con matriz por dispositivo, no una ISO genérica prometida | Compatibilidad real |
| Telemetría | Local, mínima y opt-in; logs sin prompts, tokens ni contenido privado | Privacidad |

## 3. Aprendizajes externos y límites de adopción

### LordOS
Estudiar: separación de capas, interfaz sin ejecución arbitraria, broker de permisos, sandbox de apps, firewall por aplicación, helpers aislados para parsers y política de dependencias.
No adoptar sin auditoría: compositor propio, servidor gráfico propio, firewall/kernel hooks, vault, código de red o instalador. LordOS se declara beta; la documentación y la versión exacta deben revisarse antes de cada comparación.
Fuente: https://lordos.org/paper/ y https://github.com/lordbasex/LordOS

### Fedora Silverblue / rpm-ostree
Aprendizaje: despliegues de sistema como unidad, rollback y apps desacopladas del host.
Límite: no instalar rpm-ostree sobre nuestra base Debian. Hacer un prototipo separado con OSTree o una estrategia A/B compatible con Debian y medir complejidad, almacenamiento, boot y recuperación.
Fuente: https://fedoraproject.org/atomic-desktops/silverblue/

### NixOS
Aprendizaje: configuración declarativa, generaciones y rollback reproducible.
Adopción: manifiesto declarativo para describir nuestra construcción; evaluar Nix solo como herramienta de build/laboratorio, no como sustitución inmediata de Debian.
Fuente: https://wiki.nixos.org/wiki/NixOS

### Qubes OS
Aprendizaje: aislamiento por dominios y asumir que cualquier aplicación puede ser comprometida.
Límite: la virtualización completa por aplicación tiene alto costo de RAM/CPU y no es requisito del MVP. Aplicar aislamiento proporcional: procesos, namespaces, seccomp, Landlock y VMs para tareas de alto riesgo cuando el hardware lo permita.
Fuente: https://www.qubes-os.org/doc/QubesArchitecture/

### Debian
Adopción: conservar base estable, paquetes firmados, herramientas de instalación y amplia compatibilidad. Mantener seguimiento de ciclo de soporte y avisos de seguridad.
Fuente: https://www.debian.org/releases/stable/

## 4. Arquitectura objetivo por fronteras

```text
ALPHA OS
├── Debian base / Linux / systemd / drivers
├── Alpha Session (LightDM + sesión actual; Wayland se evalúa aparte)
├── Alpha Shell (launcher, panel, actividad, settings)
├── Alpha App Layer
│   ├── APT firmado: componentes del sistema
│   ├── Flatpak + portals: aplicaciones aisladas
│   └── Sandboxed Helpers: parsers y tareas no confiables
├── Security Plane
│   ├── Permission Broker
│   ├── Policy Engine (deny by default)
│   ├── Process Sandbox (Landlock/seccomp/namespaces/cgroups)
│   ├── Secret Store
│   └── Audit Log
├── ALPHA ASSISTANT
│   ├── Session Gateway
│   ├── Model Router (local/remoto)
│   ├── Tool Broker (sin shell directo)
│   └── ALPHA MEMORY Client
├── ALPHA MEMORY Service (Rust, SQLite/FTS5, offline)
└── Update & Recovery
    ├── Signed package metadata
    ├── staged updates
    ├── known-good kernel/boot entry
    └── recovery/rollback tests
```

Los módulos se comunican mediante contratos versionados. Ningún agente tiene privilegios administrativos por defecto. Toda acción con efectos laterales se valida en el broker; las operaciones destructivas, privilegiadas, publicación y despliegue requieren aprobación explícita.

## 5. Integración priorizada para llegar a un sistema utilizable

### P0 — Estabilizar la plataforma que ya existe
1. Verificar constructor en Debian 13 limpio, no mezclar host Ubuntu con root Debian.
2. Congelar manifiesto de paquetes, servicios, overlays y hashes de artefactos.
3. Resolver arranque BIOS y UEFI y la pantalla negra del greeter antes de agregar nuevos servicios.
4. Validar instalación, primer usuario, red, audio, suspensión, apagado y recuperación en QEMU.
5. Mantener ALPHA ASSISTANT disponible aunque Jan/modelo no esté activo.

### P1 — Seguridad operativa
1. Permission Broker mínimo con registro de herramientas y esquemas tipados.
2. Ejecución de herramientas como usuario sin privilegios.
3. Sandbox por herramienta y rutas permitidas.
4. Secret Store del sistema; nunca variables ni claves en Git/ISO/logs.
5. Registro de auditoría local y revocación de permisos.
6. Tests de abuso: path traversal, symlinks, prompt injection, shell metacharacters, env leakage y agotamiento de recursos.

### P2 — Memoria y modelos
1. Cerrar API local versionada de ALPHA MEMORY y autenticación loopback.
2. Cliente del Assistant con fallback cuando Memory no esté disponible.
3. Integrar FTS/procedencia y operaciones de decisión con consentimiento.
4. Model Router con interfaz común para Jan/llama.cpp y proveedores remotos opt-in.
5. Streaming, cancelación, límites de contexto, timeouts y medición de recursos.
6. No indexar proyectos hasta que permisos, rutas, secretos, revocación y pruebas dinámicas estén aprobados.

### P3 — Experiencia y distribución
1. Completar launcher, panel, settings, explorador, bienvenida y centro de actividad.
2. Aplicaciones aisladas mediante Flatpak/portals donde sea viable.
3. Actualizador con verificación de firmas, staging y procedimiento probado de rollback.
4. Perfiles Lite y AI con detección de hardware y límites explícitos.
5. Paquete/ISO solo tras CI, pruebas QEMU BIOS/UEFI y pruebas físicas.

### P4 — Expansión
ARM64 por dispositivo, VM/OVA, sincronización cifrada opt-in y aislamiento VM para cargas de riesgo alto.

## 6. Puertas de calidad obligatorias

- Build reproducible y artefactos identificados por SHA-256.
- SBOM y registro de licencias por release.
- Dependencias fijadas; análisis de vulnerabilidades y avisos upstream.
- CI: tests, lint, pruebas de contrato, pruebas de instalación/arranque.
- Pruebas de rollback y recuperación antes de actualizar producción.
- Sin cambios a ISO/producción desde ramas de investigación.
- Una función solo se marca implementada si hay código ejecutable, pruebas y evidencia; documentos, scaffolds y accesos .desktop no cuentan.
- No descargar modelos ni instalar dependencias grandes automáticamente.
- Sin nuevos servicios de pago ni compras de hardware en esta fase.

## 7. Estado verificado al 2026-12-05

- La rama `feature/alpha-memory-foundation` tiene ALPHA MEMORY policy core y CI #67 aprobado.
- El extractor Rust de símbolos/importaciones y pruebas de límites están en esa rama.
- ALPHA MEMORY aún no tiene API local, MCP completo ni integración con ALPHA ASSISTANT.
- El roadmap de plataforma declara Permission Broker, Model Router y Cloud Control como contratos/diseños, no servicios terminados.
- La ISO #143 tuvo BIOS OK, UEFI omitido y validación Greeter/LightDM fallida; no es apta para declarar plataforma funcional.
- Esta línea base se crea en una rama independiente; no cambia main, ISO ni despliegues.

## 8. Criterio de salida del MVP

ALPHA OS MVP será funcional cuando instale y arranque de forma repetible en BIOS/UEFI soportados, escritorio y operaciones esenciales funcionen offline, Assistant abra sin depender de un modelo, al menos un backend de IA esté probado, herramientas estén mediadas por permisos, y actualización/recuperación tenga pruebas reproducibles.
