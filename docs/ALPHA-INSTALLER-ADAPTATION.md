# ALPHA OS — Evaluación y adaptación de hardware durante la instalación

**Estado:** planificador de preinstalación implementado en modo de recomendación.  
**Fase:** inventario de solo lectura → evaluación por dominio → perfil y políticas JSON.  
**No equivale a:** integración visual terminada, instalación automática, certificación de hardware ni ISO validada.

## Componentes

- Inventario: `/usr/local/lib/alpha-os/alpha-hardware-inventory.py`
- Planificador: `/usr/local/lib/alpha-os/alpha-compatibility-planner.py`
- Pruebas: `ci/test_alpha_compatibility_planner.py`

## Flujo previsto en el instalador

1. Ejecutar el inventario de hardware desde el entorno Live, antes de seleccionar o modificar el disco destino.
2. Pasar el JSON al planificador.
3. Mostrar al usuario el perfil recomendado, evaluación de cada dominio, advertencias y políticas propuestas.
4. Permitir revisar y confirmar el perfil antes de instalar.
5. Guardar el perfil elegido para que ALPHA OS lo aplique después del primer arranque, con mecanismos reversibles.

Ejemplo de ejecución:

```bash
python3 /usr/local/lib/alpha-os/alpha-hardware-inventory.py > /tmp/alpha-hardware.json
python3 /usr/local/lib/alpha-os/alpha-compatibility-planner.py /tmp/alpha-hardware.json
```

El planificador también acepta JSON por entrada estándar.

## Dominios evaluados

CPU, memoria, gráficos, almacenamiento, red, audio, USB/Bluetooth/entrada, firmware y sensores térmicos/energía. Cada dominio devuelve un estado y detalles observados. Los estados desconocidos se presentan como `requires-verification`; no se convierten automáticamente en incompatibilidad.

## Políticas recomendadas

- Animaciones y efectos visuales según perfil y validación del controlador gráfico.
- Indexación y servicios opcionales bajo demanda o pausados en equipos limitados.
- Presupuesto de caché ajustado al perfil.
- Actualizaciones programadas para inactividad o control manual.
- Modelos locales de IA aplazados hasta comprobar memoria y aceleradores disponibles.
- Respuesta térmica limitada a observación y recomendación en esta fase.

## Seguridad

El planificador es determinista y de solo lectura. No instala controladores, no cambia parámetros del kernel, no particiona, no escribe en discos, no desactiva protecciones de seguridad o térmicas, y no fuerza cambios de voltaje o frecuencia. La instalación destructiva requiere confirmación independiente del usuario.

## Perfiles iniciales

- `recovery-only`: menos de 2 GiB de RAM.
- `legacy`: menos de 4 GiB o hasta 2 CPU lógicas.
- `standard`: recursos intermedios.
- `performance`: 8 GiB o más, sujeto a validación posterior.
- `conservative`: RAM no disponible.
- `unsupported-by-this-image`: arquitectura distinta de x86-64.

Estos umbrales son heurísticas iniciales, no requisitos finales ni certificación. Deben calibrarse con pruebas reales, especialmente en GPU, Wi-Fi, audio, suspensión, firmware y consumo térmico.

## Validación pendiente

Las pruebas se ampliaron para cubrir evaluación por dominio, datos desconocidos, perfil legacy, GPU sin controlador y operación sin red. No se declara que hayan sido ejecutadas. La integración del flujo en la interfaz del instalador, la aplicación de políticas después de la confirmación, la construcción ISO y las pruebas BIOS/UEFI siguen pendientes.


## Panel gráfico de preevaluación

Se añadió una pantalla Tkinter accesible desde el menú de aplicaciones:

- Lanzador: `/usr/share/applications/alpha-installer-preflight.desktop`
- Aplicación: `/usr/local/bin/alpha-installer-preflight.py`
- Dependencia: `python3-tk`, ya incluida en la lista de paquetes base.

Al abrirla, ejecuta el inventario y el planificador, presenta el perfil recomendado, los nueve dominios evaluados, las políticas propuestas y las advertencias. Permite repetir el análisis. No necesita conexión a Internet ni privilegios de administrador para recopilar la información normal del sistema.

**Alcance exacto:** esta pantalla es un panel gráfico de preevaluación disponible en el escritorio Live; todavía no sustituye ni está conectada a un instalador de particionado/copia del sistema. No escribe en discos de instalación ni aplica automáticamente las recomendaciones. La exportación solo crea el archivo JSON que el usuario elija; no realiza instalación ni persiste el perfil en el sistema destino. La siguiente fase deberá integrar el resultado con el flujo real de instalación y pedir confirmación separada para el disco destino.


## Contrato de perfil validado

El exportador del panel entrega el diagnóstico al validador
`/usr/local/lib/alpha-os/alpha-profile-contract.py`. Este componente comprueba
la identidad del producto y la fase, el conjunto de nueve dominios de hardware,
los perfiles permitidos, cada valor de política y las garantías de solo lectura.
Rechaza valores desconocidos o campos de seguridad incompletos.

El archivo exportado contiene un perfil normalizado con:
- `approval_status: requires-explicit-user-confirmation`
- `application_status: not-implemented`
- `execution_allowed: false`

Esto es deliberado: el contrato ya puede validarse y transportarse, pero todavía
no existe un aplicador de políticas. Ningún perfil se instala ni se ejecuta.


## Entrega segura del perfil al sistema destino

Se añadió `/usr/local/lib/alpha-os/alpha-profile-handoff.py` como puente de instalación.
El componente recibe un plan JSON, vuelve a validarlo con el contrato y, únicamente
cuando se invoca con confirmación explícita, guarda el perfil normalizado en:

`/etc/alpha-os/hardware-profile.json`

El comando opera sobre una raíz destino ya montada mediante `--target-root`.
No ejecuta políticas ni modifica servicios: el perfil queda marcado como
`approved-for-installation`, `pending-first-boot` y
`execution_allowed: false`. No se sobrescribe un perfil existente salvo que
se solicite expresamente `--replace-existing`. La retirada requiere
`--rollback --confirm-rollback` y comprueba que el archivo pertenece al
contrato ALPHA antes de eliminarlo.

Ejemplo de integración futura (no ejecutar sobre el sistema anfitrión):

```bash
python3 /usr/local/lib/alpha-os/alpha-profile-handoff.py \
  /path/to/alpha-installation-plan.json \
  --target-root /mnt/alpha-target --confirm
```

Pruebas añadidas en `ci/test_alpha_profile_handoff.py`: confirmación obligatoria,
persistencia sin ejecución, protección contra sobrescritura, rechazo de enlaces
simbólicos, reversión confirmada y rechazo de perfiles inválidos. No se declara
que estas pruebas hayan sido ejecutadas. El instalador real todavía debe montar
el destino, mostrar el resumen final y llamar a este puente solo después de que
la persona confirme el perfil y el disco destino por separado.


## Adaptación inicial de la sesión en el primer arranque

Se incorporó `alpha-session-adapter.py` y Openbox ahora delega el inicio de
componentes opcionales a este adaptador. Lee exclusivamente
`/etc/alpha-os/hardware-profile.json` cuando el archivo corresponde al
contrato ALPHA, está aprobado y conserva `execution_allowed: false`.

En perfiles `recovery-only`, `legacy` o `conservative`, evita el trabajo
de conversión/renderizado del fondo y usa un fondo sólido de bajo costo. En
perfiles `standard` o `performance`, permite renderizar el fondo si las
herramientas ya están instaladas. La bandeja de red y el panel de escritorio
se intentan iniciar en ambos casos. Si el perfil falta, es inválido o no está
aprobado, utiliza el modo conservador.

Esta es la primera adaptación efectiva y acotada al espacio de la sesión del
usuario. No cambia el compositor, no detiene servicios, no aplica límites de
CPU/RAM, no modifica energía, seguridad, controladores ni kernel. Las políticas
de indexación, caché, modelos locales y carga de procesos siguen siendo
recomendaciones hasta que exista un ejecutor independiente, medido y reversible.

Pruebas añadidas en `ci/test_alpha_session_adapter.py` para perfil ausente,
perfil legacy, perfil performance, perfil no aprobado, producto incorrecto,
enlace simbólico y límites de seguridad. No se declara que se hayan ejecutado.


## Orquestador transaccional de instalación (dry-run)

Se añadió `alpha-installation-orchestrator.py` para convertir un plan de
hardware validado en una secuencia explícita de fases. El componente vuelve a
validar el perfil mediante el contrato ALPHA y describe once etapas ordenadas:
preevaluación, revisión de compatibilidad, aprobación del perfil, selección y
confirmación independiente del disco, preparación del destino, copia del
sistema, entrega del perfil, bootloader, verificación y primer arranque.

**Alcance implementado:** planificación y validación no destructiva. El campo
`--target-device` es únicamente una etiqueta informativa; el programa no abre
el dispositivo, no consulta sus bloques, no monta, no particiona, no formatea,
no copia archivos y no instala el bootloader. Cada etapa informa su estado y
las operaciones aún no implementadas. Los perfiles de arquitectura no
soportada y de recuperación mínima quedan bloqueados para una instalación
estándar.

Ejemplo de diagnóstico, no ejecuta instalación:

```bash
python3 /usr/local/lib/alpha-os/alpha-installation-orchestrator.py \
  /path/to/alpha-installation-plan.json --target-device "Disco interno"
```

Pruebas añadidas en `ci/test_alpha_installation_orchestrator.py` para orden
de fases, rechazo de perfiles inválidos, bloqueo de arquitectura no soportada
y recursos mínimos, separación de confirmaciones y garantías de ausencia de
escrituras, particionado, formateo, copia y cambios de bootloader. No se declara
que se hayan ejecutado. La próxima puerta de implementación es una interfaz
de selección de destino y un backend aislado con identificación estable del
dispositivo, confirmación doble, diario transaccional y recuperación; no se
deben habilitar operaciones destructivas hasta superar esa revisión.

## Inventario seguro de discos destino

Se añadió `alpha-target-inventory.py` como componente de inventario de solo lectura para la futura pantalla de selección del disco. Lee metadatos de `/sys/class/block`, `/sys/dev/block`, `/proc/self/mountinfo`, `/proc/swaps` y `/proc/cmdline`; no abre dispositivos de bloque, no lee tablas de particiones y no ejecuta herramientas de particionado.

Reglas de protección actuales:

- El medio Live debe quedar identificado por el punto de montaje y la marca de arranque Live. Si no puede vincularse con certeza a un disco, todos los destinos quedan bloqueados.
- Se excluyen unidades que contienen sistemas de archivos montados o swap activo, además del propio medio Live.
- Se excluyen dispositivos de solo lectura y unidades cuya capacidad no pueda determinarse.
- La salida es inventario preliminar; no autoriza ninguna operación ni realiza selección automática.

La prueba unitaria `ci/test_alpha_target_inventory.py` cubre identificación del USB Live, bloqueo cuando el medio es desconocido, protección de discos montados y ausencia de operaciones de escritura. Estas pruebas están añadidas al repositorio, pero no se han ejecutado en este entorno.

**Protecciones incorporadas en la siguiente iteración:** el inventario resuelve los alias disponibles de `/dev/disk/by-id` y los muestra como identidad persistente. Si una unidad no tiene alias estable, queda bloqueada. También inspecciona las relaciones sysfs `holders` y `slaves`; una unidad implicada en capas de almacenamiento, un volumen lógico o un dispositivo RAID/device-mapper no se presenta como destino seguro. Los nombres RAID, device-mapper y virtuales se bloquean expresamente.

**Pendiente antes de conectar una instalación real:** validar multipath, cifrado, LVM/RAID en distintas distribuciones, dispositivos USB/SATA/NVMe y variantes del medio Live sobre hardware físico. La detección sysfs es una barrera conservadora, no certifica todos los controladores ni configuraciones. No se habilitan botones de particionado, formato ni instalación.

### Panel gráfico de unidades detectadas

El panel de evaluación ahora ejecuta el inventario de destinos y presenta una tabla informativa con ruta de dispositivo, modelo, capacidad, conexión y elegibilidad preliminar. También muestra si el medio Live quedó identificado y protegido.

No hay control de selección ni botón de instalación. Incluso una unidad marcada como candidata aparece como **no seleccionable todavía**, porque falta resolver identidad estable mediante `/dev/disk/by-id`, validar relaciones LVM/RAID/device-mapper y conectar un backend transaccional con doble confirmación. La interfaz no ejecuta comandos de disco.

### Vista de particiones y datos no inspeccionados

El inventario de discos ahora enumera las particiones asociadas a cada unidad mediante sysfs y muestra ruta, número, capacidad, alias persistentes disponibles, estado de montaje y uso como swap. El panel de preevaluación presenta también la identidad persistente del disco y un resumen de sus particiones.

Por diseño, los campos de sistema de archivos y sistema operativo permanecen como `not-inspected-read-only-policy` y `not-determined`. ALPHA no lee firmas, tablas de particiones ni contenido de discos para intentar adivinar si existe Windows, Linux u otro sistema. La detección de instalaciones existentes será una fase separada, con alcance y permisos explícitos.


### Metadatos de particiones montadas

El inventario correlaciona el identificador mayor:menor de cada partición en sysfs con las entradas ya existentes de `/proc/self/mountinfo`. Para particiones montadas expone únicamente el punto de montaje, el tipo de sistema de archivos informado por el kernel, el origen y si el montaje figura como solo lectura. Estos datos describen montajes activos; no son resultado de sondear ni abrir la partición.

Una partición montada o usada como swap conserva su estado de bloqueo y también protege el disco físico que la contiene. La interfaz muestra los puntos de montaje y el tipo reportado cuando existe esa información. La identificación del sistema operativo instalado continúa como `not-determined`: ni un punto de montaje ni un tipo de sistema de archivos bastan para afirmar qué sistema operativo contiene.

Se añadieron pruebas para verificar el mapeo de metadatos de montaje y el bloqueo de particiones montadas y swap. Las pruebas están escritas, pero no se declaran ejecutadas. La inspección de sistemas operativos existentes y la selección de destino permanecen deshabilitadas.


### Clasificación conservadora de función de montaje

El inventario añade `mount_role` y `role_confidence` a cada montaje físico
correlacionado desde `/proc/self/mountinfo`. Puede distinguir el medio Live,
puntos de montaje EFI, `/boot`, raíz, rutas típicas de datos y otros montajes.
La clasificación describe únicamente el punto de montaje y, para EFI, el tipo
de sistema de archivos reportado por el kernel; no identifica Windows, Linux ni
ningún sistema operativo instalado. Cada entrada conserva
`operating_system: not-determined`. Los volúmenes no montados continúan sin
inspección y no reciben una clasificación especulativa.

Se corrigieron además los fixtures de pruebas para que las líneas de
`mountinfo` y `swaps` se separen realmente en registros independientes.
Las pruebas siguen sin ejecutarse: no se usa GitHub Actions ni se construye
una ISO en esta fase.


### Inspector explícito de sistemas Linux existentes

Se incorpora `alpha-os-inspector.py` como herramienta separada del inventario.
No se ejecuta automáticamente desde el panel ni monta volúmenes. Solo acepta
un punto de montaje que ya figure en `/proc/self/mountinfo`, exige la opción
`--confirm-read-only-inspection` y rechaza montajes que no estén marcados
como solo lectura.

Ejemplo de uso manual:

```sh
/usr/bin/python3 /usr/local/lib/alpha-os/alpha-os-inspector.py \
  --mountpoint /mnt/alpha-inspect \
  --confirm-read-only-inspection
```

La herramienta abre la ruta por componentes usando descriptores de directorio
y `O_NOFOLLOW`, rechaza enlaces simbólicos y solo lee
`/etc/os-release` como datos (límite de 16 KiB). Nunca ejecuta contenido del
volumen, abre dispositivos de bloque, monta, escribe o modifica particiones.
La salida identifica únicamente Linux cuando encuentra metadatos coherentes;
Windows, recuperación, datos y volúmenes no reconocidos permanecen sin
identificar. La inspección no se integra aún al flujo de instalación ni
habilita la selección de discos. La herramienta requiere una prueba en entorno
controlado antes de conectarse al instalador.


### Acceso voluntario desde el panel de preinstalación

El panel incorpora el botón **Inspeccionar sistema existente…**. La lista se
construye exclusivamente con montajes físicos que el inventario ya reportó
como activos y de solo lectura; excluye el medio Live. Si no hay volúmenes que
cumplan esas condiciones, el panel informa que la inspección no está disponible
y no intenta montar nada.

Antes de invocar el inspector, el panel solicita una segunda confirmación y
muestra el punto de montaje, la unidad y el sistema de archivos. El inspector
vuelve a comprobar el estado real en `/proc/self/mountinfo`; la comprobación
del panel no sustituye la validación de seguridad del proceso. El resultado se
muestra al usuario y no se usa para seleccionar discos, borrar particiones,
modificar sistemas ni iniciar la instalación.

La integración está implementada en el código y tiene una prueba estática
adicional. No se afirma que la interfaz se haya ejecutado ni que las pruebas
hayan pasado: siguen pendientes de ejecución controlada, sin GitHub Actions.


### Detección conservadora de instalaciones Windows

El inspector amplía su reconocimiento a Windows mediante dos evidencias
independientes en un volumen ya montado y confirmado como solo lectura:
`Windows/System32/config/SYSTEM` y `Windows/System32/winload.efi` o
`Windows/System32/winload.exe`. Ambos deben ser archivos regulares, no vacíos,
y se comprueban sin seguir enlaces simbólicos ni leer su contenido.

Con ambos marcadores se informa **Microsoft Windows**, con versión aún no
determinada. Si aparece solo uno, el resultado es posible Windows con evidencia
incompleta y el sistema operativo permanece como no determinado. No se abre ni
analiza el registro de Windows, no se extrae información personal y no se
intenta identificar una edición o versión por inferencia.

El panel muestra por separado Windows identificado y posible Windows
incompleto. Esta detección es informativa: no habilita selección de destino,
reparticionado, borrado, instalación dual ni modificación del cargador de
arranque. Se añadieron pruebas para marcadores dobles, evidencia parcial,
enlaces simbólicos y archivos vacíos; están escritas, no ejecutadas.

### Barrera de protección de sistemas operativos existentes

Se añadió `alpha-existing-os-protection.py` como evaluador independiente que
agrupa la evidencia por disco físico y conserva el vínculo entre partición,
punto de montaje y resultado de inspección. Reconoce por separado Linux
identificado, Windows identificado y evidencia parcial de Windows.

La barrera no considera que un disco esté vacío cuando no encuentra marcadores.
Las particiones no montadas, no inspeccionadas, con montaje no confirmado como
solo lectura o fuera del alcance permitido permanecen como desconocidas. Un
volumen sin marcadores conocidos se etiqueta únicamente como
`no-known-os-markers-in-inspected-volumes`; eso no prueba que el disco esté
vacío ni excluye otros sistemas operativos.

Cada disco queda con `installation_blocked: true`,
`automatic_selection_allowed: false` y
`requires_explicit_target_confirmation: true`, incluso si las particiones
inspeccionadas no muestran marcadores conocidos. La salida es una barrera
informativa; no selecciona, monta, modifica ni autoriza instalar.

La inspección desde el panel se limita a volúmenes montados manualmente y
verificados como solo lectura. Excluye raíz, /boot, EFI y el medio Live para
evitar confundir el sistema en ejecución con una instalación destino. Los
resultados se conservan en memoria durante la sesión y se asocian visualmente
con la partición inspeccionada; no se persisten ni se usan para autorizar
operaciones.

Se añadieron pruebas para Linux, Windows, evidencia parcial, particiones sin
montar, volúmenes no reconocidos, exclusión de raíz activa y agrupación de
varias particiones bajo un mismo disco. Las pruebas están escritas; no se
declara su ejecución. GitHub Actions permanece deshabilitado y no se ha
construido una ISO.

### Integración obligatoria en el orquestador

El planificador de instalación incluye ahora la fase
`existing_os_protection`, situada después de la aprobación del perfil y antes
de la selección del disco. El orquestador carga el evaluador independiente y
acepta el inventario de destinos y los resultados de inspección como entradas
de solo lectura.

Si falta el inventario o no supera su validación, la fase queda bloqueada y el
plan registra el motivo. Si existe inventario, se adjunta la evaluación por
disco, incluidas las particiones no inspeccionadas y los resultados inciertos.
Incluso una revisión completada no autoriza la instalación ni habilita la
selección automática: las fases de selección, confirmación y preparación siguen
sin implementar y el plan continúa en modo dry-run.

La CLI acepta opcionalmente los archivos JSON del inventario de destinos y de
las inspecciones. No consulta ni abre dispositivos. Se añadieron pruebas para
inventario ausente, Windows identificado, partición no montada e inventario
inválido, además de la secuencia de doce fases. Las pruebas están escritas, no
ejecutadas.


## Revisión de protección conectada al panel gráfico

El panel de preflight incorpora una acción explícita para ejecutar el orquestador de instalación en modo `dry-run` antes de cualquier selección de destino. La interfaz entrega al orquestador el inventario de unidades y las inspecciones de solo lectura confirmadas durante la sesión, mediante archivos temporales restringidos que se eliminan al terminar el proceso.

La revisión presenta por unidad los sistemas operativos identificados, la evidencia incompleta y las particiones cuyo sistema permanece desconocido. La ausencia de marcadores no demuestra que un disco esté vacío. Ningún resultado de esta fase selecciona, abre, monta, particiona o modifica unidades.

Si falta el inventario o falla la evaluación de protección, el orquestador devuelve `blocked-existing-os-protection-unavailable`; no informa el preflight como listo. Incluso cuando la revisión se completa, la instalación permanece bloqueada porque la selección, confirmación independiente, preparación de particiones, copia del sistema y bootloader todavía no están implementados.

La interfaz conserva la revisión como una acción manual posterior al análisis y permite repetirla después de una inspección autorizada. No se persisten los resultados de inspección en disco ni se habilita una ruta de instalación.


### Criterio de bloqueo de preparación

El orquestador no declara superada la revisión de destino cuando existe un sistema operativo identificado, evidencia incompleta de Windows, particiones no montadas, volúmenes sin inspección explícita o cualquier unidad cuyo sistema operativo siga sin verificarse. En esos casos devuelve `blocked-existing-os-review-required`. Si el inventario no contiene unidades verificables, devuelve `blocked-no-verifiable-installation-targets`.

La ausencia de marcadores conocidos solo permite describir el resultado de la inspección; no equivale a una declaración de disco vacío ni habilita la instalación. La selección y confirmación del destino siguen siendo fases separadas y todavía no implementadas.


## Evaluador de candidatas de destino

Se añadió `alpha-target-selector.py` como evaluador puro de elegibilidad preliminar. Cruza el inventario de solo lectura con el informe de protección de sistemas existentes y valida identidad persistente, unicidad del alias, capacidad, estado de montaje y swap, medio Live, solo lectura y relaciones de topología.

Una unidad solo puede aparecer como candidata para selección manual si todas esas comprobaciones pasan y la protección informa que los volúmenes inspeccionados no contienen marcadores conocidos ni particiones desconocidas. La herramienta genera además una huella SHA-256 de metadatos de identidad para detectar cambios antes de una futura operación; esa huella no sustituye una revalidación del dispositivo en el instante de uso.

La salida nunca selecciona ni autoriza instalar: conserva `automatic_selection_allowed: false` e `installation_authorized: false`, y exige confirmación humana independiente. La interfaz muestra el estado y los motivos de bloqueo por unidad. Los dispositivos sin identidad persistente, con alias duplicados, montajes, swap, topología compuesta, sistema operativo existente o evidencia incompleta permanecen bloqueados.

Se añadieron pruebas para candidata limpia, Windows existente, particiones desconocidas, identidad ausente o duplicada, medio Live y entrada inválida. También se integró el resultado en el orquestador y en el panel gráfico. Las pruebas están escritas, no ejecutadas; no se habilitó ninguna operación de disco.


## Confirmación explícita del disco destino con revalidación

Se añadió `alpha-target-confirmation.py` como puerta independiente para una selección manual futura. Recibe la revisión que se mostró a la persona, una confirmación explícita y un inventario/protección recién obtenidos. Antes de aceptar la selección vuelve a ejecutar el evaluador de candidatas y exige que coincidan exactamente la ruta de dispositivo, la identidad persistente y la huella de identidad/capacidad/modelo. También exige que la identidad persistente se escriba de nuevo de forma exacta.

Si el disco desapareció, cambió su identidad o capacidad/modelo, quedó montado, cambió su elegibilidad o ya no supera la protección de sistemas existentes, la confirmación se rechaza y se requiere una revisión nueva. No se confía en una selección antigua ni en el nombre volátil `/dev/sdX` por sí solo.

Una confirmación válida solo marca el destino para el plan de instalación. Mantiene `installation_authorized: false`, `execution_allowed: false` y no abre ni modifica discos. Antes de cualquier operación destructiva futura, ALPHA deberá presentar el esquema exacto de particiones, sistemas de archivos, datos que se perderán y cambios de arranque, y pedir una segunda confirmación independiente. Ese backend no está implementado.

Se añadieron pruebas para confirmación explícita, identidad escrita incorrecta, cambio de capacidad/huella, unidad que pasa a estar montada e identidad persistente modificada. Las pruebas están escritas, no ejecutadas.


## Diseñador preliminar de particiones (solo simulación)

Se añadió `alpha-partition-planner.py` para generar una propuesta de distribución sin acceder a dispositivos. No consulta tablas de particiones ni calcula espacio libre por resta: exige un mapa de particiones verificado, regiones libres explícitas y una huella de identidad que coincida con la revisión del disco.

El primer alcance admite UEFI/GPT y BIOS heredado con MBR o GPT. Para UEFI propone una ESP FAT32 de 512 MiB cuando no existe una partición EFI marcada explícitamente como verificada y reutilizable. Para BIOS sobre GPT reserva una región BIOS Boot de 2 MiB. El sistema raíz se propone en ext4 y no se crea una partición swap; el uso futuro de swapfile queda pendiente de otra fase.

En el modo junto a Windows/Linux exige evidencia de un sistema operativo existente y usa exclusivamente una región libre contigua verificada. No mueve, reduce, elimina ni formatea particiones existentes. Si no hay mapa verificable, espacio libre suficiente, identidad coincidente, límites válidos o firmware conocido, rechaza la simulación. El modo de borrado completo no está admitido.

La salida es una vista previa, no una orden de particionado: `disk_writes: false`, `partition_changes: false`, `formatting: false`, `installation_authorized: false` y confirmación destructiva final pendiente. El lector real de tablas de particiones, su validación física y el ejecutor de escritura todavía no existen.

Se añadieron pruebas para UEFI, reutilización explícita de ESP, BIOS sobre GPT, falta de evidencia, huella desactualizada, sistema existente no identificado, espacio insuficiente, regiones superpuestas y modos no admitidos. Están escritas, no ejecutadas.


## Lector de tablas GPT/MBR en modo de solo lectura

Se añadió `alpha-partition-table-reader.py`, que consulta `sfdisk --json` de util-linux únicamente para leer la tabla de particiones. Antes de ejecutar la consulta exige una ruta de dispositivo confirmada exactamente, inventario actualizado, unidad preliminarmente elegible, no montada, sin swap, no marcada como solo lectura, capacidad coincidente e identidad persistente. Recalcula la misma huella SHA-256 que usa el evaluador de candidatas a partir del alias persistente, serie, capacidad, modelo y fabricante; rechaza huellas que no coincidan.

El lector reconoce tablas GPT y MBR/DOS, valida límites y solapamientos, clasifica tipos GPT conocidos (EFI, BIOS Boot, Microsoft Reserved, Microsoft Basic Data y Linux filesystem) y produce regiones libres dentro de los límites utilizables reportados por la tabla. Para GPT exige que `firstlba` y `lastlba` estén presentes; no inventa los sectores reservados de cabecera ni de respaldo. No interpreta el contenido de los volúmenes ni identifica Windows/Linux por el tipo de partición.

La lectura real abre el dispositivo indirectamente mediante `sfdisk` en modo JSON; por tanto, a diferencia del inventario sysfs anterior, sí existe acceso de lectura al dispositivo de bloques. No se invoca ningún subcomando de escritura, no se monta, no se formatea ni se modifica la tabla. Si `sfdisk` no está instalado, el componente falla sin instalar dependencias.

**Integración pendiente:** el lector aún no está conectado al panel gráfico ni al orquestador. La salida no basta por sí sola para autorizar instalación junto a otro sistema: debe combinarse con inspección independiente de volúmenes ya montados en solo lectura y una revisión humana. La ESP nunca se marca automáticamente como reutilizable. El planificador sigue siendo una simulación y no existe ejecutor de particionado.

Se añadieron pruebas para GPT, límites utilizables ausentes, solapamientos, particiones fuera del disco, tipos no admitidos, rutas de partición ajenas y bloqueos previos a la consulta. Están escritas, no ejecutadas.


### Endurecimiento del lector y del diseño preliminar

La revisión del lector detectó dos casos que debían cerrarse antes de integrarlo al panel. Ahora valida que el nombre de cada partición sea exactamente un sufijo permitido de la unidad confirmada (incluido el separador `p` obligatorio en NVMe y MMC), y rechaza MBR con particiones extendidas tipo 0x05, 0x0F o 0x85 porque todavía no interpreta de forma segura la relación entre contenedor extendido y particiones lógicas. Las tablas MBR primarias sencillas siguen admitidas. También se endureció la comprobación de que la geometría total no exceda la capacidad informada.

La revisión del planificador encontró un error de límite en BIOS sobre GPT: la longitud de la raíz no descontaba la región BIOS Boot de 2 MiB, lo que podía extender la propuesta más allá de la región libre. Se corrigió para que el tamaño de raíz descuente todos los segmentos previos (BIOS Boot y/o ESP) y termine exactamente dentro de la región libre verificada.

Se añadieron pruebas específicas para rutas malformadas, sufijos NVMe, rechazo de MBR extendido, aceptación de MBR primario y límite final de raíz en BIOS/GPT. **Estas pruebas están escritas, pero no se han ejecutado.** No se ha conectado todavía el lector al panel ni se ha habilitado selección, particionado o instalación.

## Lectura de tabla desde el panel de preinstalación

El panel gráfico incorpora el botón **Leer tabla de particiones (solo lectura)**. El flujo vuelve a recopilar el inventario, presenta únicamente unidades que el inventario marca como desmontadas, no activas como swap, no solo-lectura y con identidad persistente, exige selección manual, exige escribir exactamente la identidad y pide una confirmación explícita antes de invocar el lector.

El lector ejecuta exclusivamente `sfdisk --json <unidad>` y valida de nuevo ruta, capacidad, identidad persistente y huella contra el inventario proporcionado. El panel muestra tipo de tabla, particiones y regiones libres verificadas. No interpreta los tipos como prueba de sistema operativo y no considera una unidad vacía por ausencia de marcadores. No monta volúmenes, no instala herramientas, no escribe, no particiona ni formatea. Si `sfdisk` no existe o falla, la lectura se rechaza.

**Límite de esta integración:** el mapa de particiones todavía no se combina automáticamente con el inspector de sistemas existentes ni con el planificador de distribución. El resultado es informativo y no autoriza la instalación. Las pruebas de integración se añadieron, pero no se han ejecutado en esta fase.