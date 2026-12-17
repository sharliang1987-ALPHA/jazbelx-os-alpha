# ALPHA BUILD ENGINE

**Estado: foundation v0.1 — scaffold ejecutable, todavía no apto para ejecutar compilaciones.**

BUILD ENGINE es un componente interno de ALPHA OS, no un repositorio ni servicio independiente.

- Python estándar; sin Docker ni dependencias Python externas.
- Registro TOML estricto para toolchains.
- Plan de build validado y determinista.
- NativeBuildRunner bloquea toda ejecución hasta que exista un backend Linux aislado y verificado.
- Nunca se ejecuta una compilación directamente en el host como fallback.

## Comprobación

Desde la raíz del repositorio:

```sh
PYTHONPATH=alpha-layer/build-engine python3 -m alpha_build_engine validate-registry
PYTHONPATH=alpha-layer/build-engine python3 -m unittest discover -s alpha-layer/build-engine/tests -v
```

El registro no declara toolchains todavía. No se inventan versiones, rutas ni hashes.

## Puertas pendientes

1. Toolchains offline con hashes de archivos, ejecutables y sysroot.
2. Aislamiento Linux real: user/mount/PID/network namespaces, cgroups v2, seccomp, no_new_privs y drop de capabilities.
3. Workspace efímero, cuotas, timeout monotónico y terminación por cgroup.
4. Recolección segura de artefactos, provenance y SHA-256.
5. Recuperación idempotente tras SIGKILL/reinicio.
6. Pruebas negativas en kernel real; mocks no acreditan aislamiento.
7. Adaptador de construcción ISO y migración gradual del pipeline.

No invocar este scaffold para compilar la ISO. La ejecución está bloqueada deliberadamente.


## Adquisición de repositorios (núcleo inicial)

El paquete `alpha_repository_acquisition` contiene la validación determinista de fuentes Git.
- No descarga ni ejecuta código.
- Solo admite HTTPS y hosts incluidos en una allowlist proporcionada por ALPHA.
- Rechaza credenciales en URL, puertos no estándar, IPs literales, query/fragmentos y rutas no reconocidas.
- No resuelve DNS ni abre conexiones: el futuro adaptador de transporte deberá validar y fijar destinos públicos en cada conexión/redirección para impedir SSRF y DNS rebinding.

Pruebas añadidas: `alpha-layer/build-engine/tests/test_repository_source.py`.

Estado: código inicial incorporado; las pruebas todavía no se han ejecutado ni validado en Debian 13. No hay aún descarga, Git transport, LFS, submódulos, almacenamiento, credenciales ni integración con ALPHA AGENT.


### Verificación explícita del ejecutable Git

El módulo `alpha_repository_acquisition.git_binary` añade una comprobación previa del binario:
- Exige una ruta absoluta configurada; no busca `git` en PATH.
- Rechaza enlaces simbólicos en el archivo final, archivos no regulares y archivos sin permiso de ejecución.
- Rechaza permisos de escritura para grupo/otros y propietarios distintos de root o del usuario efectivo.
- Compara SHA-256 con el valor aprobado por la configuración de ALPHA.
- No ejecuta Git ni abre conexiones.

Pruebas añadidas: `alpha-layer/build-engine/tests/test_git_binary.py`.

Límite importante: esta verificación es una comprobación de identidad en el momento de inspección, no una protección completa contra sustitución posterior del archivo. Antes de habilitar ejecución, el futuro adaptador deberá cerrar esa ventana de sustitución y lanzar Git exclusivamente bajo supervisión del runtime nativo compartido. No se ha implementado todavía el transporte Git ni la política DNS/IP.


### Política de red de adquisición (validación, aún sin transporte)

El módulo `alpha_repository_acquisition.network_policy`:
- Resuelve únicamente hosts de una allowlist explícita.
- Rechaza la respuesta DNS completa si contiene una dirección no global, privada, loopback, link-local, multicast, reservada o no especificada.
- Rechaza respuestas vacías o mal formadas.
- Valida cada redirección como una fuente HTTPS nueva y limita la cadena a tres saltos como máximo.
- No abre sockets, no realiza HTTP y no ejecuta Git.

**Límite de seguridad:** la validación DNS por sí sola no evita DNS rebinding. El futuro transporte debe conectar directamente a una IP aprobada de `ApprovedDestination`, conservar el hostname original para TLS/SNI/Host y repetir la validación para cada redirección; nunca debe volver a resolver el nombre entre la aprobación y la conexión. Hasta que ese transporte exista, la adquisición de red permanece deshabilitada.

Pruebas añadidas: `alpha-layer/build-engine/tests/test_network_policy.py`. No se han ejecutado todavía.
