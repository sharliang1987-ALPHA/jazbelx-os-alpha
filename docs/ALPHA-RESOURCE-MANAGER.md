# ALPHA OS — Adaptive Resource Manager

**Estado:** primera implementación de observación y recomendación; no ejecuta cambios del sistema.  
**Ruta:** `/usr/local/lib/alpha-os/alpha-resource-manager.py`

## Objetivo

Convertir la adaptación por hardware en una decisión dinámica basada en el estado actual del equipo. Este componente observa CPU/carga, memoria disponible, sensores térmicos y batería, y recomienda un modo de operación.

## Uso

```bash
python3 /usr/local/lib/alpha-os/alpha-resource-manager.py
python3 /usr/local/lib/alpha-os/alpha-resource-manager.py --sample-only
```

La salida es JSON. El modo normal incluye la muestra y la recomendación; `--sample-only` devuelve únicamente observaciones.

## Modos

- **eco:** presión crítica de memoria o temperatura; recomienda pausar indexación opcional, reducir animaciones y aplazar tareas no esenciales.
- **balanced:** presión moderada de CPU/memoria/temperatura o batería baja; recomienda limitar tareas en segundo plano.
- **performance:** no se detecta presión significativa en las métricas disponibles.

Los umbrales son heurísticos iniciales y deben calibrarse con mediciones en hardware real. La ausencia de un sensor no se interpreta como temperatura segura ni como batería presente.

## Límites de seguridad

- Solo lectura; no requiere privilegios elevados.
- No transmite telemetría.
- No detiene servicios ni procesos.
- No toca servicios de seguridad, kernel, controladores, energía, particiones ni cargador de arranque.
- Las acciones de la salida son recomendaciones para una futura capa de ejecución con lista permitida, consentimiento explícito, auditoría y reversión.

## Validación

Pruebas unitarias: `python3 -m unittest ci/test_alpha_resource_manager.py`.  
Estas pruebas se han añadido al repositorio, pero no se declara que hayan sido ejecutadas. No se ha construido una ISO ni se ha probado en hardware.


## Monitorización continua y estabilidad de modos

El administrador ahora admite `--watch`, con intervalo configurable
(`--interval`, mínimo 2 segundos) y límite opcional de muestras
(`--samples`). Emite una línea JSON por muestra para que un supervisor o la
interfaz de ALPHA puedan consumir el estado sin interpretar texto humano.

El modo inicial se publica en la primera muestra. Los cambios posteriores
requieren dos muestras consecutivas con el mismo modo candidato, reduciendo
oscilaciones por picos breves. Cada evento informa el modo actual, la transición
y deja explícito `policy_execution: not-implemented` y
`changes_applied: false`.

También se corrigió el comportamiento ante sensores incompletos: si no hay al
menos dos métricas principales válidas (CPU, memoria y temperatura), el motor
recomienda `balanced` en lugar de asumir que el equipo puede operar en
`performance`.

Ejemplos de diagnóstico:

```bash
/usr/bin/python3 /usr/local/lib/alpha-os/alpha-resource-manager.py --watch --interval 10
/usr/bin/python3 /usr/local/lib/alpha-os/alpha-resource-manager.py --watch --interval 5 --samples 12
```

La monitorización sigue siendo de solo lectura: todavía no ejecuta acciones,
no pausa procesos, no cambia prioridades ni limita recursos. Esa separación es
intencional hasta completar el ejecutor de políticas con lista permitida,
registro, reversión y pruebas de estrés.
