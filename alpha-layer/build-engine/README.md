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
