# ALPHA — inspección de límites de pelvis y raíces de muslo

## Objetivo
Obtener una lectura reproducible de los bordes abiertos que existen actualmente en el scaffold del torso/pelvis y en ambos muslos antes de diseñar la bifurcación. Este paso evita conectar superficies a partir de proximidad visual o coordenadas supuestas.

## Archivos
- `inspect_alpha_pelvis_bifurcation_topology.py`: inspección de solo lectura en Blender.
- `test_alpha_pelvis_bifurcation_topology.py`: pruebas de análisis de ciclos de borde.

## Objetos esperados
- `ALPHA_TorsoPelvis_QuadScaffold_v0_1`: dos ciclos de 32 vértices (extremos superior e inferior).
- `ALPHA_Thigh_L_QuadScaffold_v0_1`: dos ciclos de 24 vértices.
- `ALPHA_Thigh_R_QuadScaffold_v0_1`: dos ciclos de 24 vértices.

La inspección obtiene los bordes con una sola cara incidente y agrupa sus vértices en componentes conectados. Un límite simple debe tener grado dos en cada vértice y el mismo número de aristas y vértices.

## Límites de esta etapa
- No crea ni modifica geometría.
- No une ni suelda los tres objetos.
- No determina cuál es el mejor emparejamiento anatómico entre vértices.
- No valida contacto/intersección entre superficies, proporciones, pliegues ni deformación.
- No certifica anatomía, topología final ni preparación para rig.

## Criterio para avanzar
Solo si la inspección confirma los ciclos esperados, el siguiente paso será diseñar una superficie de bifurcación con tres contornos: uno superior de pelvis y dos raíces de muslo. La región deberá resolver por separado abdomen inferior, transiciones inguinales, puente central de entrepierna y flujo glúteo. La geometría resultante seguirá siendo provisional hasta su revisión visual y pruebas de pose.

Las fotografías canónicas y el preview corporal de origen deben permanecer sin cambios. Todos los indicadores de aprobación permanecen en `false`.
