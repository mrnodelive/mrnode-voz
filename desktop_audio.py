"""
MRnode voz - audio del escritorio (opcional).

Captura todo lo que suena en la salida predeterminada de Windows (WASAPI loopback) para mezclarlo
con tu voz en la salida del micrófono virtual. Se retrasa lo mismo que la voz para que sigan
sincronizados. Usa la librería PyAudioWPatch (solo Windows).
"""

import collections
import threading
import time

import numpy as np


class DesktopError(Exception):
    pass


class DesktopMixer:
    def __init__(self, sr, delay):
        self.sr = int(sr)
        self.delay = float(delay)
        self.gain = 0.7
        self._blocks = collections.deque()   # [instante_de_inicio, muestras]
        self._lock = threading.Lock()
        self._pa = None
        self._stream = None
        self.device_name = ""

    # --- captura ---------------------------------------------------------------------
    def start(self):
        try:
            import pyaudiowpatch as pyaudio
        except ImportError:
            raise DesktopError("Falta la librería del audio del escritorio. Ejecuta INSTALAR.bat de nuevo "
                               "(paso del audio del escritorio) o instala «PyAudioWPatch».")
        try:
            pa = pyaudio.PyAudio()
            wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
            speakers = pa.get_device_info_by_index(wasapi["defaultOutputDevice"])
            loop = None
            if not speakers.get("isLoopbackDevice"):
                for cand in pa.get_loopback_device_info_generator():
                    if speakers["name"] in cand["name"]:
                        loop = cand
                        break
            else:
                loop = speakers
            if loop is None:
                raise DesktopError("No encontré la captura de la salida predeterminada de Windows.")
        except DesktopError:
            raise
        except Exception as exc:
            raise DesktopError("No se pudo preparar el audio del escritorio:\n%s" % exc)

        self.device_name = loop["name"]
        channels = int(loop["maxInputChannels"]) or 2
        rate = int(loop["defaultSampleRate"])

        def callback(in_data, frame_count, time_info, status):
            try:
                x = np.frombuffer(in_data, dtype=np.int16).astype(np.float32) / 32768.0
                x = x.reshape(-1, channels).mean(axis=1)
                if rate != self.sr and len(x):
                    n_out = int(len(x) * self.sr / rate)
                    x = np.interp(np.linspace(0, len(x) - 1, n_out), np.arange(len(x)), x).astype(np.float32)
                self.push(x)
            except Exception:
                pass
            return (None, pyaudio.paContinue)

        try:
            self._stream = pa.open(format=pyaudio.paInt16, channels=channels, rate=rate, input=True,
                                   input_device_index=loop["index"], frames_per_buffer=int(rate * 0.02),
                                   stream_callback=callback)
        except Exception as exc:
            pa.terminate()
            raise DesktopError("No se pudo abrir la captura del escritorio:\n%s" % exc)
        self._pa = pa

    def stop(self):
        try:
            if self._stream:
                self._stream.stop_stream()
                self._stream.close()
            if self._pa:
                self._pa.terminate()
        except Exception:
            pass
        self._stream = self._pa = None
        with self._lock:
            self._blocks.clear()

    # --- búfer con retraso -------------------------------------------------------------
    def push(self, x, now=None):
        """Guarda un bloque mono (a la frecuencia de salida) que acaba de llegar."""
        now = time.monotonic() if now is None else now
        if not len(x):
            return
        with self._lock:
            self._blocks.append([now - len(x) / self.sr, np.asarray(x, dtype=np.float32)])

    def pull(self, n, now=None):
        """Devuelve n muestras ya retrasadas (ceros si no suena nada)."""
        now = time.monotonic() if now is None else now
        out = np.zeros(n, dtype=np.float32)
        filled = 0
        with self._lock:
            while filled < n and self._blocks:
                ts, data = self._blocks[0]
                due = ts + self.delay
                at = now + filled / self.sr
                if due > at + 0.5 / self.sr:
                    break                       # todavía no toca: se queda en espera
                if at - due > 0.5:              # va muy atrasado: se descarta lo viejo
                    skip = min(len(data), int((at - due - 0.1) * self.sr))
                    if skip > 0:
                        data = data[skip:]
                        ts += skip / self.sr
                        if not len(data):
                            self._blocks.popleft()
                            continue
                        self._blocks[0] = [ts, data]
                take = min(n - filled, len(data))
                out[filled:filled + take] = data[:take]
                filled += take
                if take == len(data):
                    self._blocks.popleft()
                else:
                    self._blocks[0] = [ts + take / self.sr, data[take:]]
        return out * self.gain
