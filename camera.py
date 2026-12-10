"""
MRnode voz - cámara virtual propia con el MISMO retraso que el audio.

Flujo:
    cámara real --(OpenCV)--> búfer con retraso --(pyvirtualcam)--> "Unity Video Capture"

Se usa la cámara virtual "Unity Capture" (no la de OBS), así OBS puede conservar la
suya. En OBS se agrega como "Dispositivo de captura de video" -> "Unity Video Capture".

Los cuadros se guardan comprimidos en JPEG para que el retraso no consuma mucha memoria.
Las librerías de cámara se cargan solo al activar la cámara: si faltan, el filtro de voz
sigue funcionando y se explica qué instalar.
"""

import collections
import threading
import time

import numpy as np

from subtitles import SubtitleTrack

BACKEND = "unitycapture"
DEVICE_NAME = "Unity Video Capture"


class CameraError(Exception):
    """Error con un mensaje listo para mostrarle al usuario."""


def _cv2():
    try:
        import cv2
        return cv2
    except Exception as exc:
        raise CameraError(
            "Falta la librería de cámara (opencv-python). Ejecuta INSTALAR.bat de nuevo.\n\n" + str(exc))


def _pyvirtualcam():
    try:
        import pyvirtualcam
        return pyvirtualcam
    except Exception as exc:
        raise CameraError(
            "Falta la librería de cámara virtual (pyvirtualcam). Ejecuta INSTALAR.bat de nuevo.\n\n" + str(exc))


def list_cameras(max_index=6):
    """
    Prueba los primeros números de cámara y devuelve las que abren.
    Una cámara que otro programa (por ejemplo OBS) esté usando puede no aparecer.
    """
    cv2 = _cv2()
    found = []
    for index in range(max_index):
        cap = None
        try:
            cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
            if cap is not None and cap.isOpened():
                # Sin esto Windows entrega la resolución por defecto (muy baja, p. ej. 640x480).
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
                ok, frame = cap.read()
                if not ok or frame is None:
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
                    ok, frame = cap.read()
                if ok and frame is not None:
                    h, w = frame.shape[:2]
                    found.append({"index": index, "name": "Cámara %d (%dx%d)" % (index, w, h)})
        except Exception:
            pass
        finally:
            if cap is not None:
                cap.release()
    return found


class DelayedCamera:
    """Captura la cámara real y la publica como cámara virtual, retrasada."""

    JPEG_QUALITY = 95

    def __init__(self, on_event=None):
        self.on_event = on_event
        self.running = False
        self.width = self.height = 0
        self.fps = 30
        self.delay = 1.0            # segundos (el mismo del audio)
        self.offset_ms = 0          # ajuste fino respecto al audio (+ = imagen más tarde)
        self.frames_sent = 0
        self.device = ""
        self.subtitles = SubtitleTrack()    # subtítulos que se mezclan en la imagen
        self._cap = None
        self._vcam = None
        self._last_out = None                # último cuadro enviado (ya con retraso y subtítulos)
        self._frames = collections.deque()   # (instante, jpeg)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._threads = []

    # --- arranque / parada ---------------------------------------------------------
    def start(self, index, delay, offset_ms=0, width=1280, height=720, fps=30):
        if self.running:
            return
        cv2 = _cv2()
        pvc = _pyvirtualcam()

        cap = cv2.VideoCapture(int(index), cv2.CAP_DSHOW)
        if cap is None or not cap.isOpened():
            raise CameraError("No se pudo abrir la cámara. Revisa que no la esté usando otro programa.")
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        cap.set(cv2.CAP_PROP_FPS, fps)
        ok, frame = cap.read()
        if not ok or frame is None:
            cap.release()
            raise CameraError("La cámara abrió pero no entrega imagen.")
        self.height, self.width = frame.shape[:2]
        self.fps = fps

        try:
            vcam = pvc.Camera(width=self.width, height=self.height, fps=fps,
                              fmt=pvc.PixelFormat.BGR, backend=BACKEND)
        except Exception as exc:
            cap.release()
            raise CameraError(
                "No se pudo abrir la cámara virtual «%s».\n"
                "Instálala una sola vez: descarga Unity Capture (github.com/schellingb/UnityCapture), "
                "abre la carpeta Install y ejecuta Install.bat (si falla, como administrador). "
                "Luego vuelve a activar la cámara.\n\n%s" % (DEVICE_NAME, exc))

        self._cap, self._vcam = cap, vcam
        self.device = getattr(vcam, "device", DEVICE_NAME) or DEVICE_NAME
        self.delay = float(delay)
        self.offset_ms = int(offset_ms)
        self.frames_sent = 0
        self._frames.clear()
        self._stop.clear()
        self.running = True
        self._threads = [
            threading.Thread(target=self._capture_loop, args=(frame,), daemon=True),
            threading.Thread(target=self._send_loop, daemon=True),
        ]
        for t in self._threads:
            t.start()

    def stop(self):
        if not self.running:
            return
        self.running = False
        self._stop.set()
        for t in self._threads:
            t.join(timeout=2.0)
        self._threads = []
        for closer in (self._cap and self._cap.release, self._vcam and self._vcam.close):
            try:
                if closer:
                    closer()
            except Exception:
                pass
        self._cap = self._vcam = None
        self._last_out = None
        self.subtitles.clear()
        with self._lock:
            self._frames.clear()

    def set_offset(self, offset_ms):
        self.offset_ms = int(offset_ms)

    def preview_png(self, max_w, max_h):
        """Último cuadro que sale por la cámara virtual (con retraso y subtítulos), como PNG
        reducido para la vista previa. None si todavía no hay imagen."""
        frame = self._last_out
        if frame is None or max_w < 32 or max_h < 32:
            return None
        cv2 = _cv2()
        h, w = frame.shape[:2]
        scale = min(max_w / float(w), max_h / float(h))
        small = cv2.resize(frame, (max(1, int(w * scale)), max(1, int(h * scale))),
                           interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".png", small, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        return buf.tobytes() if ok else None

    @property
    def total_delay(self):
        return max(0.0, self.delay + self.offset_ms / 1000.0)

    def _emit(self, ev):
        if self.on_event:
            try:
                self.on_event(ev)
            except Exception:
                pass

    # --- hilos ---------------------------------------------------------------------------
    def _capture_loop(self, first_frame):
        cv2 = _cv2()
        frame = first_frame
        failures = 0
        while not self._stop.is_set():
            if frame is None:
                ok, frame = self._cap.read()
                if not ok or frame is None:
                    failures += 1
                    frame = None
                    if failures >= 100:
                        self._emit({"type": "camara_error", "text": "La cámara dejó de entregar imagen."})
                        return
                    time.sleep(0.02)
                    continue
            failures = 0
            stamp = time.monotonic()
            if frame.shape[0] != self.height or frame.shape[1] != self.width:
                frame = cv2.resize(frame, (self.width, self.height))
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, self.JPEG_QUALITY])
            frame = None
            if not ok:
                continue
            with self._lock:
                self._frames.append((stamp, buf))
                limit = int(self.fps * (self.total_delay + 3.0)) + 10
                while len(self._frames) > limit:
                    self._frames.popleft()

    def _send_loop(self):
        cv2 = _cv2()
        black = np.zeros((self.height, self.width, 3), dtype=np.uint8)
        current = black
        shown = None
        try:
            while not self._stop.is_set():
                target = time.monotonic() - self.total_delay
                chosen = None
                with self._lock:
                    # Se descartan los cuadros viejos y se queda el último que ya "toca" mostrar.
                    while len(self._frames) > 1 and self._frames[1][0] <= target:
                        self._frames.popleft()
                    if self._frames and self._frames[0][0] <= target:
                        chosen = self._frames[0]
                if chosen is not None and chosen is not shown:
                    img = cv2.imdecode(chosen[1], cv2.IMREAD_COLOR)
                    if img is not None:
                        current = img
                        shown = chosen
                out = current
                overlay = self.subtitles.current(time.monotonic())
                if overlay is not None:
                    out = current.copy()  # no se dibuja sobre el cuadro guardado (se repite si no llega uno nuevo)
                    overlay.blend(out)
                self._vcam.send(out)
                self._last_out = out
                self.frames_sent += 1
                self._vcam.sleep_until_next_frame()
        except Exception as exc:
            if not self._stop.is_set():
                self._emit({"type": "camara_error", "text": "La cámara virtual se detuvo: %s" % exc})
