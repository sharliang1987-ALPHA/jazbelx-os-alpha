#!/bin/bash
# CI-only Tk and GTK3 clients, independent of LightDM's greeter.
set -u
exec 3>/dev/ttyS0 || exit 0
emit() { printf '\r\n===== ALPHA X PROBE: %s =====\r\n' "$1" >&3; }
export DISPLAY=:0
for auth in /var/run/lightdm/root/:0 /var/lib/lightdm/.Xauthority /root/.Xauthority; do
  if [[ -r "$auth" ]]; then export XAUTHORITY="$auth"; break; fi
done
emit "Slick Greeter process"
pgrep -a -f 'slick-greeter' >&3 || true
emit "X11 root and mapped windows"
xwininfo -root -tree >&3 2>&1 || true
emit "greeter log snapshot"
for log in /var/log/lightdm/seat0-greeter.log /var/log/lightdm/seat0-greeter.log.1; do
  [[ -r "$log" ]] && tail -n 80 "$log" >&3 2>&1
done
emit "starting independent Tk/X11 client"
python3 - <<'PY' >&3 2>&1
import sys, time
try:
    import tkinter as tk
    root = tk.Tk()
    root.title("ALPHA X11 INDEPENDENT PROBE")
    root.geometry("760x260+40+40")
    root.configure(bg="#ff00aa")
    tk.Label(root, text="ALPHA X11 PROBE: RENDERING OK",
             bg="#ff00aa", fg="#ffffff",
             font=("DejaVu Sans", 22, "bold")).pack(expand=True, fill="both", padx=18, pady=18)
    root.update_idletasks(); root.update()
    print("ALPHA_X_PROBE_WINDOW_MAPPED=1", flush=True)
    time.sleep(5)
    root.destroy()
    print("ALPHA_X_PROBE_WINDOW_CLOSED=1", flush=True)
except Exception as exc:
    print("ALPHA_X_PROBE_FAILED=" + repr(exc), flush=True)
    sys.exit(1)
PY
tk_status=$?
emit "Tk client exit status=$tk_status"
if (( tk_status != 0 )); then exit 0; fi
emit "starting independent GTK3 client"
python3 - <<'PY' >&3 2>&1
import sys
try:
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk, GLib, Gdk
    window = Gtk.Window(title="ALPHA GTK3 INDEPENDENT PROBE")
    window.set_default_size(760, 260)
    window.override_background_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(1.0, 0.0, 0.67, 1.0))
    label = Gtk.Label(label="ALPHA GTK3 PROBE: RENDERING OK")
    label.override_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(1.0, 1.0, 1.0, 1.0))
    label.set_margin_top(30); label.set_margin_bottom(30)
    window.add(label)
    window.connect("destroy", Gtk.main_quit)
    window.show_all()
    print("ALPHA_GTK_PROBE_WINDOW_MAPPED=1", flush=True)
    GLib.timeout_add_seconds(8, lambda: (Gtk.main_quit(), False)[1])
    Gtk.main()
    print("ALPHA_GTK_PROBE_WINDOW_CLOSED=1", flush=True)
except Exception as exc:
    print("ALPHA_GTK_PROBE_FAILED=" + repr(exc), flush=True)
    sys.exit(1)
PY
gtk_status=$?
emit "GTK3 client exit status=$gtk_status"
emit "finished"
exit 0
