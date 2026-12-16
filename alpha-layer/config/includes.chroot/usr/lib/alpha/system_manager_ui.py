#!/usr/bin/env python3
"""ALPHA update center. Inventory is read-only; installation uses one polkit approval."""
import json, subprocess, tkinter as tk
from pathlib import Path
from tkinter import messagebox
REPORT = Path("/var/lib/alpha/system-manager/update-status.json")
MANAGER = Path("/usr/lib/alpha/system_manager.py")

class UpdateWindow:
    def __init__(self, root):
        self.root=root; root.title("ALPHA SYSTEM MANAGER"); root.geometry("760x560")
        root.minsize(560,420); root.configure(bg="#0b1220")
        self.status=tk.StringVar(value="Consultando el estado registrado…")
        self.count=tk.StringVar(value="—")
        self.checked=tk.StringVar(value="Todavía no hay comprobaciones registradas")
        self.fingerprint=None; self._build(); self.reload()

    def _build(self):
        tk.Label(self.root,text="ALPHA",bg="#0b1220",fg="#5eead4",font=("DejaVu Sans",12,"bold")).pack(anchor="w",padx=22,pady=(20,2))
        tk.Label(self.root,text="SYSTEM MANAGER",bg="#0b1220",fg="#f4f7ff",font=("DejaVu Sans",21,"bold")).pack(anchor="w",padx=22)
        tk.Label(self.root,text="Centro de actualizaciones · Autorización por lote",bg="#0b1220",fg="#9aabc4").pack(anchor="w",padx=22,pady=(4,16))
        panel=tk.Frame(self.root,bg="#111c2e",padx=18,pady=16); panel.pack(fill="x",padx=18)
        tk.Label(panel,text="ESTADO",bg="#111c2e",fg="#9aabc4").pack(anchor="w")
        tk.Label(panel,textvariable=self.status,bg="#111c2e",fg="#5eead4",font=("DejaVu Sans",13,"bold")).pack(anchor="w",pady=(5,10))
        tk.Label(panel,text="Actualizaciones detectadas",bg="#111c2e",fg="#9aabc4").pack(anchor="w")
        tk.Label(panel,textvariable=self.count,bg="#111c2e",fg="#f4f7ff",font=("DejaVu Sans",24,"bold")).pack(anchor="w")
        tk.Label(panel,textvariable=self.checked,bg="#111c2e",fg="#9aabc4",wraplength=680,justify="left").pack(anchor="w",pady=(8,0))
        tk.Label(self.root,text="PAQUETES DEL LOTE",bg="#0b1220",fg="#9aabc4",font=("DejaVu Sans",9,"bold")).pack(anchor="w",padx=22,pady=(18,6))
        self.packages=tk.Listbox(self.root,bg="#111c2e",fg="#e5efff",selectbackground="#176078",relief="flat",highlightthickness=1,highlightbackground="#263852")
        self.packages.pack(fill="both",expand=True,padx=18)
        footer=tk.Frame(self.root,bg="#0b1220"); footer.pack(fill="x",padx=18,pady=14)
        self.apply_button=tk.Button(footer,text="Autorizar e instalar lote",command=self.apply,state="disabled",bg="#123b4b",fg="#e5efff",relief="flat",padx=12,pady=7); self.apply_button.pack(side="left")
        tk.Button(footer,text="Volver a comprobar",command=self.reload,bg="#263852",fg="#e5efff",relief="flat",padx=12,pady=7).pack(side="right")

    def reload(self):
        self.fingerprint=None; self.apply_button.configure(state="disabled")
        try:
            data=json.loads(REPORT.read_text(encoding="utf-8"))
            if data.get("status")!="ok": raise ValueError("El informe no indica un estado correcto")
            packages=data.get("packages",[]); self.fingerprint=data.get("plan_fingerprint")
            self.status.set("Comprobación completada"); self.count.set(str(data.get("upgrade_count",len(packages))))
            self.checked.set("Última comprobación: "+str(data.get("checked_at","sin fecha")))
            self.packages.delete(0,tk.END)
            for package in packages or ["No se detectaron actualizaciones."]: self.packages.insert(tk.END,str(package))
            if packages and self.fingerprint: self.apply_button.configure(state="normal")
        except FileNotFoundError:
            self.status.set("Pendiente de la primera comprobación programada"); self.count.set("—")
            self.checked.set("El servicio diario todavía no ha generado un informe.")
            self.packages.delete(0,tk.END); self.packages.insert(tk.END,"Sin datos disponibles.")
        except (OSError,ValueError,json.JSONDecodeError) as exc:
            self.status.set("No se pudo leer el informe"); self.count.set("—"); self.checked.set(str(exc))
            self.packages.delete(0,tk.END); self.packages.insert(tk.END,"Revisa el registro del servicio del sistema.")

    def apply(self):
        if not self.fingerprint: return
        approved=messagebox.askyesno("Autorizar actualización",f"Se instalará el lote completo de {self.count.get()} paquetes mostrado. El sistema solicitará una sola autenticación administrativa. No se autorizará ningún reinicio automático. ¿Continuar?")
        if not approved: return
        self.apply_button.configure(state="disabled"); self.status.set("Esperando autorización administrativa…")
        try:
            result=subprocess.run(["pkexec","/usr/bin/python3",str(MANAGER),"apply",self.fingerprint],check=False,capture_output=True,text=True,timeout=1900)
            if result.returncode!=0:
                detail=(result.stderr or result.stdout or "Operación cancelada o fallida").strip()
                self.status.set("Actualización no completada"); messagebox.showerror("ALPHA System Manager",detail[-2500:])
            else:
                self.status.set("Actualización completada"); messagebox.showinfo("ALPHA System Manager","El lote terminó. No se ha reiniciado el equipo.")
            self.reload()
        except (OSError,subprocess.TimeoutExpired) as exc:
            self.status.set("No se pudo ejecutar la operación"); messagebox.showerror("ALPHA System Manager",str(exc)); self.reload()

def main():
    root=tk.Tk(); UpdateWindow(root); root.mainloop()
if __name__=="__main__": main()
