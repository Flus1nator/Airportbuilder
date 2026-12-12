"""Einfache Windows-Oberfläche (Tkinter, in Python für Windows enthalten)."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import __version__
from .builder import BuildOptions, build
from .settings import detect_xplane_roots, load_settings, save_settings


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"Airportbuilder {__version__} – X-Plane 12")
        self.geometry("760x520")
        self.minsize(640, 420)
        self.msgs: queue.Queue[str] = queue.Queue()
        s = load_settings()
        roots = detect_xplane_roots()

        self.var_xp = tk.StringVar(value=s.get("xplane_root") or (str(roots[0]) if roots else ""))
        self.var_icao = tk.StringVar(value=s.get("last_icao", ""))
        self.var_dsftool = tk.StringVar(value=s.get("dsftool", ""))
        self.var_margin = tk.StringVar(value=str(s.get("margin_m", 400)))
        self.var_inside = tk.BooleanVar(value=s.get("only_inside_aerodrome", True))
        self.var_excl = tk.BooleanVar(value=s.get("exclude_autogen", True))

        frm = ttk.Frame(self, padding=10)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)

        ttk.Label(frm, text="X-Plane-12-Ordner:").grid(row=0, column=0, sticky="w")
        ttk.Entry(frm, textvariable=self.var_xp).grid(row=0, column=1, sticky="ew", padx=5)
        ttk.Button(frm, text="…", width=3, command=self.pick_xp).grid(row=0, column=2)

        ttk.Label(frm, text="DSFTool (optional):").grid(row=1, column=0, sticky="w")
        ttk.Entry(frm, textvariable=self.var_dsftool).grid(row=1, column=1, sticky="ew", padx=5)
        ttk.Button(frm, text="…", width=3, command=self.pick_dsftool).grid(row=1, column=2)

        ttk.Label(frm, text="ICAO-Code:").grid(row=2, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(frm, textvariable=self.var_icao, width=10).grid(row=2, column=1, sticky="w", padx=5, pady=(8, 0))

        ttk.Label(frm, text="Suchrand (m):").grid(row=3, column=0, sticky="w")
        ttk.Entry(frm, textvariable=self.var_margin, width=10).grid(row=3, column=1, sticky="w", padx=5)

        ttk.Checkbutton(frm, text="Nur Gebäude innerhalb der Flughafengrenze (OSM)",
                        variable=self.var_inside).grid(row=4, column=0, columnspan=3, sticky="w")
        ttk.Checkbutton(frm, text="Autogen und Bäume am Flughafen ausblenden",
                        variable=self.var_excl).grid(row=5, column=0, columnspan=3, sticky="w")

        self.btn = ttk.Button(frm, text="Airport erzeugen", command=self.start)
        self.btn.grid(row=6, column=0, columnspan=3, pady=8, sticky="w")

        self.log = tk.Text(frm, height=16, wrap="word", state="disabled")
        self.log.grid(row=7, column=0, columnspan=3, sticky="nsew")
        frm.rowconfigure(7, weight=1)
        ttk.Label(frm, text="Gebäudedaten © OpenStreetMap-Mitwirkende (ODbL)", foreground="gray").grid(
            row=8, column=0, columnspan=3, sticky="w", pady=(4, 0))
        self.after(100, self.poll)

    def pick_xp(self) -> None:
        d = filedialog.askdirectory(title="X-Plane-12-Ordner wählen")
        if d:
            self.var_xp.set(d)

    def pick_dsftool(self) -> None:
        f = filedialog.askopenfilename(title="DSFTool wählen", filetypes=[("DSFTool", "DSFTool*"), ("Alle", "*.*")])
        if f:
            self.var_dsftool.set(f)

    def write(self, text: str) -> None:
        self.msgs.put(text)

    def poll(self) -> None:
        while not self.msgs.empty():
            msg = self.msgs.get()
            self.log.configure(state="normal")
            self.log.insert("end", msg + "\n")
            self.log.see("end")
            self.log.configure(state="disabled")
        self.after(100, self.poll)

    def start(self) -> None:
        icao = self.var_icao.get().strip().upper()
        if not icao or not self.var_xp.get():
            messagebox.showwarning("Airportbuilder", "Bitte X-Plane-Ordner und ICAO-Code angeben.")
            return
        try:
            margin = float(self.var_margin.get().replace(",", "."))
        except ValueError:
            margin = 400.0
        save_settings({
            "xplane_root": self.var_xp.get(), "last_icao": icao, "dsftool": self.var_dsftool.get(),
            "margin_m": margin, "only_inside_aerodrome": self.var_inside.get(),
            "exclude_autogen": self.var_excl.get(),
        })
        opts = BuildOptions(
            xplane_root=Path(self.var_xp.get()), icao=icao,
            dsftool=Path(self.var_dsftool.get()) if self.var_dsftool.get() else None,
            margin_m=margin, only_inside_aerodrome=self.var_inside.get(),
            exclude_autogen=self.var_excl.get(),
        )
        self.btn.configure(state="disabled")
        threading.Thread(target=self._run, args=(opts,), daemon=True).start()

    def _run(self, opts: BuildOptions) -> None:
        try:
            res = build(opts, log=self.write)
            if not res.compiled:
                self.write("Hinweis: Ohne DSFTool fehlen die Gebäude noch. DSF-Text liegt in 'dsf_text'.")
        except Exception as e:  # noqa: BLE001
            self.write(f"FEHLER: {e}")
        finally:
            self.after(0, lambda: self.btn.configure(state="normal"))


def run_gui() -> None:
    App().mainloop()
