#!/usr/bin/env python3
"""Explicit-consent desktop interface for ALPHA MEMORY."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from uuid import uuid4

from memory_client import MemoryError, request

PROJECT_ID = "personal"


class MemoryWindow:
    def __init__(self, parent):
        self.window = tk.Toplevel(parent)
        self.window.title("ALPHA MEMORY")
        self.window.geometry("700x560")
        self.window.minsize(560, 440)
        self.window.configure(bg="#101522")
        self.records = {}
        self._build()

    def _build(self):
        style = ttk.Style()
        style.configure("Memory.TFrame", background="#101522")
        style.configure("Memory.TLabel", background="#101522", foreground="#e8f1ff")
        ttk.Label(self.window, text="ALPHA MEMORY", font=("DejaVu Sans", 16, "bold"),
                  background="#101522", foreground="#5eead4").pack(anchor="w", padx=16, pady=(16, 4))
        ttk.Label(self.window, text="Solo se guardan los datos cuando eliges Guardar. No se almacena el historial del chat.",
                  background="#101522", foreground="#aab8ce", wraplength=650).pack(anchor="w", padx=16, pady=(0, 12))
        tabs = ttk.Notebook(self.window)
        tabs.pack(fill="both", expand=True, padx=14, pady=8)
        save = ttk.Frame(tabs, padding=12)
        search = ttk.Frame(tabs, padding=12)
        tabs.add(save, text="Guardar")
        tabs.add(search, text="Buscar y eliminar")
        ttk.Label(save, text="Título").pack(anchor="w")
        self.title = ttk.Entry(save)
        self.title.pack(fill="x", pady=(3, 10))
        ttk.Label(save, text="Tipo de recuerdo").pack(anchor="w")
        self.kind = ttk.Combobox(save, state="readonly", values=[
            "fact", "confirmed_decision", "proposal", "pending_task",
            "verified_event", "user_preference", "reference"
        ])
        self.kind.set("fact")
        self.kind.pack(fill="x", pady=(3, 10))
        ttk.Label(save, text="Contenido").pack(anchor="w")
        self.body = tk.Text(save, height=10, wrap="word")
        self.body.pack(fill="both", expand=True, pady=(3, 10))
        ttk.Button(save, text="Guardar recuerdo explícitamente", command=self.save).pack(anchor="e")
        search_row = ttk.Frame(search)
        search_row.pack(fill="x")
        self.query = ttk.Entry(search_row)
        self.query.pack(side="left", fill="x", expand=True)
        ttk.Button(search_row, text="Buscar", command=self.search).pack(side="left", padx=(8, 0))
        self.results = tk.Listbox(search, height=12, bg="#182235", fg="#e8f1ff",
                                  selectbackground="#176b72", activestyle="none")
        self.results.pack(fill="both", expand=True, pady=10)
        ttk.Button(search, text="Eliminar registro seleccionado", command=self.delete).pack(anchor="e")

    def _ensure_project(self):
        request("init_project", project_id=PROJECT_ID, name="Memoria personal")

    def save(self):
        title = self.title.get().strip()
        body = self.body.get("1.0", "end").strip()
        if not title or not body:
            messagebox.showinfo("ALPHA MEMORY", "Escribe un título y el contenido que deseas guardar.", parent=self.window)
            return
        try:
            self._ensure_project()
            request("save", record_id=str(uuid4()), project_id=PROJECT_ID,
                    kind=self.kind.get(), title=title, content=body)
        except MemoryError as exc:
            messagebox.showerror("ALPHA MEMORY", str(exc), parent=self.window)
            return
        self.title.delete(0, "end")
        self.body.delete("1.0", "end")
        messagebox.showinfo("ALPHA MEMORY", "Recuerdo guardado.", parent=self.window)

    def search(self):
        query = self.query.get().strip()
        if not query:
            return
        try:
            self._ensure_project()
            records = request("search", query=query, project_id=PROJECT_ID, limit=8) or []
        except MemoryError as exc:
            messagebox.showerror("ALPHA MEMORY", str(exc), parent=self.window)
            return
        self.records = {record["record_id"]: record for record in records}
        self.results.delete(0, "end")
        for record_id, record in self.records.items():
            self.results.insert("end", f'{record["title"]}  [{record["kind"]}]  — {record["content"][:100]}')

    def delete(self):
        selected = self.results.curselection()
        if not selected:
            return
        record_id = list(self.records)[selected[0]]
        if not messagebox.askyesno("Eliminar recuerdo", "¿Eliminar definitivamente este registro?", parent=self.window):
            return
        try:
            request("delete", project_id=PROJECT_ID, record_id=record_id)
            self.search()
        except MemoryError as exc:
            messagebox.showerror("ALPHA MEMORY", str(exc), parent=self.window)
