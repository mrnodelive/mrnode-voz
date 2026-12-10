"""
MRnode voz - traducción de los subtítulos (sin internet una vez descargado el paquete).

Usa Argos Translate. Cada par de idiomas es un paquete que se descarga una sola vez
(unos 100 MB). Si no existe el par directo, se traduce pasando por inglés (por ejemplo
español -> inglés -> francés), lo que necesita dos paquetes y pierde un poco de calidad.

La librería se carga solo al usarla: si falta, el resto de la aplicación sigue funcionando.
"""

import threading
import time
import traceback
import urllib.request


class TranslateError(Exception):
    """Error con un mensaje listo para mostrarle al usuario."""


def _argos():
    try:
        import argostranslate.package as package
        import argostranslate.translate as translate
        return package, translate
    except Exception as exc:
        raise TranslateError(
            "Falta la librería de traducción (argostranslate). "
            "Ejecuta INSTALAR.bat de nuevo.\n\n" + str(exc))


def log_error(text):
    """Guarda el error completo en %APPDATA%\\MRnodeVoz\\errores.log (para poder revisarlo)."""
    try:
        import config
        with open(config.data_dir() / "errores.log", "a", encoding="utf-8") as f:
            f.write("[%s] %s\n%s\n\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text, traceback.format_exc()))
    except Exception:
        pass


def _retry(fn, tries=3, wait=2.0):
    last = None
    for i in range(tries):
        try:
            return fn()
        except Exception as exc:
            last = exc
            time.sleep(wait * (i + 1))
    raise last


def _download_package(pkg):
    """Descarga el paquete: primero con la librería y, si falla, directo desde sus enlaces."""
    try:
        return pkg.download()
    except Exception:
        import tempfile
        from pathlib import Path
        last = None
        for url in (getattr(pkg, "links", None) or []):
            try:
                dest = Path(tempfile.gettempdir()) / ("mrnode_%s_%s.argosmodel" % (pkg.from_code, pkg.to_code))
                req = urllib.request.Request(url, headers={"User-Agent": "MRnodeVoz/1.0"})
                with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as out:
                    while True:
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                return dest
            except Exception as exc:
                last = exc
        raise last or RuntimeError("el paquete no tiene enlaces de descarga")


def library_available():
    try:
        _argos()
        return True
    except TranslateError:
        return False


def pair_installed(src, tgt):
    """¿Se puede traducir de src a tgt con lo que hay instalado?"""
    if src == tgt:
        return True
    _, translate = _argos()
    try:
        clear = getattr(translate.get_installed_languages, "cache_clear", None)
        if clear:
            clear()  # por si la librería recuerda la lista vieja de idiomas instalados
        langs = {lang.code: lang for lang in translate.get_installed_languages()}
        a, b = langs.get(src), langs.get(tgt)
        return bool(a and b and a.get_translation(b) is not None)
    except Exception:
        return False


def install_pair(src, tgt, progress=None):
    """
    Descarga e instala lo necesario para traducir de src a tgt.
    progress(i, total, texto) se llama antes de cada paquete.
    """
    if src == tgt:
        return
    package, _ = _argos()
    try:
        _retry(package.update_package_index)
        available = package.get_available_packages()
        installed = {(p.from_code, p.to_code) for p in package.get_installed_packages()}
    except Exception as exc:
        log_error("lista de paquetes: %s" % exc)
        raise TranslateError("No se pudo consultar la lista de paquetes de traducción "
                             "(¿hay internet?):\n" + str(exc))

    offered = {(p.from_code, p.to_code): p for p in available}
    if (src, tgt) in offered:
        legs = [(src, tgt)]
    elif src != "en" and tgt != "en":
        legs = [(src, "en"), ("en", tgt)]
    else:
        legs = [(src, tgt)]
    for leg in legs:
        if leg not in offered and leg not in installed:
            log_error("sin paquete %s->%s; hay %d paquetes en la lista" % (leg + (len(offered),)))
            raise TranslateError("No existe un paquete de traducción %s → %s en la lista de Argos "
                                 "(hay %d paquetes en total)." % (leg + (len(offered),)))

    todo = [leg for leg in legs if leg not in installed]
    for i, leg in enumerate(todo, 1):
        if progress:
            progress(i, len(todo), "%s → %s" % leg)
        try:
            path = _retry(lambda: _download_package(offered[leg]))
            package.install_from_path(path)
        except Exception as exc:
            log_error("instalar %s->%s: %s" % (leg + (exc,)))
            raise TranslateError("No se pudo descargar la traducción %s → %s:\n%s" % (leg + (exc,)))
    if not pair_installed(src, tgt):
        log_error("instalado pero no disponible %s->%s" % (src, tgt))
        raise TranslateError("La traducción %s → %s se instaló pero la librería no la reconoce. "
                             "Cierra y vuelve a abrir MRnode voz." % (src, tgt))


def list_installed():
    """Paquetes de traducción instalados: [(origen, destino, nombre_legible)]."""
    package, _ = _argos()
    out = []
    for p in package.get_installed_packages():
        out.append((p.from_code, p.to_code, "%s → %s" % (getattr(p, "from_name", p.from_code),
                                                        getattr(p, "to_name", p.to_code))))
    return sorted(out)


def remove_pair(src, tgt):
    """Borra el paquete de traducción src→tgt (si existe)."""
    package, _ = _argos()
    removed = False
    for p in package.get_installed_packages():
        if p.from_code == src and p.to_code == tgt:
            try:
                package.uninstall(p)
            except Exception as exc:
                log_error("borrar %s->%s: %s" % (src, tgt, exc))
                raise TranslateError("No se pudo borrar %s → %s:\n%s" % (src, tgt, exc))
            removed = True
    return removed


def versions():
    """Versiones de las librerías de traducción (para el diagnóstico)."""
    try:
        from importlib import metadata
    except ImportError:
        return ""
    out = []
    for name in ("argostranslate", "ctranslate2", "sentencepiece", "stanza", "minisbd"):
        try:
            out.append("%s %s" % (name, metadata.version(name)))
        except Exception:
            pass
    return ", ".join(out)


def looks_broken(src_text, out):
    """
    ¿La salida es basura? (un modelo mal instalado suele repetir una sílaba sin parar o dejar
    marcas de subpalabras «@@»). Mejor no mostrar nada que mostrar eso.
    """
    import re
    if not out:
        return False
    if "@@" in out or "▁" in out:
        return True
    if len(out) > 8 * len(src_text) + 60:
        return True
    return bool(re.search(r"(.{2,24}?)\1{4,}", out))


class Translator:
    """Traduce textos cortos; recuerda los últimos para no repetir trabajo."""

    def __init__(self):
        self._lock = threading.Lock()
        self._cache = {}

    def translate(self, text, src, tgt):
        text = (text or "").strip()
        if not text or src == tgt:
            return text
        key = (text, src, tgt)
        with self._lock:
            if key in self._cache:
                return self._cache[key]
            _, translate = _argos()
            try:
                out = translate.translate(text, src, tgt)
            except Exception as exc:
                raise TranslateError(
                    "No se pudo traducir de %s a %s. ¿Descargaste la traducción de ese par?\n%s"
                    % (src, tgt, exc))
            out = (out or "").strip()
            if looks_broken(text, out):
                log_error("traducción rota %s->%s (%s): %r -> %r" % (src, tgt, versions(), text, out[:120]))
                raise TranslateError(
                    "La traducción %s → %s devuelve texto roto (paquete mal instalado o librería "
                    "incompatible). Ve a «Modelos e idiomas descargados», elimínala y reinstálala; si sigue, "
                    "actualiza la librería con:  py -3.13 -m pip install -U argostranslate\n(%s)"
                    % (src, tgt, versions()))
            if len(self._cache) > 200:
                self._cache.clear()
            self._cache[key] = out
            return out
