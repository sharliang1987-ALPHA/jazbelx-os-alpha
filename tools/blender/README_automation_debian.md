# ALPHA — automatización de modelado (Debian)

## Instalación
Desde la raíz del repositorio:
```bash
chmod +x scripts/install_blender_debian.sh scripts/run_alpha_pelvis.sh
./scripts/install_blender_debian.sh
```

## Ejecución
```bash
./scripts/run_alpha_pelvis.sh /ruta/ALPHA_Pelvis_Hip_ThighRoot_Blockout_v0_1.obj
```
Opcionalmente se puede indicar directorio de salida y caras objetivo:
```bash
./scripts/run_alpha_pelvis.sh /ruta/pelvis.obj ./build/alpha/pelvis 12000
```

## Resultados
El ejecutor crea OBJ, BLEND, informe JSON y log. El pipeline actual automatiza la malla de pelvis disponible; no reconstruye aún el cuerpo completo desde fotografías. La escala es provisional. QuadriFlow y los checks topológicos no certifican anatomía, distribución de loops ni deformación. La siguiente fase requiere calibración multivista con fotografías fuente intactas y pruebas de rig/poses.
