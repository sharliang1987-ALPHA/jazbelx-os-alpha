# ALPHA EXPERIENCE — contrato de adaptación de interfaz v1

**Estado:** motor de política inicial implementado; integración con el shell pendiente.  
**Contrato:** `alpha-adaptive-experience.py`, schema version 1.

## Objetivo

Mantener una sola experiencia ALPHA OS que reorganiza la interfaz según el espacio disponible y los métodos de entrada. Handheld, Tablet y Desktop son modos de presentación, no productos ni sistemas operativos independientes.

## Entrada normalizada

El adaptador de plataforma entrega JSON:
- `display.width_dp`: ancho disponible en density-independent pixels.
- `display.height_dp`: alto disponible en density-independent pixels.
- `display.orientation`: `portrait`, `landscape`, `square` o `unknown`.
- `input_methods`: subconjunto de `touch`, `pointer`, `keyboard`, `stylus`, `voice`.

El motor no consulta directamente sysfs, Android APIs, Wayland ni X11. Esa separación permite que adaptadores específicos traduzcan sus APIs a un contrato común.

## Reglas iniciales

| Ancho lógico | Modo base | Navegación | Ventanas |
|---|---|---|---|
| Menos de 600 dp | Handheld | Inferior | Una tarea |
| 600–1023 dp | Tablet | Rail | Dos paneles |
| 1024 dp o más | Desktop | Sidebar | Multiventana |

Excepción: una pantalla grande con entrada exclusivamente táctil se presenta inicialmente en modo Tablet. Tablet en vertical usa una columna; en horizontal puede usar dos paneles. Los umbrales son valores iniciales de política, no certificación universal y deberán validarse con pruebas de usabilidad y accesibilidad.

## Salida

El motor devuelve modo, capacidades de entrada y tokens de layout:
- navegación, columnas, rail, ventana, densidad y ubicación de acciones;
- soporte de reflow y áreas seguras;
- alcance de decisión `presentation-only`;
- garantías explícitas de que no modifica hardware, ajustes de pantalla, permisos ni inicia aplicaciones.

## Límites

- No renderiza widgets ni reemplaza un compositor, shell o toolkit.
- No selecciona controladores ni determina compatibilidad de hardware.
- No aplica límites de CPU, memoria, batería o temperatura.
- No toma decisiones basadas únicamente en tamaño físico o resolución en píxeles.
- Si faltan métricas, el adaptador debe informar error; no inventar capacidades.
- Accesibilidad, escalado de texto, safe areas, biseles, pliegues y pantallas externas deben incorporarse al contrato en iteraciones posteriores.

## Integración prevista

1. Adaptador de cada plataforma obtiene métricas de ventana/viewport y métodos de entrada.
2. Valida y normaliza los datos.
3. Invoca el motor de política sin privilegios.
4. El shell consume tokens y reorganiza componentes.
5. Cambios de viewport, orientación, teclado o pantalla externa disparan una nueva evaluación con debounce en el adaptador.
6. El shell conserva estado de navegación y formularios al cambiar de modo.

La existencia de este motor y sus pruebas no implica que el shell ya consuma la política. La integración se considerará completa cuando el escritorio y un objetivo móvil real usen el mismo contrato y superen pruebas de cambio dinámico de tamaño/orientación.

## Composición del shell unificado

Se añadió `alpha-shell-layout.py` como siguiente capa del mismo contrato. Recibe la política adaptativa validada y compone una especificación neutral para el renderizador:

- Handheld: navegación inferior, contenido de una tarea y controles compactos.
- Tablet: rail lateral y panel secundario solo cuando la política autoriza dos columnas.
- Desktop: sidebar, contenido principal y panel contextual con modelo multiventana.
- Conservación declarativa del estado de navegación, formularios y desplazamiento al recomponer.
- Reglas de accesibilidad: áreas seguras, escala de texto del sistema, objetivos táctiles mínimos y acciones primarias visibles.

El adaptador de sesión incorpora esta especificación en su plan de inicio. Esta capa aún no dibuja los componentes ni reorganiza ventanas: define el contrato que consumirá el futuro renderizador del shell. La integración visual se considerará terminada cuando un shell real implemente estas regiones y se pruebe en los tres tamaños, incluidos cambios dinámicos de orientación y viewport.

Se añadieron siete pruebas unitarias para modos, composición de regiones, validación de contratos y límites de seguridad. No se consideran aprobadas hasta ejecutarse.
