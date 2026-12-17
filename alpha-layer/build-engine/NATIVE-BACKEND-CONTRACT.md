# ALPHA OS — contrato del runtime nativo de aislamiento compartido

**Estado: diseño aprobado para implementación; no es un backend implementado ni validado.**

## 1. Objetivo y límite de confianza

El runtime será un único componente nativo compartido de ALPHA OS, independiente de ALPHA MEMORY y consumido por ALPHA AGENT y BUILD ENGINE. Su responsabilidad es crear, supervisar y destruir entornos aislados. No decide permisos de negocio ni aprueba componentes: cada consumidor valida y autoriza su operación antes de solicitarla. No se implementarán motores de aislamiento paralelos.

La implementación inicial será un único helper Rust para Linux AMD64, con interfaz estable y dependencias mínimas. Agent y Build Engine usarán el mismo binario, protocolo, supervisor, controles del kernel y ciclo de vida; solo podrán variar los perfiles de política explícitamente definidos y revisados. No se utilizarán Docker, Bubblewrap, shell wrappers ni un fallback que ejecute el compilador directamente en el host. No se usará setuid-root.

Si el kernel, la delegación de cgroups, los namespaces o cualquier control obligatorio no están disponibles, la operación termina como `blocked`. No existe modo degradado.

## 2. Frontera Python / helper

Los clientes conservan sus validaciones: BUILD ENGINE valida registro, hashes, plan, artefactos y provenance; ALPHA AGENT aplica su Permission Broker y sus políticas de tareas. Ambos llaman al mismo helper nativo, que es la única frontera autorizada para crear el aislamiento y ejecutar un plan.

Contrato lógico de solicitud v1:

- `protocol_version`: entero fijo.
- `request_id`: identificador de correlación acotado.
- `operation`: inicialmente solo `preflight` y `run`.
- `profile_id`: perfil de aislamiento registrado y permitido para el consumidor; nunca una política arbitraria proporcionada por el solicitante.\n- `toolchain_id`: identificador del registro de BUILD ENGINE cuando la operación sea una compilación; nunca una ruta arbitraria proporcionada por el solicitante.
- `source_id` y `workspace_id`: referencias a directorios previamente registrados por BUILD ENGINE.
- `argv`: vector de argumentos, nunca una cadena de shell.
- `limits`: CPU, memoria, PIDs, tiempo, tamaño de archivos, descriptores e I/O.
- `network_policy`: inicialmente siempre `deny`.

Respuesta v1:

- `protocol_version`, `request_id`, `status` (`ok`, `failed`, `blocked`, `timed_out`).
- `exit_code` cuando exista.
- `reason_code` estable y mensaje no sensible.
- hashes y metadatos de artefactos únicamente después de validar su ubicación y tipo.
- referencias a logs acotados, sin incluir secretos ni variables de entorno del host.

La interfaz de proceso será común a todos los consumidores y usará entrada/salida estructurada con límites estrictos de trama. stdout queda reservado al protocolo; diagnósticos van a stderr. No se aceptan comandos, rutas ejecutables ni variables de entorno arbitrarias desde el plan. No se permite `sh -c`, `bash -c` ni expansión de shell.

## 3. Secuencia obligatoria de aislamiento

El helper debe realizar y verificar cada etapa antes de iniciar el compilador:

1. Validar que el llamador no es root y que el helper no tiene setuid ni file capabilities inesperadas.
2. Verificar Linux, arquitectura soportada, user namespaces disponibles y mapeo UID/GID válido.
3. Crear el proceso aislado con user, mount, PID, IPC, UTS y network namespaces. La red permanece desconectada.
4. Establecer el mapeo UID/GID con el orden y las restricciones exigidas por el kernel; no continuar si algún paso falla.
5. Crear un cgroup v2 delegado exclusivo para la tarea y confirmar que los controladores requeridos están habilitados y escribibles.
6. Aplicar y leer de vuelta límites efectivos: `memory.max`, `pids.max`, `cpu.max`, controles de I/O disponibles y política de swap. Si un límite obligatorio no puede aplicarse y verificarse, bloquear.
7. Construir un root filesystem desechable. Montar toolchain y sysroot de solo lectura; fuente de solo lectura; workspace de salida separado; `/proc` y `/dev` propios. No montar el home, sockets, credenciales ni directorios de control del host.
8. Cambiar la raíz con `pivot_root`, desmontar la raíz anterior y comprobar que no queda un camino accesible al filesystem del host.
9. Aplicar `no_new_privs`, eliminar capacidades efectivas/permitted/inheritable/ambient y fijar seccomp-BPF antes de ejecutar código no confiable.
10. Ejecutar el binario exacto de toolchain por ruta validada y `execve` con argv explícito y entorno mínimo.
11. Supervisar con reloj monotónico; al timeout, cancelación o fallo, matar el cgroup completo y esperar su vaciado.
12. Validar los artefactos desde el host usando descriptores y resolución sin symlinks; calcular hashes y registrar provenance.
13. Desmontar, retirar workspace temporal y cgroup de forma idempotente. Registrar cualquier limpieza incompleta como fallo de recuperación.

## 4. Reglas de filesystem

- No seguir symlinks ni magic links durante la adquisición de source, toolchain, sysroot o artefactos.
- Preferir `openat2` con `RESOLVE_BENEATH | RESOLVE_NO_SYMLINKS | RESOLVE_NO_MAGICLINKS`; kernel sin soporte implica bloqueo.
- Verificar tipo, propietario, permisos, número de enlaces y dispositivo/inodo cuando aplique.
- No aceptar rutas relativas ambiguas ni componentes `..`.
- La salida se recoge solo desde un directorio dedicado; no copiar enlaces, sockets, FIFO, dispositivos ni archivos especiales.
- Ningún artefacto puede sobrescribir archivos del sistema, source, toolchain o memoria del usuario.

## 5. Política seccomp y capacidades

La política seccomp será versionada por perfil de toolchain y por arquitectura. El perfil base deniega por defecto y permite únicamente syscalls necesarias para el compilador y sus procesos hijos. No se considerará suficiente una lista genérica sin pruebas con los toolchains reales.

Se requiere `PR_SET_NO_NEW_PRIVS`, comprobación de `Seccomp` en el proceso y ausencia de capacidades. La política no puede ser modificada por el proceso compilado. No se permite `ptrace`, montar, cargar módulos, crear namespaces adicionales ni acceder a interfaces de administración del host salvo justificación explícita y revisión separada.

## 6. cgroups y ciclo de vida

El runtime requiere cgroups v2 unificados y un subárbol delegado. No debe crear ni modificar controladores fuera de su subárbol. Cada ejecución tiene un cgroup único y límites propios, independientemente de si la solicita Agent o Build Engine.

La terminación usa `cgroup.kill` cuando esté disponible; en otro caso, un mecanismo probado que mate todos los procesos del cgroup y confirme `populated 0`. No basta con matar el PID principal o un process group.

La limpieza es idempotente. Si el helper muere, el supervisor del runtime compartido debe detectar cgroups huérfanos por identificador y aplicar política de recuperación sin borrar cgroups ajenos. No se habilitará ejecución en producción hasta demostrar recuperación tras SIGKILL y reinicio.

## 7. Preflight y estados

El preflight común no ejecuta código y sirve a ambos consumidores. Debe informar capacidades reales y verificables:

- kernel y arquitectura;
- user namespaces y mapeos permitidos;
- namespaces requeridos;
- cgroups v2, controladores habilitados y delegación efectiva;
- soporte `openat2`, `pivot_root`, seccomp y `no_new_privs`;
- política de capacidades y permisos del helper;
- espacio temporal y límites de almacenamiento.

Los resultados son `available`, `unavailable` o `error`; no inferir soporte a partir de la mera existencia de archivos o comandos.

Cualquier capacidad ausente o inconclusa bloquea `run`. El preflight nunca debe elevar privilegios ni modificar la configuración del host.

## 8. Pruebas de aceptación obligatorias

Las pruebas deben ejecutarse en kernel Linux real, con el mismo perfil de privilegios que usará ALPHA OS:

- mapeo UID/GID y aislamiento de PID, mount, UTS, IPC y red;
- imposibilidad de leer archivos, sockets, procesos y credenciales del host;
- intento de escape con symlinks, hardlinks, magic links, `..` y reemplazo concurrente;
- red inaccesible desde el proceso compilado;
- seccomp bloquea syscalls prohibidas y permite el perfil mínimo;
- no_new_privs y cero capacidades dentro del entorno;
- límites efectivos de memoria, CPU, PIDs, I/O y tamaño de salida;
- fork bomb, agotamiento de memoria, bucles CPU, archivo excesivo y spam de stdout/stderr;
- timeout monotónico y terminación de todos los descendientes;
- cancelación, SIGKILL del helper, cgroup huérfano y recuperación tras reinicio;
- recolección de artefactos sin symlinks ni archivos especiales;
- limpieza completa y ausencia de procesos/cgroups/workspaces residuales.

Mocks y pruebas unitarias no acreditan aislamiento. Un fallo, timeout o evidencia incompleta bloquea el motor.

## 9. Etapas de implementación

A. Contrato compartido y preflight no privilegiado.  
B. Supervisor de procesos y namespaces, todavía sin ejecutar toolchains.  
C. cgroups v2 y límites verificados.  
D. rootfs, mounts y pivot_root.  
E. no_new_privs, capacidades y seccomp.  
F. lifecycle, timeout, cleanup y recuperación.  
G. pruebas negativas de kernel real.  
H. conexión de los clientes autorizados (`NativeBuildRunner` y `SandboxRunner`) al mismo runtime; sin duplicar lógica de aislamiento.  
I. toolchains offline firmadas/hash-pinned y builds reproducibles.

Cada etapa requiere evidencia antes de habilitar la siguiente. La integración en ISO y la retirada de Bubblewrap quedan fuera de alcance hasta completar todas las puertas de aceptación.

## 10. Estado actual

- Python foundation: implementada parcialmente.
- Crate Rust inicial del runtime compartido: creado en `alpha-layer/isolation-runtime/`.
- Preflight v0.1 de solo lectura: implementado como recolector conservador de evidencia; no realiza pruebas activas de namespaces, cgroups, syscalls ni políticas.
- Namespaces/cgroups/seccomp propios: no implementados; las capacidades que requieren prueba activa permanecen `unknown` y bloquean ejecución.
- Toolchains offline: registro vacío.
- Runner: bloqueado intencionalmente.
- Integración ISO: no autorizada.

El preflight inicial existe en código, pero no se ha compilado ni probado en kernel real. No afirma que el aislamiento exista ni que se haya validado.


## 11. Regla de no duplicación y migración

- El runtime nativo es la única implementación objetivo de aislamiento de procesos en ALPHA OS.
- `NativeBuildRunner` y `SandboxRunner` son adaptadores/clientes; no implementan namespaces, cgroups, seccomp ni supervisión por separado.
- El `SandboxRunner` actual basado en Bubblewrap se conserva solo como legado transitorio mientras el runtime propio no supere todas las pruebas de aceptación. No se ampliará ni se usará como base del BUILD ENGINE.
- Tras validar el runtime en kernel real, se migrará primero un consumidor de forma controlada y después el otro. Bubblewrap solo podrá retirarse cuando no queden referencias activas y la ISO pase las pruebas correspondientes.
- ALPHA MEMORY conserva su propio ámbito de seguridad de datos y no se convierte en motor de aislamiento de procesos.


## 12. Implementación inicial del preflight compartido

El crate `alpha-layer/isolation-runtime/` es la ubicación canónica del runtime. Su primera etapa recopila únicamente evidencia de lectura: Linux/arquitectura/kernel, política visible de user namespaces, montaje cgroup v2 y controladores anunciados. No crea cgroups de prueba ni modifica el host. La presencia de controladores se marca como `unknown` hasta demostrar delegación y límites efectivos. `openat2`, `pivot_root`, seccomp, `no_new_privs`, UID/GID mapping, namespaces, drop de capacidades, cuota de almacenamiento e integridad instalada del helper también permanecen `unknown`. El resultado no autoriza ejecución. El crate no está aún conectado a Agent, BUILD ENGINE ni ISO.
