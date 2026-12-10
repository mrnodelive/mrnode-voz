"""
MRnode voz - núcleo del filtro (sin audio real, sin interfaz).

Aquí vive toda la lógica que decide QUÉ parte del audio se censura:
  - DelayLine : guarda el audio unos instantes (el "retraso") para poder
                tapar una palabra DESPUÉS de haberla reconocido.
  - MuteMap   : lista de tramos de audio marcados para censura.
  - Pipeline  : une todo. Recibe audio del micrófono, recibe el texto que va
                reconociendo el motor de voz, y entrega el audio ya censurado.

Detección:
  - Una entrada puede ser una palabra o una frase ("hijo de puta").
  - Coincidencia "exacta", "parecida" (suena igual o casi igual, en español)
    o "raiz" (la palabra empieza por lo escrito).
  - Si el reconocedor tarda en confirmar una palabra, al cerrar la frase todavía
    se intenta tapar lo que siga en el búfer de retraso.

Al no depender de micrófono ni de Vosk, este archivo se puede probar solo
(ver prueba_nucleo.py).
"""

import functools
import re
import threading
import unicodedata

import numpy as np


# ----------------------------------------------------------------------------
# Texto
# ----------------------------------------------------------------------------
_CJK = re.compile("[ᄀ-ᇿ぀-ヿ㄰-㆏㐀-鿿가-힯]")


def has_cjk(text):
    """¿Tiene letras chinas, japonesas o coreanas?"""
    return bool(_CJK.search(text or ""))


def normalize(text):
    """
    Minúsculas y sin signos. En alfabeto latino también quita las tildes (conserva la ñ);
    el resto de alfabetos (coreano, chino, etc.) se dejan tal cual.
    """
    out = []
    for ch in (text or "").lower():
        if ch != "ñ" and ord(ch) < 0x250:  # letras latinas: sin tildes
            ch = "".join(c for c in unicodedata.normalize("NFD", ch) if unicodedata.category(c) != "Mn")
        out.append(ch)
    return re.sub(r"[^\w ]|_", " ", "".join(out))


def normalize_word(word):
    return normalize(word).strip().replace(" ", "")


def normalize_entry(entry):
    """Normaliza una entrada (palabra o frase) y deja un solo espacio entre palabras."""
    return " ".join(normalize(entry).split())


@functools.lru_cache(maxsize=8192)
def phonetic(word):
    """
    Clave fonética aproximada del español (sin tildes, minúsculas).
    Hace que palabras que suenan igual se vean igual: b/v, ll/y, h muda,
    c/s/z (seseo), qu/k, g/j, etc.
    """
    w = word
    w = w.replace("ñ", "ny").replace("ch", "X").replace("ll", "y")
    w = w.replace("h", "")
    w = re.sub(r"qu([ei])", r"k\1", w)
    w = re.sub(r"gu([ei])", r"G\1", w)
    w = re.sub(r"g([ei])", r"j\1", w)
    w = w.replace("G", "g")
    w = re.sub(r"c([ei])", r"s\1", w)
    w = w.replace("c", "k").replace("z", "s")
    w = w.replace("v", "b").replace("w", "b").replace("y", "i")
    w = w.replace("x", "ks").replace("X", "ch")
    return re.sub(r"(.)\1+", r"\1", w)  # letras repetidas -> una


def levenshtein(a, b):
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


# ----------------------------------------------------------------------------
# Retraso (búfer circular con índices absolutos)
# ----------------------------------------------------------------------------
class DelayLine:
    """Búfer circular. Cada muestra tiene un índice absoluto (0, 1, 2, ...)."""

    def __init__(self, sr, seconds):
        self.cap = int(sr * seconds)
        self.buf = np.zeros(self.cap, dtype=np.float32)
        self.write_pos = 0  # índice absoluto de la próxima muestra a escribir

    def push(self, x):
        n = len(x)
        start = self.write_pos
        if n > self.cap:
            skip = n - self.cap
            x = x[skip:]
            start += skip
        idx = (np.arange(len(x)) + start) % self.cap
        self.buf[idx] = x
        self.write_pos += n

    def read(self, start, end):
        idx = np.arange(start, end) % self.cap
        return self.buf[idx].copy()


# ----------------------------------------------------------------------------
# Tramos silenciados
# ----------------------------------------------------------------------------
class MuteMap:
    def __init__(self):
        self.intervals = []  # [inicio, fin) en índices absolutos

    def add(self, start, end):
        if end <= start:
            return
        merged = []
        for s, e in self.intervals:
            if e < start or s > end:
                merged.append((s, e))
            else:
                start, end = min(s, start), max(e, end)
        merged.append((start, end))
        merged.sort()
        self.intervals = merged

    def overlapping(self, a, b):
        return [(s, e) for s, e in self.intervals if e > a and s < b]

    def prune(self, before):
        self.intervals = [(s, e) for s, e in self.intervals if e >= before]


# ----------------------------------------------------------------------------
# Pipeline
# ----------------------------------------------------------------------------
class Pipeline:
    """
    Flujo completo:
        micrófono --push_input--> [retraso] --pull_output--> salida (censurada)
                         texto reconocido --on_partial / on_final--> marca tramos
    """

    # Ajuste fino (segundos). Se calibra probando con voz real.
    LOOKBACK_EXTRA = 0.10    # cuánto antes de la palabra empieza el pitido
    TAIL = 0.22              # cuánto después de la palabra sigue el pitido
    PARTIAL_LAG = 0.50       # sin tiempos exactos: Vosk muestra la palabra ~0.5 s después de decirla
    PER_WORD_MARGIN = 0.04   # margen extra por cada palabra dicha después de la prohibida
    FINAL_SILENCE = 0.70     # silencio que suele pasar antes de que Vosk cierre la frase
    FINAL_MARGIN = 0.30      # margen extra cuando se tapa "tarde", al cerrar la frase
    RAMP = 0.005             # entrada/salida suave del pitido (evita "clics")
    RESYNC_TOLERANCE = 0.15  # si el reloj de salida se desvía más de esto, se re-alinea

    def __init__(self, sr, delay=1.0, mode="pitido", beep_volume=0.35,
                 beep_freq=1000.0, match="parecida", on_event=None):
        self.sr = int(sr)
        self.delay = float(delay)
        self.mode = mode              # "pitido" | "silencio"
        self.beep_volume = float(beep_volume)
        self.beep_freq = float(beep_freq)
        self.match = match            # "exacta" | "parecida" | "raiz"
        self.lead = 0.0               # segundos que se adelanta el inicio del pitido (ajuste del usuario)
        self.on_event = on_event      # callback(dict)

        self.line = DelayLine(self.sr, max(6.0, self.delay * 2 + 2))
        self.mutes = MuteMap()
        self.entries = []             # [(palabras, claves fonéticas)] de mayor a menor longitud
        self.cjk_entries = []         # entradas en chino/coreano (se buscan sin espacios)
        self.lock = threading.Lock()

        self.out_pos = 0
        self.started = False
        self._utt = {}                # coincidencias ya atendidas en la frase actual (clave: palabra inicial)
        self.stats = {"censuradas": 0, "escapes": 0, "perdidas": 0}
        self.level_in = 0.0
        self.level_out = 0.0

    # --- configuración -------------------------------------------------------
    def set_words(self, words):
        """words: lista de entradas; cada una es una palabra o una frase."""
        entries, cjk, seen = [], [], set()
        for raw in words:
            norm = normalize_entry(raw)
            if not norm:
                continue
            if has_cjk(norm):
                # El chino/coreano que entrega el reconocedor viene cortado en palabras de otra
                # manera que como se escribe: se compara sin espacios.
                joined = norm.replace(" ", "")
                if joined not in seen:
                    seen.add(joined)
                    cjk.append(joined)
                continue
            toks = tuple(norm.split())
            if toks not in seen:
                seen.add(toks)
                entries.append((toks, tuple(phonetic(t) for t in toks)))
        entries.sort(key=lambda e: -len(e[0]))
        with self.lock:
            self.entries = entries
            self.cjk_entries = cjk

    @property
    def banned(self):
        return {" ".join(e[0]) for e in self.entries} | set(self.cjk_entries)

    def _word_match(self, word, banned, banned_ph):
        if word == banned:
            return True
        if self.match == "exacta":
            return False
        ph = phonetic(word)
        if self.match == "raiz":
            return word.startswith(banned) or ph.startswith(banned_ph)
        # parecida: suena igual, o casi igual en palabras largas (así "verde" no se confunde con "verga")
        pw = ph[:-1] if len(ph) > 4 and ph.endswith("s") else ph                      # plural
        pb = banned_ph[:-1] if len(banned_ph) > 4 and banned_ph.endswith("s") else banned_ph
        if pw == pb:
            return True
        n = len(pb)
        if n >= 5 and pw[:1] == pb[:1]:
            if n >= 8:
                return levenshtein(pw, pb) <= 2
            return pw[-1:] == pb[-1:] and levenshtein(pw, pb) <= 1
        return False

    def is_banned(self, word):
        """¿Esta palabra suelta coincide con alguna entrada de una sola palabra?"""
        return bool(self.find_matches([word]))

    def find_matches(self, words):
        """Devuelve [(primera, última)] posiciones (en `words`) de cada coincidencia."""
        found, i, n = [], 0, len(words)
        while i < n:
            hit = 0
            for toks, phs in self.entries:
                size = len(toks)
                if i + size <= n and all(
                        self._word_match(words[i + k], toks[k], phs[k]) for k in range(size)):
                    hit = size
                    break
            if hit:
                found.append((i, i + hit - 1))
                i += hit
            else:
                i += 1
        if self.cjk_entries and words:
            joined = "".join(words)
            starts, pos = [], 0
            for w in words:
                starts.append(pos)
                pos += len(w)
            taken = {k for a, b in found for k in range(a, b + 1)}
            for entry in self.cjk_entries:
                at = joined.find(entry)
                while at != -1:
                    stop = at + len(entry)
                    idxs = [k for k, w in enumerate(words) if starts[k] < stop and starts[k] + len(w) > at]
                    if idxs and not taken.intersection(idxs):
                        found.append((idxs[0], idxs[-1]))
                        taken.update(idxs)
                    at = joined.find(entry, at + 1)
            found.sort()
        return found

    def mask_text(self, text, mask="***"):
        """
        Para subtítulos: devuelve (palabras, hubo_censura). Las palabras o frases de la lista
        se reemplazan por `mask`, para que nunca aparezcan escritas en la imagen.
        """
        tokens = (text or "").split()
        if not tokens or not (self.entries or self.cjk_entries):
            return tokens, False
        found = self.find_matches([normalize_word(t) or t for t in tokens])
        if not found:
            return tokens, False
        out, i = [], 0
        for a, b in found:
            out.extend(tokens[i:a])
            out.append(mask)
            i = b + 1
        out.extend(tokens[i:])
        return out, True

    @staticmethod
    def estimate_duration(word):
        """Duración aproximada hablada de una palabra, en segundos."""
        if has_cjk(word):  # una letra china/coreana es una sílaba
            return min(0.90, max(0.25, 0.20 * len(word)))
        return min(0.90, max(0.30, 0.12 + 0.065 * len(word)))

    # --- entrada de audio ------------------------------------------------------
    def push_input(self, x):
        """Recibe audio mono float32 del micrófono. Devuelve el índice final."""
        x = np.asarray(x, dtype=np.float32)
        with self.lock:
            self.line.push(x)
            end = self.line.write_pos
        if len(x):
            self.level_in = float(np.sqrt(np.mean(x * x)))
        return end

    # --- texto reconocido ------------------------------------------------------
    def _suffix_durations(self, words):
        """suf[k] = segundos que se estima que duran las palabras desde la k hasta el final."""
        suf = [0.0] * (len(words) + 1)
        for k in range(len(words) - 1, -1, -1):
            suf[k] = suf[k + 1] + self.estimate_duration(words[k])
        return suf

    @staticmethod
    def _timed_words(timed):
        """timed = [(palabra, inicio_idx, fin_idx)] -> (palabras normalizadas, [(ini, fin)] en paralelo)."""
        words, spans = [], []
        for w, s, e in timed:
            for tok in normalize(w).split():
                words.append(tok)
                spans.append((int(s), int(e)))
        return words, spans

    def _extend_or_add(self, a, label, start, end, events, count_stats=True):
        """Registra la coincidencia; si ya estaba y ahora termina más tarde, alarga el tramo tapado."""
        prev = self._utt.get(a)
        if prev is not None:
            old_label, old_start, old_end = prev
            if end > old_end + int(0.03 * self.sr):
                self.mutes.add(old_start, end)
                self._utt[a] = (old_label, old_start, end)
            return False
        self._utt[a] = (label, start, end)
        self.mutes.add(start, end)
        if count_stats:
            self.stats["censuradas"] += 1
            escaped = self._escaped(start, end)
            if escaped > 0:
                self.stats["escapes"] += 1
            events.append({"type": "censurada", "word": label,
                           "escaped_ms": int(escaped * 1000 / self.sr)})
        return True

    def _escaped(self, start, end):
        """Muestras de este tramo que ya salieron sin taparse."""
        if not self.started:
            return 0
        return max(0, min(end, self.out_pos) - start)

    def on_partial(self, text, now_idx, timed=None):
        """
        Texto parcial de la frase en curso; now_idx = índice de audio actual.
        timed (opcional) = [(palabra, inicio_idx, fin_idx)] con los tiempos reales que da Vosk:
        con ellos el pitido cae exactamente sobre la palabra aunque se reconozca tarde.
        """
        if timed:
            words, spans = self._timed_words(timed)
        else:
            words, spans = normalize(text).split(), None
        events = []
        with self.lock:
            if not words:
                self._utt = {}
                return
            n = len(words)
            suf = self._suffix_durations(words)
            for a, b in self.find_matches(words):
                label = " ".join(words[a:b + 1])
                if spans:
                    start = spans[a][0] - int(self.LOOKBACK_EXTRA * self.sr)
                    end = spans[b][1] + int(self.TAIL * self.sr)
                    if b == n - 1 and now_idx - spans[b][1] < int(0.25 * self.sr):
                        # la palabra termina junto al audio actual: puede estar aún en curso
                        end = max(end, now_idx + int(0.05 * self.sr))
                else:
                    after = n - 1 - b
                    margin = self.PER_WORD_MARGIN * after
                    start = now_idx - int((suf[a] + self.LOOKBACK_EXTRA + margin + self.PARTIAL_LAG) * self.sr)
                    if b == n - 1:
                        end = now_idx + int(self.TAIL * self.sr)
                    else:
                        end = now_idx - int(suf[b + 1] * self.sr) + int((self.TAIL + margin) * self.sr)
                start -= int(self.lead * self.sr)
                self._extend_or_add(a, label, start, end, events)
        self._emit(events)

    def on_final(self, text, now_idx=None, timed=None):
        """
        Frase terminada. Si quedó alguna palabra prohibida que no se tapó en vivo y se
        conoce el instante actual, se intenta taparla ahora (aún puede estar en el retraso).
        timed = tiempos reales de cada palabra, si el reconocedor los dio.
        """
        if timed:
            words, spans = self._timed_words(timed)
        else:
            words, spans = normalize(text).split(), None
        events = []
        with self.lock:
            n = len(words)
            suf = self._suffix_durations(words)
            for a, b in self.find_matches(words):
                label = " ".join(words[a:b + 1])
                if spans:
                    start = spans[a][0] - int(self.LOOKBACK_EXTRA * self.sr)
                    end = spans[b][1] + int(self.TAIL * self.sr)
                    word_end = spans[b][1]
                elif now_idx is None:
                    if a not in self._utt:
                        self.stats["perdidas"] += 1
                        events.append({"type": "perdida", "count": 1, "words": [label]})
                    continue
                else:
                    # La frase terminó hace ~FINAL_SILENCE segundos: se estima hacia atrás.
                    end_of_speech = now_idx - int(self.FINAL_SILENCE * self.sr)
                    margin = self.FINAL_MARGIN + self.PER_WORD_MARGIN * (n - 1 - b)
                    start = end_of_speech - int((suf[a] + self.LOOKBACK_EXTRA + margin) * self.sr)
                    end = end_of_speech - int(suf[b + 1] * self.sr) + int((self.TAIL + margin) * self.sr)
                    word_end = end_of_speech - int(suf[b + 1] * self.sr)
                start -= int(self.lead * self.sr)
                if a in self._utt:
                    if spans:   # con tiempos reales se puede afinar; con estimaciones no
                        self._extend_or_add(a, label, start, end, events)
                    continue
                if self.started and self.out_pos >= word_end:
                    # La palabra ya salió completa antes de poder confirmarla.
                    self.mutes.add(start, end)
                    self.stats["perdidas"] += 1
                    lag = int((now_idx - word_end) * 1000 / self.sr) if now_idx is not None else None
                    events.append({"type": "perdida", "count": 1, "words": [label],
                                   "lag_ms": lag, "delay_ms": int(self.delay * 1000),
                                   "timed": bool(spans)})
                    continue
                self._utt[a] = (label, start, end)
                self.mutes.add(start, end)
                self.stats["censuradas"] += 1
                escaped = self._escaped(start, end)
                if escaped > 0:
                    self.stats["escapes"] += 1
                events.append({"type": "censurada", "word": label, "late": True,
                               "escaped_ms": int(escaped * 1000 / self.sr)})
            self._utt = {}
        self._emit(events)

    def _emit(self, events):
        if self.on_event:
            for ev in events:
                try:
                    self.on_event(ev)
                except Exception:
                    pass

    # --- salida de audio -------------------------------------------------------
    def pull_output(self, n):
        """Entrega n muestras (float32) ya retrasadas y censuradas."""
        with self.lock:
            delay_samples = int(self.delay * self.sr)
            write_pos = self.line.write_pos
            desired = write_pos - delay_samples

            if not self.started:
                if desired < n:  # todavía no hay suficiente audio acumulado
                    return np.zeros(n, dtype=np.float32)
                self.out_pos = desired
                self.started = True
            elif abs(self.out_pos - desired) > self.RESYNC_TOLERANCE * self.sr:
                # Los relojes de micrófono y salida no son idénticos: se re-alinea.
                self.out_pos = desired

            start = self.out_pos
            end = start + n
            if end > write_pos or start < write_pos - self.line.cap:
                self.out_pos = desired
                return np.zeros(n, dtype=np.float32)

            audio = self.line.read(start, end)
            spans = self.mutes.overlapping(start, end)
            if spans:
                audio = self._apply_mutes(audio, start, spans)
            self.out_pos = end
            self.mutes.prune(self.out_pos - self.sr)

        self.level_out = float(np.sqrt(np.mean(audio * audio))) if n else 0.0
        return audio

    def _apply_mutes(self, audio, start, spans):
        n = len(audio)
        idx = np.arange(start, start + n)
        env = np.zeros(n, dtype=np.float32)
        ramp = max(1, int(self.RAMP * self.sr))
        for s, e in spans:
            up = (idx - s) / ramp
            down = (e - idx) / ramp
            env = np.maximum(env, np.clip(np.minimum(up, down), 0.0, 1.0))
        if self.mode == "pitido":
            tone = np.sin(2.0 * np.pi * self.beep_freq * idx / self.sr)
            tone = (tone * self.beep_volume).astype(np.float32)
        else:
            tone = np.zeros(n, dtype=np.float32)
        return (audio * (1.0 - env) + tone * env).astype(np.float32)
