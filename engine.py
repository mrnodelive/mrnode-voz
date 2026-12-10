"""
MRnode voz - motor de audio en tiempo real.

Conecta el micrófono real -> reconocimiento de voz (Vosk) -> censura -> salida
(micrófono virtual). Las librerías de audio y de voz se cargan solo al arrancar,
para que la interfaz abra aunque falte algo y pueda explicar qué hace falta.
"""

import json
import queue
import threading
import time
import urllib.request
import zipfile

import numpy as np

import config
import desktop_audio
from core import Pipeline, normalize_entry


class EngineError(Exception):
    """Error con un mensaje listo para mostrarle al usuario."""


# ----------------------------------------------------------------------------
# Dispositivos
# ----------------------------------------------------------------------------
def _sounddevice():
    try:
        import sounddevice as sd
        return sd
    except Exception as exc:  # falta la librería o PortAudio
        raise EngineError(
            "Falta la librería de audio (sounddevice). "
            "Ejecuta INSTALAR.bat y vuelve a abrir la aplicación.\n\n" + str(exc))


def list_devices():
    """Devuelve (entradas, salidas). Usa MME: es la API más compatible con cualquier Windows."""
    sd = _sounddevice()
    hostapis = sd.query_hostapis()
    preferred = None
    for i, api in enumerate(hostapis):
        if api["name"] == "MME":
            preferred = i
    if preferred is None:
        preferred = sd.default.hostapi if sd.default.hostapi is not None else 0

    inputs, outputs = [], []
    seen_in, seen_out = set(), set()
    for index, dev in enumerate(sd.query_devices()):
        if dev["hostapi"] != preferred:
            continue
        name = dev["name"].strip()
        if dev["max_input_channels"] > 0 and name not in seen_in:
            seen_in.add(name)
            inputs.append({"index": index, "name": name})
        if dev["max_output_channels"] > 0 and name not in seen_out:
            seen_out.add(name)
            outputs.append({"index": index, "name": name})
    return inputs, outputs


def guess_virtual_output(outputs):
    """Intenta encontrar el cable virtual (VB-Cable u otro) entre las salidas."""
    for dev in outputs:
        low = dev["name"].lower()
        if "cable input" in low:
            return dev["name"]
    for dev in outputs:
        low = dev["name"].lower()
        if "virtual" in low or "vb-audio" in low:
            return dev["name"]
    return ""


def play_test_tone(output_index, seconds=1.0):
    """
    Reproduce un tono corto por la salida elegida y, si es otra, también por los altavoces
    predeterminados de Windows (la salida virtual no se oye por sí sola). Devuelve True si sonó
    además en los altavoces.
    """
    import threading
    sd = _sounddevice()
    sr = 48000
    t = np.arange(int(sr * seconds)) / sr
    tone = (0.25 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
    data = np.column_stack([tone, tone])

    def play(device):
        try:
            with sd.OutputStream(device=device, channels=2, samplerate=sr, dtype="float32") as stream:
                stream.write(data)
        except Exception:
            pass

    try:
        default_out = sd.default.device[1]
    except Exception:
        default_out = None
    errors = []
    first = threading.Thread(target=lambda: errors.append(_try_play(sd, output_index, data, sr)), daemon=True)
    first.start()
    also = False
    if default_out is not None and default_out >= 0 and default_out != output_index:
        threading.Thread(target=play, args=(default_out,), daemon=True).start()
        also = True
    first.join(timeout=seconds + 3)
    if errors and errors[0]:
        raise EngineError("No se pudo reproducir en esa salida:\n" + errors[0])
    return also


def _try_play(sd, device, data, sr):
    try:
        with sd.OutputStream(device=device, channels=2, samplerate=sr, dtype="float32") as stream:
            stream.write(data)
        return ""
    except Exception as exc:
        return str(exc)


# ----------------------------------------------------------------------------
# Modelo de voz
# ----------------------------------------------------------------------------
def find_model(lang=config.DEFAULT_LANG, big=False):
    """Carpeta del modelo (pequeño o grande) de ese idioma si está instalado (o None)."""
    info = config.LANGS.get(lang)
    if not info or (big and not config.has_big(lang)):
        return None
    path = config.models_dir() / config.model_name(lang, big)
    if (path / "am").is_dir() or (path / "conf").is_dir():
        return path
    return None


def model_size_mb(path):
    """Tamaño en disco de una carpeta de modelo, en MB."""
    total = 0
    for f in path.rglob("*"):
        try:
            if f.is_file():
                total += f.stat().st_size
        except OSError:
            pass
    return total / (1024 * 1024)


def delete_model(lang, big=False):
    """Borra el modelo instalado de ese idioma. Devuelve True si había algo que borrar."""
    import shutil
    path = find_model(lang, big)
    if path is None:
        return False
    forget_model(path)
    try:
        shutil.rmtree(path)
    except OSError as exc:
        raise EngineError("No se pudo borrar el modelo (¿está en uso?):\n" + str(exc))
    return True


_model_lock = threading.Lock()
_model_cache = {}


def load_model(model_path):
    """
    Carga el modelo de Vosk una sola vez y lo guarda: así «Activar» no tiene que esperar varios
    segundos leyendo el modelo del disco (la app lo precarga en segundo plano al abrir).
    """
    key = str(model_path)
    with _model_lock:
        model = _model_cache.get(key)
        if model is not None:
            return model
        try:
            import vosk
            vosk.SetLogLevel(-1)
            model = vosk.Model(key)
        except Exception as exc:
            raise EngineError("No se pudo cargar el modelo de voz:\n" + str(exc))
        _model_cache.clear()          # solo se guarda uno (el modelo grande ocupa mucha memoria)
        _model_cache[key] = model
        return model


def forget_model(model_path=None):
    """Quita el modelo de la memoria (por ejemplo antes de borrarlo del disco)."""
    with _model_lock:
        if model_path is None or str(model_path) in _model_cache:
            _model_cache.clear()


def best_model(lang, quality="alta"):
    """
    El modelo que se usará: el grande si se pidió alta precisión y está instalado; si no, el pequeño.
    Devuelve (carpeta o None, "grande" | "pequeño").
    """
    if quality == "alta":
        path = find_model(lang, big=True)
        if path:
            return path, "grande"
    return find_model(lang), "pequeño"


def installed_languages():
    return [code for code in config.LANGS if find_model(code)]


def _safe_extract(zf, root):
    """Descomprime el zip sin permitir rutas que se salgan de la carpeta de modelos."""
    base = root.resolve()
    for member in zf.namelist():
        target = (root / member).resolve()
        if base != target and base not in target.parents:
            raise EngineError("El archivo del modelo trae rutas no válidas.")
    zf.extractall(root)


def download_model(lang=config.DEFAULT_LANG, progress=None, big=False):
    """Descarga y descomprime el modelo (pequeño o grande) del idioma elegido."""
    if lang not in config.LANGS:
        raise EngineError("Idioma no disponible: %s" % lang)
    if big and not config.has_big(lang):
        big = False
    root = config.models_dir()
    zip_path = root / (config.model_name(lang, big) + ".zip")
    try:
        req = urllib.request.Request(config.model_url(lang, big), headers={"User-Agent": "MRnodeVoz/1.0"})
        with urllib.request.urlopen(req, timeout=60) as resp, open(zip_path, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if progress and total:
                    progress(done / total)
        with zipfile.ZipFile(zip_path) as zf:
            _safe_extract(zf, root)
    except EngineError:
        raise
    except Exception as exc:
        raise EngineError("No se pudo descargar el modelo de voz:\n" + str(exc))
    finally:
        try:
            zip_path.unlink()
        except OSError:
            pass
    if find_model(lang, big) is None:
        raise EngineError("El modelo se descargó pero no quedó bien instalado.")


# ----------------------------------------------------------------------------
# Vocabulario
# ----------------------------------------------------------------------------
def _tokens(words):
    """Palabras sueltas (tal como las escribió el usuario, en minúscula) de la lista."""
    seen, out = set(), []
    for entry in words:
        for tok in str(entry).lower().split():
            tok = tok.strip(".,;:!?¡¿\"'()")
            if tok and tok not in seen:
                seen.add(tok)
                out.append(tok)
    return out


def _in_vocab(model, token):
    """True si el modelo conoce la palabra; None si no se puede saber."""
    finder = getattr(model, "vosk_model_find_word", None)
    if finder is None:
        return None
    try:
        for candidate in {token, normalize_entry(token)}:
            if candidate and finder(candidate) >= 0:
                return True
        return False
    except Exception:
        return None


# ----------------------------------------------------------------------------
# Motor
# ----------------------------------------------------------------------------
class Engine:
    CAPTURE_RATES = (48000, 16000)  # ambas son múltiplo exacto de 16 kHz (lo que usa Vosk)

    def __init__(self, on_event=None):
        self._desktop = None
        self.on_event = on_event
        self.pipeline = None
        self.running = False
        self.sample_rate = 0
        self.glitches = 0
        self.backlog_seconds = 0.0
        self.sensitive = False
        self._model = None
        self._in_stream = None
        self._out_stream = None
        self._thread = None
        self._queue = None
        self._control = queue.Queue()
        self._stop = threading.Event()
        self._carry = np.zeros(0, dtype=np.float32)

    def _emit(self, ev):
        if self.on_event:
            try:
                self.on_event(ev)
            except Exception:
                pass

    # --- arranque / parada ---------------------------------------------------------
    def start(self, input_index, output_index, model_path, words, delay=1.0,
              mode="pitido", beep_volume=0.35, match="parecida", sensitive=False,
              shared_model=None, desktop=False, desktop_gain=0.7, lead_ms=0):
        """shared_model: un modelo Vosk ya cargado (para no gastar el doble de memoria en el 2.º canal)."""
        if self.running:
            return
        sd = _sounddevice()
        try:
            import vosk
        except Exception as exc:
            raise EngineError(
                "Falta la librería de reconocimiento de voz (vosk). "
                "Ejecuta INSTALAR.bat y vuelve a abrir la aplicación.\n\n" + str(exc))
        if not model_path and shared_model is None:
            raise EngineError("Falta el modelo de voz en español. Pulsa «Descargar modelo».")

        if shared_model is not None:
            model = shared_model
        else:
            model = load_model(model_path)
        self._model = model

        grammar = self._grammar_for(words) if sensitive else None
        try:
            if grammar:
                recognizer = vosk.KaldiRecognizer(model, 16000, grammar)
            else:
                recognizer = vosk.KaldiRecognizer(model, 16000)
        except Exception:
            grammar = None
            try:
                recognizer = vosk.KaldiRecognizer(model, 16000)
            except Exception as exc:
                raise EngineError("No se pudo iniciar el reconocedor de voz:\n" + str(exc))
        self.sensitive = bool(grammar)
        try:   # cerrar la frase antes (menos espera para confirmar palabras): mejor para censurar
            from vosk import EndpointerMode
            recognizer.SetEndpointerMode(EndpointerMode.SHORT)
        except Exception:
            pass
        for _fn in ("SetWords", "SetPartialWords"):     # tiempos exactos de cada palabra
            try:
                getattr(recognizer, _fn)(True)
            except Exception:
                pass

        in_stream = out_stream = None
        last_error = None
        for sr in self.CAPTURE_RATES:
            try:
                pipeline = Pipeline(sr, delay=delay, mode=mode, beep_volume=beep_volume,
                                    match=match, on_event=self.on_event)
                pipeline.set_words(words)
                pipeline.lead = max(0.0, float(lead_ms)) / 1000.0
                in_stream = self._open_input(sd, input_index, sr, pipeline)
                out_stream = self._open_output(sd, output_index, sr, pipeline)
                self.sample_rate = sr
                self.pipeline = pipeline
                break
            except Exception as exc:
                last_error = exc
                for s in (in_stream, out_stream):
                    try:
                        if s:
                            s.close()
                    except Exception:
                        pass
                in_stream = out_stream = None
        if in_stream is None or out_stream is None:
            raise EngineError(
                "No se pudo abrir el micrófono o la salida elegida. Revisa que no estén "
                "en uso por otro programa y que los nombres sean correctos.\n\n" + str(last_error))

        self._desktop = None
        if desktop:
            try:
                dm = desktop_audio.DesktopMixer(self.sample_rate, delay)
                dm.gain = float(desktop_gain)
                dm.start()
                self._desktop = dm
            except desktop_audio.DesktopError as exc:
                self._emit({"type": "escritorio_error", "text": str(exc)})
        self._in_stream, self._out_stream = in_stream, out_stream
        self._queue = queue.Queue()
        self._control = queue.Queue()
        self._stop.clear()
        self._carry = np.zeros(0, dtype=np.float32)
        self._fed16 = 0          # muestras (a 16 kHz) entregadas al reconocedor desde que arrancó
        self._base_seconds = 0.0  # segundos de audio entregados hasta el último corte de frase
        self.glitches = 0
        self.running = True
        self._thread = threading.Thread(target=self._recognize_loop, args=(recognizer,), daemon=True)
        self._thread.start()
        out_stream.start()
        in_stream.start()
        self._report_unknown(words, grammar_requested=sensitive)

    def stop(self):
        if not self.running:
            return
        self.running = False
        self._stop.set()
        for s in (self._in_stream, self._out_stream):
            try:
                s.stop()
                s.close()
            except Exception:
                pass
        self._in_stream = self._out_stream = None
        if getattr(self, "_desktop", None):
            self._desktop.stop()
            self._desktop = None
        if self._thread:
            self._thread.join(timeout=2.0)
        self._thread = None

    # --- actualización en caliente ----------------------------------------------------
    def update_words(self, words):
        if self.pipeline:
            self.pipeline.set_words(words)
        if self.running and self._model is not None:
            if self.sensitive:
                grammar = self._grammar_for(words)
                if grammar:
                    self._control.put(("grammar", grammar))
            self._report_unknown(words)

    def update_lead(self, ms):
        if self.pipeline:
            self.pipeline.lead = max(0.0, float(ms)) / 1000.0

    def update_desktop_gain(self, gain):
        if getattr(self, "_desktop", None):
            self._desktop.gain = float(gain)

    def update_sound(self, mode, beep_volume, match):
        if self.pipeline:
            self.pipeline.mode = mode
            self.pipeline.beep_volume = float(beep_volume)
            self.pipeline.match = match

    # --- vocabulario -----------------------------------------------------------------------
    def _grammar_for(self, words):
        """
        Lista de palabras que el reconocedor debe vigilar (solo las que el modelo conoce),
        más "[unk]" para todo lo demás. Devuelve None si no hay ninguna utilizable.
        """
        if self._model is None:
            return None
        known = [t for t in _tokens(words) if _in_vocab(self._model, t) is not False]
        if not known:
            return None
        return json.dumps(known + ["[unk]"], ensure_ascii=False)

    def _report_unknown(self, words, grammar_requested=False):
        """Avisa de las palabras que el modelo no conoce: Vosk nunca las escribirá."""
        if self._model is None:
            return
        unknown = [t for t in _tokens(words) if _in_vocab(self._model, t) is False]
        if unknown:
            self._emit({"type": "desconocidas", "words": unknown})
        if grammar_requested and not self.sensitive:
            self._emit({"type": "sensible_off"})

    # --- apertura de flujos ------------------------------------------------------------
    def _open_input(self, sd, index, sr, pipeline):
        last = None
        for channels in (1, 2):
            try:
                def callback(indata, frames, time_info, status, _pl=pipeline, _ch=channels):
                    if status:
                        self.glitches += 1
                    mono = indata[:, 0] if _ch == 1 else indata.mean(axis=1)
                    end = _pl.push_input(mono)
                    self._feed_recognizer(mono, end, sr)

                return sd.InputStream(device=index, channels=channels, samplerate=sr,
                                      dtype="float32", latency="high", callback=callback)
            except Exception as exc:
                last = exc
        raise last

    def _open_output(self, sd, index, sr, pipeline):
        last = None
        for channels in (2, 1):
            try:
                def callback(outdata, frames, time_info, status, _pl=pipeline, _ch=channels):
                    if status:
                        self.glitches += 1
                    y = _pl.pull_output(frames)
                    dm = self._desktop
                    if dm is not None:
                        y = np.clip(y + dm.pull(frames), -1.0, 1.0).astype(np.float32)
                    outdata[:] = y[:, None] if _ch == 1 else np.repeat(y[:, None], _ch, axis=1)

                return sd.OutputStream(device=index, channels=channels, samplerate=sr,
                                       dtype="float32", latency="high", callback=callback)
            except Exception as exc:
                last = exc
        raise last

    # --- reconocimiento ------------------------------------------------------------------
    def _feed_recognizer(self, mono, end_idx, sr):
        """Se ejecuta dentro del callback del micrófono: debe ser rápido."""
        data = np.concatenate([self._carry, mono])
        factor = sr // 16000
        usable = (len(data) // factor) * factor
        self._carry = data[usable:]
        if usable == 0:
            return
        down = data[:usable].reshape(-1, factor).mean(axis=1)
        pcm = (np.clip(down, -1.0, 1.0) * 32767).astype(np.int16).tobytes()
        self._queue.put((end_idx, pcm))

    def _timed(self, items, end_idx, fed_seconds):
        """
        Convierte los tiempos de Vosk (segundos desde que arrancó el reconocedor) en índices del
        búfer de audio. Devuelve None si algo no cuadra (entonces se usa la estimación antigua).
        """
        if not items:
            return None
        sr = float(self.sample_rate or 48000)
        out = []
        try:
            first = float(items[0]["start"])
            # ¿Vosk cuenta el tiempo desde que arrancó, o desde el último corte de frase?
            # Si la 1.ª palabra empieza antes del último corte, los tiempos son de la frase actual.
            origin = 0.0 if first >= self._base_seconds - 0.3 else self._base_seconds
            for it in items:
                s, t_end = float(it["start"]) + origin, float(it["end"]) + origin
                if not (0.0 <= s <= t_end <= fed_seconds + 0.6) or fed_seconds - s > 30.0:
                    return None
                out.append((str(it["word"]),
                            int(end_idx - (fed_seconds - s) * sr),
                            int(end_idx - (fed_seconds - min(t_end, fed_seconds)) * sr)))
        except (KeyError, TypeError, ValueError, IndexError):
            return None
        # El último tiempo debe estar cerca del audio actual; si no, los tiempos no son fiables.
        if end_idx - out[-1][2] > 6.0 * sr:
            return None
        return out

    def _recognize_loop(self, recognizer):
        while not self._stop.is_set():
            self._apply_controls(recognizer)
            try:
                end_idx, pcm = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            # Si hay audio atrasado, se junta en un solo bloque: así se hacen menos llamadas
            # costosas al reconocedor y el equipo se pone al día más rápido.
            joined = 0
            while joined < 40:
                try:
                    end_idx, more = self._queue.get_nowait()
                except queue.Empty:
                    break
                pcm += more
                joined += 1
            self._fed16 += len(pcm) // 2
            fed_seconds = self._fed16 / 16000.0
            try:
                if recognizer.AcceptWaveform(pcm):
                    res = json.loads(recognizer.Result())
                    text = res.get("text", "")
                    timed = self._timed(res.get("result"), end_idx, fed_seconds)
                    self.pipeline.on_final(text, end_idx, timed=timed)
                    self._base_seconds = fed_seconds
                    if text.strip():
                        self._emit({"type": "oido", "text": text, "t": time.monotonic()})
                else:
                    res = json.loads(recognizer.PartialResult())
                    text = res.get("partial", "")
                    timed = self._timed(res.get("partial_result"), end_idx, fed_seconds)
                    self.pipeline.on_partial(text, end_idx, timed=timed)
            except Exception:
                continue
            # Cuánto audio está esperando a ser reconocido (si crece, el equipo va justo).
            pl = self.pipeline
            self.backlog_seconds = max(0.0, (pl.line.write_pos - end_idx) / float(self.sample_rate or 48000))

    def _apply_controls(self, recognizer):
        while True:
            try:
                kind, value = self._control.get_nowait()
            except queue.Empty:
                return
            if kind == "grammar":
                try:
                    recognizer.SetGrammar(value)
                    self._base_seconds = self._fed16 / 16000.0
                except Exception:
                    pass
