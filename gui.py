"""
MRnode voz - interfaz de escritorio (tkinter, viene con Python en Windows).

Una sola ventana dividida en tres módulos:
  1) Censura de palabras   (activo)
  2) Multi-stream          (reservado)
  3) Activador y chatbot   (reservado)

Estilo tomado de MRnode-chat: fondo negro, acento rojo oscuro, botones verde
oscuro / gris neutro, letra compacta y esquinas casi cuadradas.
"""

import queue
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

import camera
import config
import engine
import models_window
import subs_server
import subtitles
from core import normalize_entry

# --- paleta MRnode: solo negro, blanco y rojo -----------------------------------
BG = "#000000"
PANEL = "#0b0b0b"
FIELD = "#141414"
BORDER = "#2b2b2b"
BORDER2 = "#444444"
RED = "#b3121b"
RED_HI = "#d9252e"
RED_LIGHT = "#ff5a60"      # texto rojo claro (avisos, errores) legible sobre negro
GREEN_BG = RED             # (nombres antiguos: ya no hay verde)
GREEN_FG = WHITE = "#ffffff"
NEUTRAL_BG = "#161616"
CRIMSON_BG = "#000000"
TEXT = "#f2f2f2"
MUTED = "#cfcfcf"          # gris claro: antes era oscuro y casi no se leía

FONT = ("Segoe UI", 10)
FONT_B = ("Segoe UI", 10, "bold")
FONT_H = ("Segoe UI", 11, "bold")
FONT_S = ("Segoe UI", 9)
FONT_MONO = ("Consolas", 10)


def make_button(parent, text, command, kind="red", **kw):
    """red/green = relleno rojo; neutral = negro con borde blanco; crimson = negro con borde rojo."""
    styles = {
        "red": dict(bg=RED, fg=WHITE, hover=RED_HI, edge=RED_HI),
        "green": dict(bg=RED, fg=WHITE, hover=RED_HI, edge=RED_HI),
        "neutral": dict(bg="#000000", fg=WHITE, hover="#262626", edge=BORDER2),
        "crimson": dict(bg="#000000", fg=RED_LIGHT, hover="#2a0000", edge=RED),
    }
    s = styles[kind]
    btn = tk.Button(parent, text=text, command=command, bg=s["bg"], fg=s["fg"], activebackground=s["hover"],
                    activeforeground=s["fg"], relief="flat", bd=0, font=FONT_B, cursor="hand2",
                    padx=10, pady=4, highlightthickness=1, highlightbackground=s["edge"],
                    highlightcolor=s["edge"], **kw)
    btn.bind("<Enter>", lambda e: btn.config(bg=s["hover"]) if str(btn["state"]) != "disabled" else None)
    btn.bind("<Leave>", lambda e: btn.config(bg=s["bg"]))
    return btn


class Slider(tk.Frame):
    """Deslizador rojo/negro con el valor al lado (reemplaza al deslizador gris de Windows)."""

    def __init__(self, parent, var, lo, hi, step, unit="", command=None, fmt="%g"):
        super().__init__(parent, bg=PANEL)
        self.var, self.step, self.unit, self.fmt, self.command = var, step, unit, fmt, command
        self.lo, self.hi = lo, hi
        self.scale = ttk.Scale(self, from_=lo, to=hi, orient="horizontal", command=self._moved,
                               style="Horizontal.TScale")
        self.scale.set(float(var.get()))
        self.scale.pack(side="left", fill="x", expand=True)
        self.lbl = tk.Label(self, text="", bg=PANEL, fg=WHITE, font=FONT_B, width=7, anchor="e")
        self.lbl.pack(side="left", padx=(6, 0))
        self._show(float(var.get()))

    def _show(self, value):
        self.lbl.config(text=(self.fmt % value) + self.unit)

    def _moved(self, raw):
        value = round(float(raw) / self.step) * self.step
        value = min(self.hi, max(self.lo, value))
        try:
            self.var.set(value if isinstance(self.var, tk.DoubleVar) else int(round(value)))
        except tk.TclError:
            pass
        self._show(value)
        if self.command:
            self.command(value)

    def config(self, **kw):
        state = kw.pop("state", None)
        if state is not None:
            self.scale.state(["disabled"] if state == "disabled" else ["!disabled"])
        if kw:
            super().config(**kw)

    configure = config


class ScrollFrame(tk.Frame):
    """
    Contenedor que se estira con la ventana y, si el contenido no cabe (ventana al
    mínimo), muestra una barra de desplazamiento en vez de cortar los controles.
    """

    def __init__(self, parent):
        super().__init__(parent, bg=PANEL)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, bg=PANEL, highlightthickness=0, bd=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview,
                                 style="Vertical.TScrollbar")
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.inner = tk.Frame(self.canvas, bg=PANEL)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.bind("<Configure>", self._relayout)
        self.inner.bind("<Configure>", self._relayout)
        self.canvas.bind("<Enter>", lambda e: self.canvas.bind_all("<MouseWheel>", self._wheel))
        self.canvas.bind("<Leave>", lambda e: self.canvas.unbind_all("<MouseWheel>"))
        self._bar_visible = False

    def _relayout(self, event=None):
        width = self.canvas.winfo_width()
        view = self.canvas.winfo_height()
        need = self.inner.winfo_reqheight()
        height = max(view, need)  # si sobra espacio, el contenido se estira; si falta, se desplaza
        self.canvas.itemconfigure(self._win, width=width, height=height)
        self.canvas.configure(scrollregion=(0, 0, width, height))
        show = need > view
        if show and not self._bar_visible:
            self.bar.grid(row=0, column=1, sticky="ns")
            self._bar_visible = True
        elif not show and self._bar_visible:
            self.bar.grid_remove()
            self._bar_visible = False

    def _wheel(self, event):
        if self._bar_visible:
            self.canvas.yview_scroll(int(-event.delta / 120), "units")


def _resource(name):
    """Ruta de un archivo incluido (sirve tanto en el código como en el .exe)."""
    import os
    import sys
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


class App(tk.Tk):
    def _set_icon(self):
        try:
            self.iconbitmap(_resource("recursos/logo.ico"))
        except Exception:
            try:
                self._icon_img = tk.PhotoImage(file=_resource("recursos/logo.png"))
                self.iconphoto(True, self._icon_img)
            except Exception:
                pass

    def __init__(self):
        try:  # nitidez en pantallas de alta densidad (Windows)
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
        super().__init__()

        self.cfg = config.load()
        self.engine = engine.Engine(on_event=self._engine_event)
        self.camera = camera.DelayedCamera(on_event=self._engine_event)
        self.subtitler = subtitles.Subtitler(self.camera, None, on_event=self._engine_event)
        self.subtitler.mask_fn = self._mask_for_subtitles
        self.subs_server = subs_server.SubsServer(self.subtitler.web_track, int(self.cfg.get("subs_web_port", 8765)))
        self.cameras = []
        self._warned_unknown = set()
        self.events = queue.Queue()
        self.inputs, self.outputs = [], []
        self.model_path = None  # se busca según el idioma elegido
        self._fullscreen = False

        self.title("MRnode voz")
        self._set_icon()
        self.configure(bg=BG)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.minsize(self.MIN_W, self.MIN_H)  # por debajo de esto los textos y botones se amontonarían
        self._set_initial_geometry(sw, sh)

        self._build_style()
        self._build_header()
        self._build_body()
        self._refresh_devices()
        self._init_cameras()
        self._refresh_model_status()
        self._load_words()

        self.bind("<F11>", lambda e: self.toggle_fullscreen())
        self.bind("<Escape>", lambda e: self._exit_fullscreen())
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll)
        self.after(800, self._preload_model)   # con la ventana ya abierta

    # ------------------------------------------------------------------ ventana
    MIN_W, MIN_H = 480, 540

    def _set_initial_geometry(self, sw, sh):
        saved = self.cfg.get("geometry") or ""
        if saved:
            try:
                w, h = (int(v) for v in saved.split("+")[0].split("x"))
                if self.MIN_W <= w <= sw and self.MIN_H <= h <= sh:
                    self.geometry("%dx%d" % (w, h))
                    return
            except ValueError:
                pass
        w = min(640, max(self.MIN_W, int(sw * 0.45)))
        h = min(max(self.MIN_H, int(sh * 0.88)), 900)
        self.geometry("%dx%d+%d+%d" % (w, h, (sw - w) // 2, max(0, (sh - h) // 4)))

    def toggle_fullscreen(self):
        self._fullscreen = not self._fullscreen
        self.attributes("-fullscreen", self._fullscreen)
        self.btn_full.config(text="✕" if self._fullscreen else "⛶")

    def _exit_fullscreen(self):
        if self._fullscreen:
            self.toggle_fullscreen()

    # ------------------------------------------------------------------ estilo
    def _build_style(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=FIELD, background="#000000", foreground=WHITE,
                        arrowcolor=WHITE, bordercolor=BORDER2, lightcolor=BORDER2, darkcolor=BORDER2,
                        selectbackground=FIELD, selectforeground=WHITE, padding=3)
        style.map("TCombobox", fieldbackground=[("readonly", FIELD)],
                  foreground=[("readonly", WHITE)], background=[("active", "#262626")],
                  bordercolor=[("focus", RED_HI)])
        self.option_add("*TCombobox*Listbox.background", FIELD)
        self.option_add("*TCombobox*Listbox.foreground", WHITE)
        self.option_add("*TCombobox*Listbox.selectBackground", RED)
        self.option_add("*TCombobox*Listbox.selectForeground", WHITE)
        self.option_add("*TCombobox*Listbox.font", FONT)
        style.configure("Vertical.TScrollbar", background=RED, troughcolor="#000000",
                        bordercolor="#000000", arrowcolor=WHITE, lightcolor=RED, darkcolor=RED, arrowsize=14)
        style.map("Vertical.TScrollbar", background=[("active", RED_HI)])
        style.configure("Horizontal.TProgressbar", troughcolor=FIELD, background=RED,
                        bordercolor=BORDER2, lightcolor=RED, darkcolor=RED, thickness=14)
        style.configure("Horizontal.TScale", background=RED, troughcolor="#2a2a2a", bordercolor=BORDER2,
                        lightcolor=RED, darkcolor=RED, sliderthickness=16, troughrelief="flat")
        style.map("Horizontal.TScale", background=[("active", RED_HI), ("disabled", "#555555")],
                  lightcolor=[("disabled", "#555555")], darkcolor=[("disabled", "#555555")])

    # ------------------------------------------------------------------ cabecera
    def _build_header(self):
        header = tk.Frame(self, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        header.pack(fill="x", padx=6, pady=(6, 3))
        header.columnconfigure(1, weight=1)

        title = tk.Frame(header, bg=PANEL)
        title.grid(row=0, column=0, padx=10, pady=6, sticky="w")
        tk.Label(title, text="MRnode", bg=PANEL, fg=WHITE, font=("Segoe UI", 13, "bold")).pack(side="left")
        tk.Label(title, text=" voz", bg=PANEL, fg=RED_HI, font=("Segoe UI", 13, "bold")).pack(side="left")
        tk.Label(title, text="  v" + config.VERSION, bg=PANEL, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", pady=(4, 0))

        self.header_status = tk.Label(header, text="● Apagado", bg=PANEL, fg=MUTED, font=FONT_B)
        self.header_status.grid(row=0, column=1)

        actions = tk.Frame(header, bg=PANEL)
        actions.grid(row=0, column=2, padx=8, sticky="e")
        self.btn_full = make_button(actions, "⛶", self.toggle_fullscreen, "neutral")
        self.btn_full.pack(side="left", padx=3)
        # Botón de donación: se completa cuando se tenga el enlace/código de PayPal.
        make_button(actions, "♥ Donar", self._donate, "green").pack(side="left", padx=3)

    def _donate(self):
        try:
            webbrowser.open(config.DONATE_URL)
        except Exception:
            messagebox.showinfo("Donar", "Abre este enlace en tu navegador:\n" + config.DONATE_URL)

    # ------------------------------------------------------------------ cuerpo
    def _build_body(self):
        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=6, pady=(3, 6))
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)

        self.mod1 = self._module(body, 0, "Voz · Cámara · Subtítulos")
        scroll = ScrollFrame(self.mod1)
        scroll.pack(fill="both", expand=True)
        self._build_module1(scroll.inner)
        self._autowrap(scroll.inner)

    def _module(self, parent, col, title):
        frame = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        frame.grid(row=0, column=col, sticky="nsew", padx=3)
        bar = tk.Frame(frame, bg=PANEL)
        bar.pack(fill="x")
        tk.Frame(bar, bg=RED, width=3).pack(side="left", fill="y")
        tk.Label(bar, text=title, bg=PANEL, fg=WHITE, font=FONT_H, anchor="w").pack(
            side="left", padx=8, pady=6)
        tk.Frame(frame, bg=BORDER, height=1).pack(fill="x")
        inner = tk.Frame(frame, bg=PANEL)
        inner.pack(fill="both", expand=True, padx=8, pady=6)
        return inner

    # ------------------------------------------------------------------ módulo 1
    def _row(self, parent, label):
        row = tk.Frame(parent, bg=PANEL)
        row.pack(fill="x", pady=2)
        tk.Label(row, text=label, bg=PANEL, fg=MUTED, font=FONT, width=16, anchor="w").pack(side="left")
        return row

    def _build_module1(self, p):
        # Idioma que hablas
        lang_names = [info["name"] for info in config.LANGS.values()]
        r = self._row(p, "Idioma")
        self.cmb_lang = ttk.Combobox(r, state="readonly", font=FONT, values=lang_names)
        self.cmb_lang.set(config.LANGS.get(self.cfg.get("language"), config.LANGS[config.DEFAULT_LANG])["name"])
        self.cmb_lang.bind("<<ComboboxSelected>>", lambda e: self._lang_changed())
        self.cmb_lang.pack(side="left", fill="x", expand=True)

        r = self._row(p, "Precisión")
        self.cmb_quality = ttk.Combobox(r, state="readonly", font=FONT,
                                        values=["Alta (modelo grande)", "Rápida (modelo pequeño)"])
        self.cmb_quality.set("Rápida (modelo pequeño)" if self.cfg.get("model_quality") == "rapida"
                             else "Alta (modelo grande)")
        self.cmb_quality.bind("<<ComboboxSelected>>", lambda e: self._quality_changed())
        self.cmb_quality.pack(side="left", fill="x", expand=True)

        # Dispositivos
        r = self._row(p, "Micrófono")
        self.cmb_in = ttk.Combobox(r, state="readonly", font=FONT)
        self.cmb_in.pack(side="left", fill="x", expand=True)
        r = self._row(p, "Salida virtual")
        self.cmb_out = ttk.Combobox(r, state="readonly", font=FONT)
        self.cmb_out.pack(side="left", fill="x", expand=True)
        r = tk.Frame(p, bg=PANEL)
        r.pack(fill="x", pady=(0, 2))
        make_button(r, "↻ Buscar", self._refresh_devices, "neutral").pack(side="left")
        make_button(r, "♪ Probar salida", self._test_output, "neutral").pack(side="left", padx=4)

        # Retraso
        r = self._row(p, "Retraso")
        self.var_delay = tk.DoubleVar(value=float(self.cfg.get("delay", 4.0)))
        self.scl_delay = Slider(r, self.var_delay, 0.6, 6.0, 0.1, " s", fmt="%.1f")
        self.scl_delay.pack(side="left", fill="x", expand=True)

        # Ajuste fino del pitido
        r = self._row(p, "Adelantar pitido")
        self.var_lead = tk.IntVar(value=int(self.cfg.get("beep_lead_ms", 0)))
        Slider(r, self.var_lead, 0, 800, 10, " ms", command=self._lead_changed, fmt="%d").pack(
            side="left", fill="x", expand=True)
        tk.Label(p, text="Si el pitido empieza tarde en frases largas, súbelo (se aplica al instante).",
                 bg=PANEL, fg=MUTED, font=("Segoe UI", 8), anchor="w", justify="left",
                 wraplength=300).pack(fill="x")

        # Sonido de censura
        r = self._row(p, "Sonido")
        self.var_mode = tk.StringVar(value=self.cfg.get("mode", "pitido"))
        for text, val in (("Pitido", "pitido"), ("Silencio", "silencio")):
            self._radio(r, text, self.var_mode, val, self._sound_changed)

        # Coincidencia
        r = self._row(p, "Coincidencia")
        self.var_match = tk.StringVar(value=self.cfg.get("match", "parecida"))
        self._radio(r, "Exacta", self.var_match, "exacta", self._sound_changed)
        self._radio(r, "Parecida", self.var_match, "parecida", self._sound_changed)
        self._radio(r, "Raíz", self.var_match, "raiz", self._sound_changed)

        self.var_sensitive = tk.BooleanVar(value=bool(self.cfg.get("sensitive", False)))
        self._check(p, "Modo sensible (detecta más, pero puede tapar de más)",
                    self.var_sensitive, self._sensitive_changed)
        self.var_heard = tk.BooleanVar(value=bool(self.cfg.get("show_heard", True)))
        self._check(p, "Mostrar en el registro lo que escucha", self.var_heard, self._save)

        # Audio del escritorio (opcional): sale junto con la voz por el micrófono virtual
        self.var_desktop = tk.BooleanVar(value=bool(self.cfg.get("desktop_audio", False)))
        self._check(p, "Mezclar el audio del escritorio con mi voz (sale junto por el micrófono virtual)",
                    self.var_desktop, self._save)
        r = self._row(p, "Vol. escritorio")
        self.var_desktop_gain = tk.IntVar(value=int(self.cfg.get("desktop_gain", 70)))
        Slider(r, self.var_desktop_gain, 0, 100, 1, " %", fmt="%d",
               command=lambda v: self.engine.update_desktop_gain(float(v) / 100.0)).pack(
            side="left", fill="x", expand=True)
        tk.Label(p, text="Es todo lo que suena en la salida predeterminada de Windows (no se censura). "
                         "La salida predeterminada NO puede ser el cable virtual.",
                 bg=PANEL, fg=MUTED, font=FONT, anchor="w", justify="left", wraplength=360).pack(fill="x")

        # Cámara virtual (mismo retraso que el audio)
        tk.Frame(p, bg=BORDER, height=1).pack(fill="x", pady=(8, 4))
        tk.Label(p, text="Cámara virtual (mismo retraso que el audio)", bg=PANEL, fg=WHITE,
                 font=FONT_B, anchor="w").pack(fill="x")
        self.var_cam_on = tk.BooleanVar(value=bool(self.cfg.get("camera_enabled", False)))
        self._check(p, "Usar la cámara junto con el filtro", self.var_cam_on, self._save)
        r = self._row(p, "Cámara")
        self.cmb_cam = ttk.Combobox(r, state="readonly", font=FONT)
        self.cmb_cam.pack(side="left", fill="x", expand=True)
        r = tk.Frame(p, bg=PANEL)
        r.pack(fill="x", pady=(0, 2))
        make_button(r, "↻ Buscar cámaras", self._refresh_cameras, "neutral").pack(side="left")
        r = self._row(p, "Ajuste fino")
        self.var_cam_offset = tk.IntVar(value=int(self.cfg.get("camera_offset_ms", 0)))
        self.scl_cam = Slider(r, self.var_cam_offset, -500, 500, 10, " ms", fmt="%d")
        self.scl_cam.pack(side="left", fill="x", expand=True)
        tk.Label(p, text="En OBS: Fuente → Dispositivo de captura de video → «%s». "
                         "Si la imagen llega antes o después que la voz, mueve el ajuste fino."
                         % camera.DEVICE_NAME,
                 bg=PANEL, fg=MUTED, font=("Segoe UI", 8), anchor="w", justify="left",
                 wraplength=300).pack(fill="x")

        # Subtítulos para OBS (enlace local con fondo transparente)
        tk.Frame(p, bg=BORDER, height=1).pack(fill="x", pady=(8, 4))
        tk.Label(p, text="Subtítulos para OBS", bg=PANEL, fg=RED_LIGHT, font=FONT_B, anchor="w").pack(fill="x", pady=(0, 2))
        self.var_subs_on = tk.BooleanVar(value=bool(self.cfg.get("subs_enabled", False)))
        self._check(p, "Activar subtítulos (se muestran en un enlace aparte)", self.var_subs_on, self._subs_changed)
        r = tk.Frame(p, bg=PANEL)
        r.pack(fill="x", pady=(0, 2))
        self.ent_link = tk.Entry(r, font=FONT, bg=FIELD, fg=TEXT, readonlybackground=FIELD,
                                 relief="flat", state="readonly")
        self.ent_link.pack(side="left", fill="x", expand=True, ipady=3)
        make_button(r, "Copiar enlace", self._copy_link, "red").pack(side="left", padx=(4, 0))
        tk.Label(p, text="En OBS: Fuentes > + > Navegador > pega el enlace. Fondo transparente; "
                         "tú lo colocas y lo escalas donde quieras.",
                 bg=PANEL, fg=MUTED, font=("Segoe UI", 8), anchor="w", justify="left",
                 wraplength=300).pack(fill="x", pady=(0, 3))
        self.var_subs_pos = tk.StringVar(value="abajo")      # la posición se ajusta en OBS
        self.var_subs_size = tk.StringVar(value="mediana")   # y el tamaño también
        tk.Label(p, text="Los subtítulos salen en el idioma en que hablas (el que elegiste arriba).",
                 bg=PANEL, fg=MUTED, font=FONT_S, anchor="w", justify="left",
                 wraplength=300).pack(fill="x", pady=(0, 2))
        tk.Label(p, text="Las palabras de tu lista salen como *** también en los subtítulos.",
                 bg=PANEL, fg=MUTED, font=("Segoe UI", 8), anchor="w", justify="left",
                 wraplength=300).pack(fill="x")

        # Encender / apagar
        self.btn_toggle = make_button(p, "ACTIVAR FILTRO", self._toggle, "green")
        self.btn_toggle.pack(fill="x", pady=(8, 2), ipady=4)
        self.lbl_status = tk.Label(p, text="Apagado. Elige micrófono y salida y pulsa activar.",
                                   bg=PANEL, fg=MUTED, font=FONT, anchor="w", justify="left", wraplength=300)
        self.lbl_status.pack(fill="x")
        self.meter = ttk.Progressbar(p, maximum=100, style="Horizontal.TProgressbar")
        self.meter.pack(fill="x", pady=(3, 6))

        # Lista de palabras
        self.lbl_words = tk.Label(p, text="Palabras o frases a censurar", bg=PANEL, fg=WHITE,
                                  font=FONT_B, anchor="w")
        self.lbl_words.pack(fill="x")
        tk.Label(p, text="Separa con comas. Con espacios es una frase: «hijo de puta».",
                 bg=PANEL, fg=MUTED, font=("Segoe UI", 8), anchor="w").pack(fill="x")
        r = tk.Frame(p, bg=PANEL)
        r.pack(fill="x", pady=3)
        self.ent_word = tk.Entry(r, bg=FIELD, fg=TEXT, insertbackground=TEXT, relief="flat", font=FONT,
                                 highlightthickness=1, highlightbackground=BORDER2, highlightcolor=RED)
        self.ent_word.pack(side="left", fill="x", expand=True, ipady=3)
        self.ent_word.bind("<Return>", lambda e: self._add_word())
        make_button(r, "Agregar", self._add_word, "red").pack(side="left", padx=(4, 0))

        lst = tk.Frame(p, bg=PANEL)
        lst.pack(fill="both", expand=True)
        sb = ttk.Scrollbar(lst, orient="vertical", style="Vertical.TScrollbar")
        self.lst_words = tk.Listbox(lst, bg=FIELD, fg=TEXT, selectbackground=RED, selectforeground=WHITE,
                                    relief="flat", highlightthickness=1, highlightbackground=BORDER2,
                                    font=FONT, activestyle="none", exportselection=False,
                                    yscrollcommand=sb.set, height=4)
        sb.config(command=self.lst_words.yview)
        sb.pack(side="right", fill="y")
        self.lst_words.pack(side="left", fill="both", expand=True)
        self.lst_words.bind("<Delete>", lambda e: self._remove_word())

        r = tk.Frame(p, bg=PANEL)
        r.pack(fill="x", pady=3)
        make_button(r, "Quitar", self._remove_word, "neutral").pack(side="left")
        make_button(r, "Importar", self._import_words, "neutral").pack(side="left", padx=4)
        make_button(r, "Exportar", self._export_words, "neutral").pack(side="left")
        make_button(r, "Vaciar", self._clear_words, "crimson").pack(side="left")

        # Modelo de voz
        r = tk.Frame(p, bg=PANEL)
        r.pack(fill="x", pady=(2, 2))
        self.lbl_model = tk.Label(r, text="", bg=PANEL, fg=MUTED, font=FONT, anchor="w")
        self.lbl_model.pack(side="left", fill="x", expand=True)
        self.btn_model = make_button(r, "Descargar modelo (39 MB)", self._download_model, "green")
        self.btn_model.pack(side="right")
        make_button(p, "Modelos e idiomas descargados…", self._open_models, "neutral").pack(fill="x", pady=(2, 2))

        # Registro
        self.lbl_stats = tk.Label(p, text="", bg=PANEL, fg=MUTED, font=FONT, anchor="w")
        self.lbl_stats.pack(fill="x")
        self.txt_log = tk.Text(p, height=8, bg=FIELD, fg=TEXT, relief="flat", font=FONT_MONO,
                               highlightthickness=1, highlightbackground=BORDER2, state="disabled", wrap="word")
        self.txt_log.pack(fill="x", pady=(2, 0))
        self._update_stats()

    def _check(self, parent, text, var, command):
        tk.Checkbutton(parent, text=text, variable=var, command=command, bg=PANEL, fg=WHITE,
                       selectcolor="#000000", activebackground=PANEL, activeforeground=WHITE, font=FONT,
                       bd=0, highlightthickness=0, anchor="w", justify="left",
                       wraplength=420).pack(fill="x", pady=1)

    def _radio(self, parent, text, var, value, command):
        tk.Radiobutton(parent, text=text, variable=var, value=value, command=command, bg=PANEL, fg=WHITE,
                       selectcolor="#000000", activebackground=PANEL, activeforeground=WHITE, font=FONT,
                       bd=0, highlightthickness=0).pack(side="left", padx=(0, 8))

    # ------------------------------------------------------------------ dispositivos
    def _refresh_devices(self):
        try:
            self.inputs, self.outputs = engine.list_devices()
        except engine.EngineError as exc:
            self.inputs, self.outputs = [], []
            self._set_status(str(exc).split("\n")[0], error=True)
        in_names = [d["name"] for d in self.inputs]
        out_names = [d["name"] for d in self.outputs]
        self.cmb_in["values"] = in_names
        self.cmb_out["values"] = out_names

        want_in = self.cfg.get("input_device")
        want_out = self.cfg.get("output_device") or engine.guess_virtual_output(self.outputs)
        self.cmb_in.set(want_in if want_in in in_names else (in_names[0] if in_names else ""))
        self.cmb_out.set(want_out if want_out in out_names else "")

    def _refresh_cameras(self):
        if self.camera.running:
            messagebox.showinfo("Cámara", "Detén el filtro antes de buscar cámaras.")
            return
        self.cmb_cam["values"] = ["Buscando cámaras…"]
        self.cmb_cam.set("Buscando cámaras…")

        def work():
            try:
                self.events.put(("cameras", camera.list_cameras()))
            except camera.CameraError as exc:
                self.events.put(("cameras_error", str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def _init_cameras(self):
        saved = int(self.cfg.get("camera_index", 0))
        placeholder = "Cámara %d" % saved
        self.cmb_cam["values"] = [placeholder]
        self.cmb_cam.set(placeholder)
        if self.cfg.get("camera_enabled"):
            self._refresh_cameras()  # solo si ya la usabas: abre las cámaras un instante para listarlas

    def _camera_index(self):
        name = self.cmb_cam.get()
        for cam in self.cameras:
            if cam["name"] == name:
                return cam["index"]
        return int(self.cfg.get("camera_index", 0))

    def _camera_offset_changed(self, value):
        try:
            self.camera.set_offset(int(float(value)))
        except (TypeError, ValueError):
            pass

    def _device_index(self, devices, name):
        for d in devices:
            if d["name"] == name:
                return d["index"]
        return None

    def _test_output(self):
        idx = self._device_index(self.outputs, self.cmb_out.get())
        if idx is None:
            messagebox.showwarning("Salida", "Primero elige la salida virtual.")
            return
        try:
            also = engine.play_test_tone(idx)
            self._log("Tono de prueba enviado a «%s»%s. Si usas el cable virtual, solo lo oyes donde lo "
                      "monitorees (OBS o «Escuchar este dispositivo»)."
                      % (self.cmb_out.get(), " y a tus altavoces predeterminados" if also else ""))
        except engine.EngineError as exc:
            messagebox.showerror("Salida", str(exc))

    # ------------------------------------------------------------------ palabras
    def _load_words(self):
        self.lst_words.delete(0, "end")
        for w in self.cfg.get("words", []):
            self.lst_words.insert("end", w)
        self._words_changed(save=False)

    def _current_words(self):
        return list(self.lst_words.get(0, "end"))

    def _add_word(self):
        text = self.ent_word.get().strip()
        self.ent_word.delete(0, "end")
        existing = {normalize_entry(w) for w in self._current_words()}
        for raw in text.replace("\n", ",").split(","):
            raw = " ".join(raw.split()).lower()
            norm = normalize_entry(raw)
            if norm and norm not in existing:
                self.lst_words.insert("end", raw)
                existing.add(norm)
        self._words_changed()

    def _remove_word(self):
        for i in reversed(self.lst_words.curselection()):
            self.lst_words.delete(i)
        self._words_changed()

    def _clear_words(self):
        if self.lst_words.size() and messagebox.askyesno("Vaciar", "¿Borrar toda la lista de palabras?"):
            self.lst_words.delete(0, "end")
            self._words_changed()

    WORDS_HEADER = (
        "# MRnode voz - lista de palabras a censurar\n"
        "# Formato: una palabra o frase por línea (también se aceptan varias separadas por comas).\n"
        "# Una frase son varias palabras juntas, por ejemplo:  hijo de puta\n"
        "# Las líneas que empiezan con # son comentarios y se ignoran.\n"
        "# Para importarla: botón «Importar» y elige este archivo.\n\n")

    def _export_words(self):
        words = self._current_words()
        if not words:
            messagebox.showinfo("Exportar", "La lista está vacía: no hay nada que exportar.")
            return
        path = filedialog.asksaveasfilename(title="Exportar lista de palabras", defaultextension=".txt",
                                            initialfile="palabras-mrnode.txt",
                                            filetypes=[("Texto", "*.txt"), ("Todos", "*.*")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8", newline="\r\n") as f:
                f.write(self.WORDS_HEADER + "\n".join(words) + "\n")
        except OSError as exc:
            messagebox.showerror("Exportar", str(exc))
            return
        self._log("Lista exportada (%d palabras): %s" % (len(words), path))

    def _import_words(self):
        path = filedialog.askopenfilename(title="Importar lista de palabras",
                                          filetypes=[("Texto", "*.txt"), ("Todos", "*.*")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8-sig", errors="ignore") as f:
                lines = f.read().splitlines()
        except OSError as exc:
            messagebox.showerror("Importar", str(exc))
            return
        keep = [ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]
        self.ent_word.delete(0, "end")
        self.ent_word.insert(0, ",".join(keep))
        self._add_word()

    def _words_changed(self, save=True):
        words = self._current_words()
        self.lbl_words.config(text="Palabras o frases a censurar (%d)" % len(words))
        self.engine.update_words(words)
        if save:
            self._save()

    def _sound_changed(self):
        self.engine.update_sound(self.var_mode.get(), self.cfg.get("beep_volume", 0.35), self.var_match.get())
        self._save()

    # ------------------------------------------------------------------ subtítulos
    def _apply_subs(self):
        web = bool(self.var_subs_on.get())
        self.subtitler.audio_delay = float(self.var_delay.get()) if hasattr(self, "var_delay") else 1.5
        self.subtitler.configure(bool(self.var_subs_on.get()), self._lang_code(), self._lang_code(),
                                 self.var_subs_pos.get(), self.var_subs_size.get(),
                                 in_camera=False, web=web)
        self.subs_server.position = self.var_subs_pos.get()
        self.subs_server.size = self.var_subs_size.get()
        if web:
            try:
                self.subs_server.start()
                url = self.subs_server.url
            except OSError:
                url = "No se pudo abrir el puerto %d (¿ya hay otra MRnode abierta?)" % self.subs_server.port
        else:
            self.subs_server.stop()
            url = "Activa los subtítulos para ver el enlace"
        self.ent_link.config(state="normal")
        self.ent_link.delete(0, "end")
        self.ent_link.insert(0, url)
        self.ent_link.config(state="readonly")

    def _copy_link(self):
        url = self.ent_link.get()
        if url.startswith("http"):
            self.clipboard_clear()
            self.clipboard_append(url)
            self._log("Enlace copiado. En OBS: Fuentes > Navegador > pega el enlace (ancho 1280, alto 720).")

    def _subs_changed(self):
        self._apply_subs()
        self._save()

    def _sensitive_changed(self):
        if self.engine.running:
            self._log("El modo sensible se aplica al volver a activar el filtro.")
        self._save()

    # ------------------------------------------------------------------ modelo
    @staticmethod
    def _code_from_name(name, default):
        for code, info in config.LANGS.items():
            if info["name"] == name:
                return code
        return default

    def _lang_code(self):
        return self._code_from_name(self.cmb_lang.get(), config.DEFAULT_LANG)

    def _lang_changed(self):
        if self.engine.running:
            messagebox.showinfo("Idioma", "Detén el filtro para cambiar de idioma.")
            self.cmb_lang.set(config.LANGS.get(self.cfg.get("language"), config.LANGS[config.DEFAULT_LANG])["name"])
            return
        self._refresh_model_status()
        self._preload_model()
        self._save()

    def _autowrap(self, root):
        """Los textos largos se reacomodan al ancho de la ventana en vez de cortarse o amontonarse."""
        def apply(widget):
            for child in widget.winfo_children():
                try:
                    if child.winfo_class() in ("Label", "Checkbutton") and int(str(child.cget("wraplength")) or 0) > 0:
                        child.bind("<Configure>", lambda e, w=child: w.config(wraplength=max(120, e.width - 6)))
                except (tk.TclError, ValueError):
                    pass
                apply(child)
        apply(root)

    def _lead_changed(self, value):
        self.engine.update_lead(float(value))
        if hasattr(self, "btn_toggle"):   # la ventana ya está armada
            self._save()

    def _open_models(self):
        import sys
        win = getattr(self, "_models_win", None)
        if win is not None and win.winfo_exists():
            win.lift()
            return
        self._models_win = models_window.ModelsWindow(self, sys.modules[__name__])

    def _quality(self):
        return "rapida" if self.cmb_quality.get().startswith("Rápida") else "alta"

    def _quality_changed(self):
        if self.engine.running:
            messagebox.showinfo("Precisión", "Detén el filtro para cambiar la precisión.")
            self.cmb_quality.set("Rápida (modelo pequeño)" if self.cfg.get("model_quality") == "rapida"
                                 else "Alta (modelo grande)")
            return
        self._refresh_model_status()
        self._preload_model()
        self._save()

    def _preload_model(self):
        """Carga el modelo en segundo plano para que «Activar» sea casi instantáneo."""
        path, _kind = engine.best_model(self._lang_code(), self._quality())
        if not path:
            return

        def work():
            try:
                engine.load_model(path)
            except engine.EngineError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _refresh_model_status(self):
        lang = self._lang_code()
        info = config.LANGS[lang]
        want_big = self._quality() == "alta" and config.has_big(lang)
        self.model_path, kind = engine.best_model(lang, self._quality())
        self._model_download_big = want_big and kind != "grande"
        if self._quality() == "alta" and not config.has_big(lang):
            note = " (este idioma solo tiene modelo pequeño)"
        else:
            note = ""
        if self.model_path and not self._model_download_big:
            self.lbl_model.config(text="Modelo de voz (%s): ✔ %s%s" % (info["name"], kind, note), fg=GREEN_FG)
            self.btn_model.pack_forget()
        elif self.model_path:
            self.lbl_model.config(text="Modelo de voz (%s): usando el pequeño; falta el grande" % info["name"],
                                  fg=RED_LIGHT)
            self.btn_model.config(state="normal", text="Descargar modelo grande (%s)" % info["big_size"])
            self.btn_model.pack(side="right")
        else:
            size = info["big_size"] if want_big else info["size"]
            self.lbl_model.config(text="Modelo de voz (%s): ✘ falta" % info["name"], fg=RED_LIGHT)
            self.btn_model.config(state="normal", text="Descargar modelo (%s)" % size)
            self.btn_model.pack(side="right")

    def _download_model(self):
        lang = self._lang_code()
        big = bool(getattr(self, "_model_download_big", False)) or (
            self._quality() == "alta" and config.has_big(lang) and not engine.find_model(lang, True))
        if big and not messagebox.askyesno(
                "Modelo grande", "El modelo grande de %s pesa %s y necesita unos 4 GB de memoria RAM.\n"
                "Es mucho más preciso para la censura. ¿Descargarlo?" % (config.LANGS[lang]["name"],
                                                                        config.LANGS[lang]["big_size"])):
            return
        self.btn_model.config(state="disabled", text="Descargando… 0%")

        def progress(frac):
            self.events.put(("model_progress", frac))

        def work():
            try:
                engine.download_model(lang, progress, big=big)
                self.events.put(("model_done", None))
            except engine.EngineError as exc:
                self.events.put(("model_error", str(exc)))

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------------ encender / apagar
    def _toggle(self):
        if getattr(self, "_starting", False):
            return
        if self.engine.running:
            self._stop()
        else:
            self._start()

    def _start(self):
        in_idx = self._device_index(self.inputs, self.cmb_in.get())
        out_idx = self._device_index(self.outputs, self.cmb_out.get())
        if in_idx is None or out_idx is None:
            messagebox.showwarning("Dispositivos", "Elige el micrófono y la salida virtual.")
            return
        if self.cmb_in.get() == self.cmb_out.get():
            messagebox.showwarning("Dispositivos", "La entrada y la salida no pueden ser el mismo dispositivo.")
            return
        if not self._current_words():
            if not messagebox.askyesno("Sin palabras", "La lista está vacía: no se censurará nada. ¿Activar igual?"):
                return
        self._warned_unknown = set()
        self.model_path, _kind = engine.best_model(self._lang_code(), self._quality())
        words = self._current_words()
        kwargs = dict(delay=float(self.var_delay.get()), mode=self.var_mode.get(),
                      beep_volume=float(self.cfg.get("beep_volume", 0.35)),
                      match=self.var_match.get(), sensitive=bool(self.var_sensitive.get()),
                      lead_ms=int(self.var_lead.get()), desktop=bool(self.var_desktop.get()),
                      desktop_gain=float(self.var_desktop_gain.get()) / 100.0)
        cam_args = None
        if self.var_cam_on.get():
            cam_args = (self._camera_index(), float(self.var_delay.get()), int(self.var_cam_offset.get()))

        # Todo lo lento (modelo, audio, cámara) ocurre en segundo plano: la ventana no se congela.
        self._starting = True
        self.btn_toggle.config(text="INICIANDO…", state="disabled")
        self.header_status.config(text="● Iniciando…", fg=MUTED)
        self._set_status("Iniciando… cargando el modelo de voz (la primera vez tarda unos segundos).")
        model_path = self.model_path

        def work_engine():
            try:
                self.engine.start(in_idx, out_idx, model_path, words, **kwargs)
                self.events.put(("start_ok", None))
            except engine.EngineError as exc:
                self.events.put(("start_error", str(exc)))

        def work_camera():
            try:
                self.camera.start(*cam_args)
                self.events.put(("cam_ok", None))
            except camera.CameraError as exc:
                self.events.put(("cam_error", str(exc)))

        threading.Thread(target=work_engine, daemon=True).start()
        if cam_args:
            threading.Thread(target=work_camera, daemon=True).start()

    def _on_started(self):
        self._starting = False
        self.btn_toggle.config(text="DETENER FILTRO", state="normal", bg="#000000", fg=RED_LIGHT,
                               activebackground="#2a0000", highlightbackground=RED, highlightcolor=RED)
        self.scl_delay.config(state="disabled")
        self.cmb_in.config(state="disabled")
        self.cmb_out.config(state="disabled")
        self.header_status.config(text="● FILTRO ACTIVO", fg=RED_LIGHT)
        self._set_status("Activo. Retraso de %.1f s. En OBS/Discord elige como micrófono: %s"
                         % (self.var_delay.get(), self.cmb_out.get()))
        self.cmb_cam.config(state="disabled")
        self.cmb_lang.config(state="disabled")
        self._apply_subs()
        self._save()

    def _on_start_failed(self, message):
        self._starting = False
        self.camera.stop()
        self.btn_toggle.config(text="ACTIVAR FILTRO", state="normal", bg=RED, fg=WHITE,
                               activebackground=RED_HI, highlightbackground=RED_HI, highlightcolor=RED_HI)
        self.header_status.config(text="● Apagado", fg=MUTED)
        self._set_status("No se pudo activar.", error=True)
        messagebox.showerror("MRnode voz", message)

    def _stop(self):
        self.engine.stop()
        self.camera.stop()
        self.subtitler.stop()
        self.btn_toggle.config(text="ACTIVAR FILTRO", bg=RED, fg=WHITE, activebackground=RED_HI,
                               highlightbackground=RED_HI, highlightcolor=RED_HI)
        self.scl_delay.config(state="normal")
        self.cmb_in.config(state="readonly")
        self.cmb_out.config(state="readonly")
        self.header_status.config(text="● Apagado", fg=MUTED)
        self.cmb_cam.config(state="readonly")
        self.cmb_lang.config(state="readonly")
        self.meter["value"] = 0
        self._set_status("Apagado.")

    def _set_status(self, text, error=False):
        self.lbl_status.config(text=text, fg=RED_LIGHT if error else MUTED)

    # ------------------------------------------------------------------ eventos y refresco
    def _engine_event(self, ev):  # llega desde otro hilo
        if ev.get("type") == "oido":
            self.subtitler.submit(ev["text"], ev.get("t", time.monotonic()))
        self.events.put(("engine", ev))

    def _mask_for_subtitles(self, text):
        pipeline = self.engine.pipeline
        if pipeline is None:
            return text.split(), False
        return pipeline.mask_text(text)

    def _log(self, text):
        self.txt_log.config(state="normal")
        self.txt_log.insert("end", time.strftime("%H:%M:%S ") + text + "\n")
        self.txt_log.see("end")
        self.txt_log.config(state="disabled")

    def _update_stats(self):
        pl = self.engine.pipeline
        if pl is None:
            self.lbl_stats.config(text="Censuradas: 0 · Se escaparon: 0 · No detectadas: 0")
            return
        s = pl.stats
        self.lbl_stats.config(text="Censuradas: %d · Se escaparon: %d · No detectadas: %d"
                              % (s["censuradas"], s["escapes"], s["perdidas"]))

    def _poll(self):
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == "engine":
                    kind2 = data["type"]
                    pre = "[llamada] " if data.get("canal") else ""
                    if kind2 == "censurada":
                        extra = " (se escapó ~%d ms)" % data["escaped_ms"] if data["escaped_ms"] else ""
                        late = " [al cerrar la frase]" if data.get("late") else ""
                        self._log("%scensurada: %s%s%s" % (pre, data["word"], late, extra))
                    elif kind2 == "perdida":
                        extra = ""
                        if data.get("lag_ms") is not None:
                            extra = (" — Vosk la reconoció %d ms después de decirla y tu retraso es %d ms"
                                     % (data["lag_ms"], data["delay_ms"]))
                            if data["lag_ms"] + 300 > data["delay_ms"]:
                                extra += ". Sube el retraso a %.1f s o más"  % ((data["lag_ms"] + 500) / 1000.0)
                            if not data.get("timed"):
                                extra += " (sin tiempos exactos de Vosk)"
                        self._log("%sno se alcanzó a tapar: %s%s" % (pre, ", ".join(data["words"]), extra))
                    elif kind2 == "oido":
                        if self.var_heard.get():
                            self._log("%soyó: %s" % (pre, data["text"]))
                    elif kind2 == "desconocidas":
                        new = [w for w in data["words"] if w not in self._warned_unknown]
                        if new:
                            self._warned_unknown.update(new)
                            self._log("⚠ El modelo no conoce: %s. No puede escribirlas; mira en «oyó» "
                                      "cómo las escribe y agrega esa forma a la lista." % ", ".join(new))
                    elif kind2 == "sensible_off":
                        self._log("El modo sensible no se activó: el modelo no conoce ninguna de tus palabras.")
                    elif kind2 == "escritorio_error":
                        self._log("⚠ Audio del escritorio: " + data["text"])
                    elif kind2 == "camara_error":
                        self._log(data["text"])
                        self._set_status(data["text"], error=True)
                    elif kind2 == "subtitulo":
                        if self.var_heard.get():
                            self._log("subtítulo: %s   (original: %s)" % (data["text"], data.get("original", "")))
                    elif kind2 == "subs_error":
                        self._log("⚠ Subtítulos: %s" % data["text"])
                elif kind == "model_progress":
                    self.btn_model.config(text="Descargando… %d%%" % int(data * 100))
                elif kind == "model_done":
                    self._refresh_model_status()
                    self._preload_model()
                elif kind == "model_error":
                    self._refresh_model_status()
                    messagebox.showerror("Modelo de voz", data)
                elif kind == "cameras":
                    self.cameras = data
                    names = [c["name"] for c in data]
                    self.cmb_cam["values"] = names
                    saved = int(self.cfg.get("camera_index", 0))
                    pick = next((c["name"] for c in data if c["index"] == saved), names[0] if names else "")
                    self.cmb_cam.set(pick)
                    if not names:
                        self._log("No se encontró ninguna cámara (o está en uso por otro programa).")
                elif kind == "start_ok":
                    self._on_started()
                elif kind == "start_error":
                    self._on_start_failed(data)
                elif kind == "cam_ok":
                    self._log("Cámara virtual activa: «%s», con %.1f s de retraso." % (
                        self.camera.device, self.camera.total_delay))
                elif kind == "cam_error":
                    self._log("La cámara no se activó (el filtro de voz sigue funcionando).")
                    messagebox.showwarning("Cámara", data + "\n\nEl filtro de voz sigue funcionando sin cámara.")
                elif kind == "cameras_error":
                    self.cmb_cam["values"] = []
                    self.cmb_cam.set("")
                    messagebox.showwarning("Cámara", data)
        except queue.Empty:
            pass

        if self.engine.running and self.engine.pipeline:
            level = min(1.0, self.engine.pipeline.level_in * 6)
            self.meter["value"] = level * 100
            self._update_stats()
            if self.engine.backlog_seconds > 1.5:
                self._set_status("El equipo va justo: el reconocimiento se está atrasando.", error=True)
        self.after(100, self._poll)

    # ------------------------------------------------------------------ cierre
    def _save(self):
        self.cfg.update({
            "words": self._current_words(),
            "input_device": self.cmb_in.get(),
            "output_device": self.cmb_out.get(),
            "delay": float(self.var_delay.get()),
            "model_quality": self._quality(),
            "beep_lead_ms": int(self.var_lead.get()),
            "mode": self.var_mode.get(),
            "match": self.var_match.get(),
            "language": self._lang_code(),
            "subs_enabled": bool(self.var_subs_on.get()),
            "subs_web": bool(self.var_subs_on.get()),
            "sensitive": bool(self.var_sensitive.get()),
            "desktop_audio": bool(self.var_desktop.get()),
            "desktop_gain": int(self.var_desktop_gain.get()),
            "show_heard": bool(self.var_heard.get()),
            "camera_enabled": bool(self.var_cam_on.get()),
            "camera_index": self._camera_index(),
            "camera_offset_ms": int(self.var_cam_offset.get()),
        })
        if not self._fullscreen:
            self.cfg["geometry"] = "%dx%d" % (self.winfo_width(), self.winfo_height())
        config.save(self.cfg)

    def _on_close(self):
        try:
            self.engine.stop()
            self.camera.stop()
            self.subtitler.stop()
            self.subs_server.stop()
        finally:
            self._save()
            self.destroy()


def run():
    App().mainloop()
