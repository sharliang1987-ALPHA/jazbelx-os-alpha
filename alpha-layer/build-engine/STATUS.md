# BUILD ENGINE — estado de implementación

| Capacidad | Estado |
|---|---|
| Componente dentro de ALPHA OS | Foundation creada |
| Parser TOML y validación del registro | Implementado |
| Verificación SHA-256 del ejecutable | Implementado |
| Validación de plan | Implementado parcialmente |
| Fallback de ejecución en host | Bloqueado explícitamente |
| Namespaces user/mount/PID/network | Pendiente |
| cgroups v2 y límites efectivos | Pendiente |
| seccomp, no_new_privs y capabilities | Pendiente |
| Adquisición de toolchains offline | Pendiente |
| Artefactos, provenance y hashes | Pendiente |
| Recuperación tras interrupción | Pendiente |
| Adaptador de ISO | Pendiente |
| Integración de build ISO | Pendiente |

No habilitar ejecución hasta superar aislamiento, recuperación y pruebas negativas sobre kernel Linux real.
