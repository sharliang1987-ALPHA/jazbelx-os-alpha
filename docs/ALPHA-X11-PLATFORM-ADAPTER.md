# Adaptador de plataforma X11 — ALPHA OS

**Estado:** adaptador de lectura implementado y conectado al arranque de la sesión Openbox; reflow visual real del shell y validación en hardware pendientes.

## Responsabilidad

`alpha-platform-adapter-x11.py` traduce el estado observable de una sesión X11 al contrato común de ALPHA Experience. Consulta:
- `xrandr --current --query` para el modo activo del monitor;
- `xrdb -query` para `Xft.dpi`;
- `xinput list --short` para métodos de entrada.

Calcula dp lógicos a partir del hint Xft.dpi. Si no existe, utiliza 96 DPI como línea base y marca la confianza como `estimated`. No interpreta el tamaño físico del monitor como escala fiable.

## Seguridad y límites

- Solo consultas de lectura; no cambia resolución, DPI, dispositivos ni configuración.
- No requiere root, no instala controladores, no inicia aplicaciones y no accede a red.
- Depende de X11 y de las herramientas `xrandr`, `xrdb` y `xinput`; no es un adaptador Wayland ni Android.
- Touch se infiere del nombre reportado por XInput, por lo que la clasificación puede ser incompleta. Capacidades no reportadas no se inventan.
- El adaptador solo normaliza evidencia. El adaptador de sesión invoca este proveedor y el motor compartido, e incorpora los tokens resultantes al plan de sesión. El shell todavía no reorganiza sus componentes con esos tokens; esa etapa permanece pendiente.

## Validación

Pruebas unitarias cubren DPI, fallback explícito, modos activos ausentes, valores fuera de rango y clasificación de entradas. También se añadieron pruebas de integración del plan de sesión y de fallo seguro. Las pruebas están escritas, pero aún no se han ejecutado.
