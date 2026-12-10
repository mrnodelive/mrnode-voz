"""
MRnode voz - subtítulos dentro de la imagen de la cámara virtual.

  texto reconocido -> (se tapan tus palabras con ***) -> traducción -> dibujo con Pillow
                   -> SubtitleTrack -> la cámara lo mezcla en el cuadro que toca

Los subtítulos se programan con la hora a la que se dijo la frase más el retraso de la
cámara, así aparecen cuando en la imagen se ve hablar a la persona.
Pillow se carga solo al dibujar: si falta, el resto de la aplicación sigue funcionando.
"""

import os
import queue
import threading
import time

import numpy as np

import config
from core import has_cjk

# Alto de la letra como fracción del alto de la imagen.
SIZES = {"pequeña": 0.034, "mediana": 0.046}

_LATIN = ["segoeui.ttf", "arial.ttf", "calibri.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf",
          "NotoSans-Regular.ttf", "OpenSans[wdth,wght].ttf"]
_HANGUL = ["malgun.ttf", "malgunbd.ttf", "gulim.ttc", "NotoSansCJK-Regular.ttc", "NotoSansKR-Regular.otf",
           "NotoSansCJKkr-Regular.otf", "wqy-zenhei.ttc", "wqy-microhei.ttc"]
_HAN = ["msyh.ttc", "msyh.ttf", "simsun.ttc", "simhei.ttf", "NotoSansCJK-Regular.ttc",
        "NotoSansSC-Regular.otf", "NotoSansCJKsc-Regular.otf", "wqy-zenhei.ttc", "wqy-microhei.ttc"]

_KANA = ["yugothm.ttc", "meiryo.ttc", "msgothic.ttc", "yugothr.ttc", "NotoSansCJK-Regular.ttc",
         "NotoSansJP-Regular.otf", "NotoSansCJKjp-Regular.otf", "wqy-zenhei.ttc"]
_DEVANAGARI = ["nirmala.ttf", "Nirmala.ttc", "mangal.ttf", "NotoSansDevanagari-Regular.ttf"]

_font_index = None
_font_cache = {}


def _fonts_index():
    """Nombre de archivo (en minúsculas) -> ruta, de las carpetas de fuentes del sistema."""
    global _font_index
    if _font_index is None:
        index = {}
        dirs = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
                "/usr/share/fonts", "/Library/Fonts", os.path.expanduser("~/.fonts")]
        for base in dirs:
            if not os.path.isdir(base):
                continue
            for root, _dirs, files in os.walk(base):
                for name in files:
                    index.setdefault(name.lower(), os.path.join(root, name))
        _font_index = index
    return _font_index


def _is_hangul(text):
    return any("\uac00" <= c <= "\ud7af" or "\u1100" <= c <= "\u11ff" or "\u3130" <= c <= "\u318f" for c in text)


def _is_kana(text):
    return any("\u3040" <= c <= "\u30ff" for c in text)


def _is_devanagari(text):
    return any("\u0900" <= c <= "\u097f" for c in text)


def get_font(text, px):
    """Fuente que tenga las letras de este texto (coreano y chino necesitan una propia)."""
    from PIL import ImageFont
    if _is_hangul(text):
        names = _HANGUL
    elif _is_kana(text):
        names = _KANA
    elif _is_devanagari(text):
        names = _DEVANAGARI
    elif has_cjk(text):
        names = _HAN
    else:
        names = _LATIN
    key = (tuple(names[:1]), px)
    if key in _font_cache:
        return _font_cache[key]
    index = _fonts_index()
    font = None
    for name in names:
        path = index.get(name.lower())
        if path:
            try:
                font = ImageFont.truetype(path, px)
                break
            except Exception:
                continue
    if font is None:
        try:
            font = ImageFont.load_default(px)
        except Exception:
            font = ImageFont.load_default()
    _font_cache[key] = font
    return font


def _wrap(text, font, max_w):
    units = text.split(" ") if " " in text else list(text)
    sep = " " if " " in text else ""
    lines, line = [], ""
    for unit in units:
        trial = (line + sep + unit) if line else unit
        if font.getlength(trial) <= max_w or not line:
            line = trial
        else:
            lines.append(line)
            line = unit
    if line:
        lines.append(line)
    return lines


class Overlay:
    """Subtítulo ya dibujado, listo para mezclarse con un cuadro de video (BGR)."""

    def __init__(self, x, y, premult, inv_alpha):
        self.x, self.y = x, y
        self.premult = premult      # color * opacidad  (alto, ancho, 3)
        self.inv_alpha = inv_alpha  # 1 - opacidad      (alto, ancho, 1)

    def blend(self, frame):
        h, w = self.inv_alpha.shape[:2]
        roi = frame[self.y:self.y + h, self.x:self.x + w]
        if roi.shape[:2] != (h, w):
            return
        roi[:] = (roi * self.inv_alpha + self.premult).astype(np.uint8)


def render(text, frame_w, frame_h, position="abajo", size="pequeña"):
    """Dibuja el subtítulo. Devuelve un Overlay, o None si no hay nada que mostrar."""
    text = (text or "").strip()
    if not text or frame_w <= 0 or frame_h <= 0:
        return None
    from PIL import Image, ImageDraw
    px = max(14, int(frame_h * SIZES.get(size, SIZES["pequeña"])))
    font = get_font(text, px)
    lines = _wrap(text, font, int(frame_w * 0.88))[-3:]  # como máximo 3 líneas (las últimas)
    widths = [font.getlength(line) for line in lines]
    pad = int(px * 0.45)
    line_h = int(px * 1.28)
    bw = min(frame_w, int(max(widths)) + 2 * pad)
    bh = min(frame_h, line_h * len(lines) + 2 * pad)

    img = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([0, 0, bw - 1, bh - 1], radius=int(px * 0.4), fill=(0, 0, 0, 150))
    for i, line in enumerate(lines):
        draw.text(((bw - widths[i]) / 2, pad + i * line_h), line, font=font, fill=(255, 255, 255, 255),
                  stroke_width=1 if px >= 18 else 0, stroke_fill=(0, 0, 0, 255))
    arr = np.asarray(img, dtype=np.float32)
    alpha = arr[..., 3:4] / 255.0
    bgr = arr[..., [2, 1, 0]]
    margin = int(frame_h * 0.05)
    y = margin if position == "arriba" else frame_h - bh - margin
    x = (frame_w - bw) // 2
    return Overlay(x, max(0, y), bgr * alpha, 1.0 - alpha)


class SubtitleTrack:
    """Subtítulos programados: cada uno se muestra entre dos instantes (reloj monotónico)."""

    def __init__(self):
        self._items = []
        self._lock = threading.Lock()

    def add(self, overlay, show_at, hide_at):
        # 'overlay' puede ser una imagen (cámara) o un texto (enlace web)
        with self._lock:
            self._items.append((show_at, hide_at, overlay))
            now = time.monotonic()
            self._items = [it for it in self._items if it[1] > now - 5.0][-20:]

    def current(self, now):
        best = None
        with self._lock:
            for show_at, hide_at, overlay in self._items:
                if show_at <= now < hide_at and (best is None or show_at >= best[0]):
                    best = (show_at, overlay)
        return best[1] if best else None

    def clear(self):
        with self._lock:
            self._items = []


def prepare_for_translation(text, src, max_words=30):
    """
    Vosk escribe todo en minúsculas y sin puntuación, y los traductores lo entienden mal (sobre todo
    hacia inglés, alemán, coreano...). Se pone mayúscula inicial y punto final, y las frases largas
    se parten en trozos, cada uno como una oración. Devuelve la lista de trozos.
    """
    text = (text or "").strip()
    if not text:
        return []
    if src in config.NO_SPACE_LANGS:
        return [text]
    words = text.split()
    chunks = []
    for i in range(0, len(words), max_words):
        piece = " ".join(words[i:i + max_words]).strip(" ,.;")
        if piece:
            piece = piece[:1].upper() + piece[1:]
            chunks.append(piece + ("." if not piece.endswith(("?", "!", ".")) else ""))
    return chunks


class Subtitler:
    """Recibe lo que se oyó, lo traduce y lo programa en la cámara. Todo en un hilo aparte."""

    FINAL_SILENCE = 0.70  # el reconocedor cierra la frase ~0.7 s después de que se terminó de hablar

    def __init__(self, camera, translator, on_event=None):
        self.camera = camera
        self.translator = translator
        self.on_event = on_event
        self.mask_fn = None
        self.web_track = SubtitleTrack()   # mismos subtítulos, como texto para el enlace local
        self.in_camera = True              # dibujarlos dentro de la imagen de la cámara
        self.web = False                   # publicarlos en el enlace local
        self.audio_delay = 1.5             # retraso a usar cuando no hay cámara
        self.enabled = False
        self.src, self.tgt = "es", "en"
        self.position, self.size = "abajo", "pequeña"
        self._queue = queue.Queue()
        self._stop = threading.Event()
        self._thread = None
        self._last_error = ""

    def configure(self, enabled, src, tgt, position, size, in_camera=True, web=False):
        self.enabled = bool(enabled)
        self.in_camera, self.web = bool(in_camera), bool(web)
        self.src, self.tgt = src, tgt
        self.position, self.size = position, size
        self._last_error = ""
        if self.enabled:
            self._ensure_thread()
            if src != tgt:
                self._queue.put(("", 0.0))  # precalienta la traducción para que el primer subtítulo no tarde

    def stop(self):
        self._stop.set()
        self._thread = None
        self.camera.subtitles.clear()
        self.web_track.clear()

    def _delay(self):
        return self.camera.total_delay if self.camera.running else float(self.audio_delay)

    def submit(self, text, when):
        if self.enabled and (self.camera.running or self.web) and (text or "").strip():
            self._ensure_thread()
            self._queue.put((text, when))

    def _ensure_thread(self):
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def _emit(self, ev):
        if self.on_event:
            try:
                self.on_event(ev)
            except Exception:
                pass

    def _error_once(self, message):
        if message != self._last_error:
            self._last_error = message
            self._emit({"type": "subs_error", "text": message})

    def _run(self):
        while not self._stop.is_set():
            try:
                text, when = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                self._process(text, when)
            except Exception as exc:  # TranslateError u otro: se avisa una vez y se sigue
                self._error_once(str(exc).split("\n")[0])

    def _process(self, text, when):
        src, tgt = self.src, self.tgt
        if not text:  # precalentamiento
            if src != tgt:
                self.translator.translate("hola" if src == "es" else "hello", src, tgt)
            return
        cam = self.camera
        if not self.enabled or not (cam.running or self.web):
            return

        tokens = text.split()
        if self.mask_fn:
            tokens, _ = self.mask_fn(text)            # las palabras de la lista no salen escritas
        masked = ("" if src in config.NO_SPACE_LANGS else " ").join(tokens)
        if src == tgt:
            out = masked
        else:
            parts = [self.translator.translate(chunk, src, tgt)
                     for chunk in prepare_for_translation(masked, src)]
            out = ("" if tgt in config.NO_SPACE_LANGS else " ").join(p.strip() for p in parts if p)
        if self.mask_fn and out:                      # y tampoco si están en el idioma de destino
            pieces = list(out) if tgt in config.NO_SPACE_LANGS else out.split()
            pieces, _ = self.mask_fn(" ".join(pieces))
            out = ("" if tgt in config.NO_SPACE_LANGS else " ").join(pieces)
        out = out.strip()
        if not out:
            return
        if tgt not in config.NO_SPACE_LANGS:
            out = out[:1].upper() + out[1:]

        # Cuándo mostrarlo: la imagen va con retraso, así que el subtítulo también.
        now = time.monotonic()
        words = len(tokens) if src not in config.NO_SPACE_LANGS else max(1, len("".join(tokens)) // 2)
        speech_end = when - self.FINAL_SILENCE
        speech_start = speech_end - min(6.0, 0.35 * words)
        delay = self._delay()
        show_at = max(now, speech_start + delay)
        hide_at = min(show_at + 8.0, max(speech_end + delay + 1.0, show_at + 1.8))

        shown = False
        if self.web:
            self.web_track.add(out, show_at, hide_at)
            shown = True
        if self.in_camera and cam.running:
            overlay = render(out, cam.width, cam.height, self.position, self.size)
            if overlay is not None:
                cam.subtitles.add(overlay, show_at, hide_at)
                shown = True
        if shown:
            self._emit({"type": "subtitulo", "text": out, "original": masked})
