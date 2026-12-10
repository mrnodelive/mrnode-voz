"""
MRnode voz - ventana «Modelos e idiomas».

Muestra todo lo que está descargado (modelos de voz), con su tamaño,
y permite descargar, eliminar o reinstalar cada cosa.
"""

import threading
import tkinter as tk
from tkinter import messagebox, ttk

import config
import engine


class ModelsWindow(tk.Toplevel):
    def __init__(self, app, G):
        """app = ventana principal; G = módulo gui (colores, fuentes y make_button)."""
        super().__init__(app)
        self.app, self.G = app, G
        self.title("Modelos de voz - MRnode voz")
        self.configure(bg=G.BG)
        self.geometry("640x560")
        self.minsize(520, 360)
        self.transient(app)
        self._busy = {}          # clave -> texto de progreso
        self._queue = []
        self._build()
        self.refresh()
        self.after(150, self._pump)

    # ------------------------------------------------------------------ interfaz
    def _build(self):
        G = self.G
        top = tk.Frame(self, bg=G.BG)
        top.pack(fill="x", padx=10, pady=(8, 2))
        tk.Label(top, text="Todo lo descargado aparece aquí. Puedes borrarlo para liberar espacio o "
                           "reinstalarlo si algo falla.", bg=G.BG, fg=G.MUTED, font=G.FONT,
                 justify="left", wraplength=600, anchor="w").pack(fill="x")
        outer = tk.Frame(self, bg=G.BG)
        outer.pack(fill="both", expand=True, padx=10, pady=6)
        self.canvas = tk.Canvas(outer, bg=G.BG, highlightthickness=0)
        bar = ttk.Scrollbar(outer, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=G.BG)
        win = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(win, width=e.width))
        self.canvas.bind_all("<MouseWheel>", lambda e: self.canvas.yview_scroll(int(-e.delta / 120), "units"))
        self.bind("<Destroy>", lambda e: self.canvas.unbind_all("<MouseWheel>") if e.widget is self else None)

    def _clear(self):
        for w in self.body.winfo_children():
            w.destroy()

    def _section(self, text):
        G = self.G
        tk.Label(self.body, text=text, bg=G.BG, fg=G.RED, font=G.FONT_H, anchor="w").pack(fill="x", pady=(10, 3))

    def _row(self, name, state_text, state_ok, buttons):
        G = self.G
        row = tk.Frame(self.body, bg=G.PANEL, highlightthickness=1, highlightbackground=G.BORDER)
        row.pack(fill="x", pady=2)
        tk.Label(row, text=name, bg=G.PANEL, fg=G.WHITE, font=G.FONT_B, anchor="w",
                 width=26).pack(side="left", padx=(8, 4), pady=5)
        tk.Label(row, text=state_text, bg=G.PANEL, fg=G.GREEN_FG if state_ok else G.MUTED, font=G.FONT,
                 anchor="w").pack(side="left", fill="x", expand=True)
        for text, cmd, kind in reversed(buttons):
            G.make_button(row, text, cmd, kind).pack(side="right", padx=3, pady=3)

    # ------------------------------------------------------------------ contenido
    def refresh(self):
        G = self.G
        self._clear()
        self._section("Modelos de voz (reconocen lo que dices)")
        for lang, info in config.LANGS.items():
            for big in (False, True):
                if big and not config.has_big(lang):
                    continue
                key = ("voz", lang, big)
                label = "%s · %s" % (info["name"], "grande" if big else "pequeño")
                size = info["big_size"] if big else info["size"]
                path = engine.find_model(lang, big)
                if key in self._busy:
                    self._row(label, self._busy[key], False, [])
                elif path:
                    mb = engine.model_size_mb(path)
                    self._row(label, "✔ instalado (%.0f MB)" % mb, True,
                              [("Eliminar", lambda l=lang, b=big: self._delete_voice(l, b), "crimson"),
                               ("Reinstalar", lambda l=lang, b=big: self._install_voice(l, b, True), "neutral")])
                else:
                    self._row(label, "no instalado (%s)" % size, False,
                              [("Descargar", lambda l=lang, b=big: self._install_voice(l, b, False), "green")])

    # ------------------------------------------------------------------ acciones
    def _in_use(self, lang):
        return self.app.engine.running and self.app._lang_code() == lang

    def _after(self, fn):
        self._queue.append(fn)

    def _pump(self):
        try:
            while self._queue:
                self._queue.pop(0)()
        except Exception:
            pass
        if self.winfo_exists():
            self.after(150, self._pump)

    def _delete_voice(self, lang, big):
        if self._in_use(lang):
            messagebox.showinfo("Modelos", "Ese idioma se está usando ahora. Detén el filtro primero.", parent=self)
            return
        if not messagebox.askyesno("Eliminar", "¿Eliminar este modelo de voz? Podrás volver a descargarlo.", parent=self):
            return
        try:
            engine.delete_model(lang, big)
        except engine.EngineError as exc:
            messagebox.showerror("Modelos", str(exc), parent=self)
        self.refresh()
        self.app._refresh_model_status()

    def _install_voice(self, lang, big, reinstall):
        if reinstall and self._in_use(lang):
            messagebox.showinfo("Modelos", "Ese idioma se está usando ahora. Detén el filtro primero.", parent=self)
            return
        key = ("voz", lang, big)
        self._busy[key] = "descargando… 0 %"
        self.refresh()

        def progress(frac):
            self._busy[key] = "descargando… %d %%" % int(frac * 100)
            self._after(self.refresh)

        def work():
            err = None
            try:
                if reinstall:
                    engine.delete_model(lang, big)
                engine.download_model(lang, progress, big=big)
            except engine.EngineError as exc:
                err = str(exc)
            self._busy.pop(key, None)

            def done():
                self.refresh()
                self.app._refresh_model_status()
                if err:
                    messagebox.showerror("Modelos", err, parent=self)
            self._after(done)

        threading.Thread(target=work, daemon=True).start()
