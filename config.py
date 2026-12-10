"""MRnode voz - configuración guardada en disco (se recuerda al cerrar y abrir)."""

import json
import os
from pathlib import Path

APP_NAME = "MRnodeVoz"
VERSION = "1.0 (módulo 1)"

# Idiomas de voz (Vosk). Cada idioma tiene un modelo pequeño (rápido, 30-130 MB) y, cuando existe,
# uno grande (mucho más preciso, 1-2 GB). Los nombres y pesos salen de alphacephei.com/vosk/models.
MODELS_URL = "https://alphacephei.com/vosk/models/"
LANGS = {
    "es": {"name": "Español",   "model": "vosk-model-small-es-0.42",    "size": "39 MB",
           "big": "vosk-model-es-0.42", "big_size": "1.4 GB"},
    "en": {"name": "English",   "model": "vosk-model-small-en-us-0.15", "size": "40 MB",
           "big": "vosk-model-en-us-0.22", "big_size": "1.8 GB"},
    "fr": {"name": "Français",  "model": "vosk-model-small-fr-0.22",    "size": "41 MB",
           "big": "vosk-model-fr-0.22", "big_size": "1.4 GB"},
    "pt": {"name": "Português", "model": "vosk-model-small-pt-0.3",     "size": "31 MB",
           "big": "vosk-model-pt-fb-v0.1.1-20220516_2113", "big_size": "1.6 GB"},
    "de": {"name": "Deutsch",   "model": "vosk-model-small-de-0.15",    "size": "45 MB",
           "big": "vosk-model-de-0.21", "big_size": "1.9 GB"},
    "it": {"name": "Italiano",  "model": "vosk-model-small-it-0.22",    "size": "48 MB",
           "big": "vosk-model-it-0.22", "big_size": "1.2 GB"},
    "ru": {"name": "Русский",   "model": "vosk-model-small-ru-0.22",    "size": "45 MB",
           "big": "vosk-model-ru-0.42", "big_size": "1.8 GB"},
    "ja": {"name": "日本語",      "model": "vosk-model-small-ja-0.22",    "size": "48 MB",
           "big": "vosk-model-ja-0.22", "big_size": "1 GB"},
    "ko": {"name": "한국어",      "model": "vosk-model-small-ko-0.22",    "size": "82 MB"},
    "zh": {"name": "中文",        "model": "vosk-model-small-cn-0.22",    "size": "42 MB",
           "big": "vosk-model-cn-0.22", "big_size": "1.3 GB"},
    "nl": {"name": "Nederlands", "model": "vosk-model-small-nl-0.22",   "size": "39 MB"},
    "tr": {"name": "Türkçe",    "model": "vosk-model-small-tr-0.3",     "size": "35 MB"},
    "pl": {"name": "Polski",    "model": "vosk-model-small-pl-0.22",    "size": "50 MB"},
    "hi": {"name": "हिन्दी",      "model": "vosk-model-small-hi-0.22",    "size": "42 MB",
           "big": "vosk-model-hi-0.22", "big_size": "1.5 GB"},
    "uk": {"name": "Українська", "model": "vosk-model-small-uk-v3-small", "size": "133 MB",
           "big": "vosk-model-uk-v3", "big_size": "343 MB"},
    "ca": {"name": "Català",    "model": "vosk-model-small-ca-0.4",     "size": "42 MB"},
}
DEFAULT_LANG = "es"
# Idiomas que se escriben sin espacios entre palabras
NO_SPACE_LANGS = ("zh", "ja")


def model_name(lang, big=False):
    info = LANGS[lang]
    return info["big"] if big and info.get("big") else info["model"]


def has_big(lang):
    return bool(LANGS.get(lang, {}).get("big"))


def model_url(lang, big=False):
    return MODELS_URL + model_name(lang, big) + ".zip"

# Botón de donación (PayPal)
DONATE_URL = "https://www.paypal.com/donate/?hosted_button_id=Z35UG2WYQ8KNC"

CONFIG_VERSION = 4

DEFAULTS = {
    "version": CONFIG_VERSION,
    "words": [],              # palabras o frases a censurar
    "input_device": "",       # nombre del micrófono real
    "output_device": "",      # nombre del micrófono virtual (cable)
    "delay": 4.0,             # segundos de retraso (audio y cámara)
    "mode": "pitido",         # "pitido" | "silencio"
    "beep_volume": 0.35,
    "beep_lead_ms": 0,        # cuánto se adelanta el inicio del pitido (ajuste fino)
    "language": DEFAULT_LANG,  # idioma que hablas (modelo de voz)
    "subs_enabled": False,    # subtítulos dentro de la imagen de la cámara virtual
    "subs_target": "en",      # idioma de los subtítulos (igual al hablado = solo transcribir)
    "subs_position": "abajo", # "abajo" | "arriba"
    "subs_size": "pequeña",   # "pequeña" | "mediana"
    "subs_web": False,        # subtítulos en enlace local (fuente de navegador, fondo transparente)
    "subs_web_port": 8765,
    "desktop_audio": False,      # mezclar el audio del escritorio con la voz (opcional)
    "desktop_gain": 70,
    "model_quality": "rapida",  # "alta" = modelo grande (más preciso, más lento) | "rapida" = pequeño
    "match": "parecida",      # "exacta" | "parecida" | "raiz"
    "sensitive": True,        # modo sensible: el reconocedor vigila solo tus palabras
    "show_heard": True,       # mostrar en el registro lo que el reconocedor escucha
    "camera_enabled": False,  # usar la cámara virtual junto con el filtro
    "camera_index": 0,        # número de la cámara real
    "camera_offset_ms": 0,    # ajuste fino imagen/sonido
    "geometry": "",           # tamaño/posición de la ventana
}


def data_dir():
    base = os.environ.get("APPDATA")
    path = Path(base) / APP_NAME if base else Path.home() / ".mrnode_voz"
    path.mkdir(parents=True, exist_ok=True)
    return path


def models_dir():
    path = data_dir() / "modelos"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _config_path():
    return data_dir() / "config.json"


def load():
    cfg = dict(DEFAULTS)
    try:
        with open(_config_path(), "r", encoding="utf-8") as f:
            saved = json.load(f)
        if isinstance(saved, dict):
            for key in DEFAULTS:
                if key in saved:
                    cfg[key] = saved[key]
            if saved.get("version", 1) < CONFIG_VERSION:
                if saved.get("version", 1) < 2:
                    cfg["match"] = DEFAULTS["match"]  # versión 1 guardaba "exacta": se pasa a "parecida"
                if saved.get("version", 1) < 3:
                    # La v3 prioriza que el pitido llegue a tiempo: modelo rápido, modo sensible, más retraso.
                    cfg["model_quality"] = "rapida"
                    cfg["sensitive"] = True
                    cfg["delay"] = max(float(cfg.get("delay", 1.5)), 2.0)
                    cfg["desktop_audio"] = False
                if saved.get("version", 1) < 4:
                    # Valores iniciales nuevos: con 4 s de retraso todo se silencia bien y sin adelantar el pitido.
                    cfg["delay"] = 4.0
                    cfg["beep_lead_ms"] = 0
                    cfg["geometry"] = ""
                cfg["version"] = CONFIG_VERSION
    except (OSError, ValueError):
        pass
    return cfg


def save(cfg):
    path = _config_path()
    tmp = path.with_suffix(".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except OSError:
        pass
