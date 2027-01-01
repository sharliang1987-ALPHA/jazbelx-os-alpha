# ALPHA — contrato de diseño de tórax y volumen mamario

## Estado
Contrato de diseño. No se ha generado ni aprobado una superficie anatómica de pecho. Las fotografías canónicas y el preview corporal deben permanecer intactos.

## Objetivo visual
El tórax debe leerse como una estructura continua: clavículas y deltoides hacia el pecho, transición pectoral, esternón, volúmenes mamarios, pliegues inframamarios, costillas laterales, axilas y abdomen superior. El volumen mamario debe integrarse en la superficie torácica; no se aceptan dos esferas/cápsulas pegadas al frente.

La simetría bilateral solo se usa como punto de partida del scaffold. La forma final debe seguir lo que realmente permitan comprobar las referencias canónicas, sin inventar medidas ni imponer simetría perfecta. El esternón debe mantener continuidad superficial y el pliegue inframamario debe resolverse como transición, no como una línea dura arbitraria.

## Zonas que deben modelarse
- Tórax superior y transiciones de clavícula/deltoides.
- Volúmenes pectorales izquierdo y derecho.
- Región esternal central.
- Volúmenes mamarios izquierdo y derecho.
- Transiciones inframamarias izquierda y derecha.
- Costado torácico y axila.
- Continuidad entre caja torácica y abdomen superior.

## Revisión visual obligatoria
Evaluar frontal, lateral y tres cuartos. Revisar silueta, proyección, caída, separación natural, continuidad esternal, inserción lateral, axila y transición inferior. No aprobar por una vista frontal aislada.

## Deformación
Probar postura neutra, brazos abajo/al frente/arriba, torsión y flexión del torso, proyección/retracción de hombros y expansión respiratoria. Revisar pinzamientos, intersecciones y pérdida de volumen.

## Criterios de seguridad y fidelidad
- Las fotografías originales no se retocan ni se regeneran.
- No se inventan medidas anatómicas definitivas.
- No se fuerza asimetría ni simetría sin evidencia de referencia.
- No se aprueba la superficie hasta inspeccionar malla, continuidad y deformación.

## Archivos
- `alpha_chest_breast_surface_contract.json`
- `validate_alpha_chest_breast_surface_contract.py`
- `test_alpha_chest_breast_surface_contract.py`

El contrato y su validador no modifican geometría. Todos los indicadores de aprobación permanecen en `false`.
