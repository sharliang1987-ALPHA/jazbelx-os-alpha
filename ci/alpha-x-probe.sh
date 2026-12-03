#!/bin/bash
# CI-only Tk/Xlib client, independent of LightDM's GTK greeter.
set -u
exec 3>/dev/ttyS0 || exit 0
emit() { printf '\r\n===== ALPHA X PROBE: %s =====\r\n' "$1" >&3; }
emit "starting independent Tk/X11 client"
export DISPLAY=:0
for auth in /var/run/lightdm/root/:0 /var/lib/lightdm/.Xauthority /root/.Xauthority; do
  if [[ -r "$auth" ]]; then export XAUTHORITY="$auth"; break; fi
done
python3 - <<'PY' >&3 2>&1
import sys, time
try:
    import tkinter as tk
    root = tk.Tk()
    root.title("ALPHA X11 INDEPENDENT PROBE")
    root.geometry("760x260+40+40")
    root.configure(bg="#ff00aa")
    label = tk.Label(root, text="ALPHA X11 PROBE: RENDERING OK",
                     bg="#ff00aa", fg="#ffffff",
                     font=("DejaVu Sans", 22, "bold"))
    label.pack(expand=True, fill="both", padx=18, pady=18)
    root.update_idletasks()
    root.update()
    print("ALPHA_X_PROBE_WINDOW_MAPPED=1", flush=True)
    time.sleep(5)
    root.destroy()
    print("ALPHA_X_PROBE_WINDOW_CLOSED=1", flush=True)
except Exception as exc:
    print("ALPHA_X_PROBE_FAILED=" + repr(exc), flush=True)
    sys.exit(1)
PY
status=$?
emit "client exit status=$status"
emit "finished"
exit 0
