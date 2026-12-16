# ALPHA OS — Actualizaciones autónomas desde Jazbelx Labs

## Decisión de producto

La ISO es el medio de instalación inicial. No es el canal de mantenimiento ni debe reconstruirse para entregar cada mejora de ALPHA. Una instalación existente debe evolucionar desde el propio sistema, conservando identidad, memoria, proyectos, preferencias, credenciales y datos del usuario.

Las actualizaciones de componentes se distribuyen como paquetes versionados e independientes. Una actualización normal de ALPHA AGENT, ALPHA MEMORY, herramientas, interfaz o servicios no genera una ISO nueva.

## Fuentes oficiales

- `sharliang1987-ALPHA/alpha-agent-lab`: fuente de capacidades, seguridad, identidad, ejecución y componentes del Agent.
- `sharliang1987-ALPHA/alpha-os-lab`: fuente de integración del sistema, escritorio, aplicaciones y componentes de OS.
- `sharliang1987-ALPHA/jazbelx-os-alpha`: fuente del producto integrado, contratos de plataforma, configuración y medio de instalación inicial.

No se permite copiar una rama completa encima del sistema instalado. Los repositorios tienen estructuras y contratos distintos. Cada componente debe publicarse mediante un bundle de actualización con rutas permitidas, versión, dependencias, migraciones y pruebas de compatibilidad.

## Ciclo autónomo previsto

1. El servicio consulta periódicamente los canales estables de los repositorios autorizados.
2. Descarga metadatos y manifiestos sin ejecutar contenido remoto.
3. Verifica firma Ed25519, etiqueta inmutable, commit de origen, hashes SHA-256 y estado satisfactorio de CI.
4. Comprueba versión actual, compatibilidad del sistema, dependencias, espacio disponible y migraciones.
5. Descarga el bundle a un área de staging aislada.
6. Verifica todos los archivos y rutas; rechaza traversal, enlaces simbólicos, rutas no declaradas y archivos fuera de la lista permitida.
7. Ejecuta pruebas locales y comprobaciones de salud previas.
8. Crea respaldo de la versión activa y de los datos que una migración vaya a tocar.
9. Activa el componente de forma atómica y reinicia únicamente los servicios afectados cuando sea seguro.
10. Ejecuta pruebas posteriores. Si fallan, revierte el componente a la versión anterior y conserva los datos.
11. Registra versión, commit, firma, resultado, duración y rollback en el diario de actividad de ALPHA.

## Autonomía y límites

- Las actualizaciones estables firmadas y con CI aprobada pueden instalarse automáticamente.
- Una versión sin firma válida, CI fallida, manifiesto incompleto, incompatibilidad o cambio no reversible se rechaza y se registra.
- Las actualizaciones del kernel, firmware, cargador de arranque, particiones y componentes críticos de arranque usan una política separada; nunca deben provocar reinicios inesperados.
- ALPHA no ejecuta scripts arbitrarios del repositorio. Las acciones de instalación deben pertenecer a operaciones declaradas y permitidas.
- Las migraciones de memoria y bases de datos deben ser incrementales, respaldadas y reversibles antes de habilitar su aplicación automática.
- La memoria, proyectos, conversaciones, credenciales y configuración personal viven fuera de los directorios reemplazables de los componentes.
- La actualización del Agent no puede concederse a sí misma nuevos permisos ni ampliar silenciosamente su autonomía. Los cambios de política de seguridad requieren una revisión independiente.
- Si no hay conexión, el sistema conserva la versión activa y reintenta en el siguiente ciclo.

## Autenticación de repositorios privados

Los tres repositorios actuales son privados. No se incluirá un PAT, contraseña ni clave privada dentro de la ISO. El equipo instalado necesita una credencial de solo lectura provisionada localmente, con permisos limitados a los repositorios autorizados, o un servicio de distribución autenticado de Jazbelx Labs. La ruta prevista es `/etc/alpha/credentials/github-read-token`, propiedad de root y permisos 0600.

La credencial es un requisito de aprovisionamiento de la primera instalación, no un secreto compartido dentro de la imagen.

## Firma y publicación

El publicador de CI deberá generar bundles reproducibles y manifiestos con:
- identificador y versión del componente;
- repositorio y commit completo de origen;
- versión mínima/máxima compatible de ALPHA OS;
- archivos permitidos y sus hashes SHA-256;
- operaciones de instalación declaradas;
- dependencias y servicios afectados;
- migraciones con versión y estrategia de rollback;
- referencia a la ejecución de CI satisfactoria.

El manifiesto se firma con una clave privada custodiada como secreto de publicación. La ISO incorpora únicamente la clave pública de confianza. La rotación de claves debe admitir una transición firmada por la clave anterior.

## Estado de implementación

- [x] Repositorios oficiales identificados y separados por responsabilidad.
- [x] Política de actualización autónoma y esquema de fuentes declarados en el overlay de la ISO.
- [x] Servicio actual de inventario Debian identificado; hoy es de solo lectura y no actualiza código de Alpha.
- [ ] Publicador de bundles y manifiestos firmados en CI.
- [ ] Aprovisionamiento seguro de credencial de solo lectura para repositorios privados.
- [ ] Clave pública de publicación fijada en la ISO.
- [ ] Motor de descarga, verificación, staging, activación atómica y rollback.
- [ ] Pruebas de fallo, interrupción de energía, migraciones y recuperación.
- [ ] Integración con ALPHA System Manager y diario de actividad.

No declarar la actualización autónoma como operativa hasta que los puntos pendientes estén implementados y probados. El esquema de fuentes no descarga ni ejecuta código por sí solo.
