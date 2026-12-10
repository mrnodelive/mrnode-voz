"""
Prueba automática del núcleo de censura (no usa micrófono ni Vosk).
Simula voz y reconocimiento, y comprueba que SOLO se tapa la palabra prohibida.

Uso:   py prueba_nucleo.py
"""

import numpy as np

from core import DelayLine, Pipeline, normalize, phonetic

SR = 48000
BLOCK = SR // 50  # bloques de 20 ms, como un micrófono real


def run(mode="pitido", match="exacta", words=("mierda",), partial_text="hola mierda",
        trigger_s=3.5, delay=1.5, total_s=6.0):
    """Alimenta audio 'de voz' (seno de 220 Hz) y dispara el texto reconocido en trigger_s."""
    pl = Pipeline(SR, delay=delay, mode=mode, match=match)
    pl.set_words(words)
    total = int(total_s * SR)
    t = np.arange(total) / SR
    voice = (0.5 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    out = np.full(total, np.nan, dtype=np.float32)
    fired = False
    pl.fired_spans = []  # tramos marcados justo al reconocer (luego el núcleo los va limpiando)
    for k in range(0, total - BLOCK, BLOCK):
        end = pl.push_input(voice[k:k + BLOCK])
        if not fired and end >= int(trigger_s * SR):
            pl.on_partial(partial_text, end)
            pl.fired_spans = list(pl.mutes.intervals)
            fired = True
        before = pl.out_pos
        y = pl.pull_output(BLOCK)
        if pl.started and pl.out_pos - before == BLOCK:
            out[before:before + BLOCK] = y
    return pl, voice, out


def check(name, cond):
    print(("  OK   " if cond else "  FALLA") + "  " + name)
    return bool(cond)


def main():
    ok = True

    print("1) Normalización")
    ok &= check("quita tildes y mayúsculas", normalize("MIERDÁ!").strip() == "mierda")
    ok &= check("conserva la ñ", "ñ" in normalize("Año"))

    print("2) Pitido sobre la palabra y audio intacto fuera de ella")
    pl, voice, out = run()
    spans = pl.fired_spans
    ok &= check("se marcó un tramo", len(spans) == 1)
    s, e = spans[0]
    ramp = int(pl.RAMP * SR) + 2
    known = ~np.isnan(out)
    outside = known.copy()
    outside[max(0, s - ramp):e + ramp] = False
    ok &= check("fuera del tramo el audio sale idéntico", np.allclose(out[outside], voice[outside], atol=1e-6))
    inside = np.zeros_like(known)
    inside[s + ramp:e - ramp] = True
    inside &= known
    idx = np.arange(len(out))
    tone = pl.beep_volume * np.sin(2 * np.pi * pl.beep_freq * idx / SR)
    ok &= check("dentro del tramo suena el pitido", np.allclose(out[inside], tone[inside], atol=1e-4))
    ok &= check("duración del pitido razonable (0.3 a 1.6 s)", 0.3 <= (e - s) / SR <= 1.6)
    ok &= check("sin escapes (el retraso alcanzó)", pl.stats["escapes"] == 0)

    print("3) Modo silencio")
    pl, voice, out = run(mode="silencio")
    s, e = pl.fired_spans[0]
    mid = slice(s + 500, e - 500)
    ok &= check("el tramo queda en silencio", np.allclose(out[mid], 0.0, atol=1e-6))

    print("4) Palabras que no están en la lista no se tocan")
    pl, voice, out = run(partial_text="hola buenas tardes")
    ok &= check("no se marca nada", pl.fired_spans == [])
    known = ~np.isnan(out)
    ok &= check("el audio sale idéntico", np.allclose(out[known], voice[known], atol=1e-6))

    print("5) Raíz: 'mierd' atrapa 'mierdas', exacta no")
    pl, _, _ = run(match="raiz", words=("mierd",), partial_text="que mierdas")
    ok &= check("raíz detecta mierdas", pl.stats["censuradas"] == 1)
    pl, _, _ = run(match="exacta", words=("mierd",), partial_text="que mierdas")
    ok &= check("exacta no detecta mierdas", pl.stats["censuradas"] == 0)

    print("6) Retraso insuficiente: se cuenta el escape")
    pl, _, _ = run(delay=0.4, trigger_s=3.5)
    ok &= check("registra que algo se escapó", pl.stats["escapes"] == 1)

    print("7) Palabra no atrapada en vivo pero sí en la frase final")
    pl, _, _ = run(partial_text="hola")
    pl.on_final("hola mierda")
    ok &= check("se cuenta como no detectada", pl.stats["perdidas"] == 1)

    print("8) Misma palabra repetida en parciales sucesivos: se censura una vez")
    pl = Pipeline(SR, delay=1.0)
    pl.set_words(["mierda"])
    pl.push_input(np.zeros(SR * 3, dtype=np.float32))
    for n in range(5):
        pl.on_partial("hola mierda", SR * 3 + n * 960)
    ok &= check("una sola censura", pl.stats["censuradas"] == 1)

    print("9) Búfer circular tras dar muchas vueltas")
    line = DelayLine(1000, 1.0)
    for k in range(50):
        line.push(np.full(300, k, dtype=np.float32))
    end = line.write_pos
    ok &= check("lee lo último escrito", np.all(line.read(end - 300, end) == 49))

    print("10) Coincidencia 'parecida' (suena igual / casi igual)")
    pl = Pipeline(SR, match="parecida")
    pl.set_words(["puta", "mierda", "verga", "pendejo", "cabron"])
    hit = lambda w: bool(pl.find_matches([w]))
    ok &= check("distinta escritura, mismo sonido: berga, kabron", hit("berga") and hit("kabron"))
    ok &= check("plural: mierdas, putas, pendejos", hit("mierdas") and hit("putas") and hit("pendejos"))
    ok &= check("casi igual en palabras largas: pendeho", hit("pendeho"))
    ok &= check("no confunde: verde, puerta, pelota, cuenta, hola, bueno, tardes",
                not any(hit(w) for w in ("verde", "puerta", "pelota", "cuenta", "hola", "bueno", "tardes")))
    ok &= check("palabras cortas no se aproximan: puto no es puta", not hit("puto"))
    ok &= check("clave fonética b/v, c/k, h muda",
                phonetic("vaca") == phonetic("baka") and phonetic("hoy") == phonetic("oi"))

    print("11) Frases")
    pl = Pipeline(SR, match="exacta")
    pl.set_words(["hijo de puta", "puta"])
    ok &= check("la frase se detecta entera", pl.find_matches(["hola", "hijo", "de", "puta"]) == [(1, 3)])
    ok &= check("'hijo' o 'de' sueltos no se tapan", pl.find_matches(["mi", "hijo", "de", "casa"]) == [])
    ok &= check("la palabra sola sigue funcionando", pl.find_matches(["que", "puta"]) == [(1, 1)])
    pl.set_words(["Hijo  de PUTA", "hijo de puta", "MIERDA"])
    ok &= check("se normaliza y no se duplica", pl.banned == {"hijo de puta", "mierda"})

    print("12) Palabra que NO es la última: el pitido va antes")
    spans = {}
    for label, text in (("ultima", "hola mierda"), ("primera", "mierda que bueno")):
        pl = Pipeline(SR, delay=1.0, match="exacta")
        pl.set_words(["mierda"])
        pl.push_input(np.zeros(SR * 4, dtype=np.float32))
        pl.on_partial(text, SR * 4)
        spans[label] = pl.mutes.intervals[0]
    ok &= check("termina antes cuando hay palabras después", spans["primera"][1] < spans["ultima"][1])
    ok &= check("el tramo sigue cubriendo la palabra", spans["primera"][1] - spans["primera"][0] > 0.4 * SR)

    print("13) Palabra que Vosk solo confirma al cerrar la frase")
    for delay, expect_censura, expect_perdida in ((2.0, 1, 0), (0.3, 1, 1)):
        pl = Pipeline(SR, delay=delay, match="exacta", mode="silencio")
        pl.set_words(["mierda"])
        total = 8 * SR
        voice = (0.5 * np.sin(2 * np.pi * 220 * np.arange(total) / SR)).astype(np.float32)
        out = np.full(total, np.nan, dtype=np.float32)
        fired = False
        for k in range(0, total - BLOCK, BLOCK):
            end = pl.push_input(voice[k:k + BLOCK])
            if not fired and end >= int(5.0 * SR):
                pl.on_final("hola mierda", end)
                fired = True
            before = pl.out_pos
            y = pl.pull_output(BLOCK)
            if pl.started and pl.out_pos - before == BLOCK:
                out[before:before + BLOCK] = y
        silent = int(np.sum(np.abs(out[~np.isnan(out)]) < 1e-6))
        if delay == 2.0:
            ok &= check("con retraso suficiente se tapa al cerrar la frase",
                        pl.stats["censuradas"] == expect_censura and pl.stats["perdidas"] == expect_perdida
                        and silent > 0.3 * SR)
        else:
            ok &= check("con retraso corto se cuenta como no alcanzada",
                        pl.stats["perdidas"] == expect_perdida)

    print("14) Otros idiomas: alemán, coreano y chino")
    ok &= check("alemán: la ß y la ü no rompen el texto",
                normalize("Straße Müller").split() == ["straße", "muller"])
    ok &= check("coreano: no se borran las letras", normalize("안녕하세요, 여러분!").split() == ["안녕하세요", "여러분"])
    pl = Pipeline(SR, match="exacta")
    pl.set_words(["你好", "씨발", "fuck you"])
    ok &= check("chino: el reconocedor corta distinto y aun así se detecta",
                pl.find_matches("大家 你 好 世界".split()) == [(1, 2)] and pl.find_matches("你好吗".split()) == [(0, 0)])
    ok &= check("coreano detectado", pl.find_matches("그 씨발 뭐야".split()) == [(1, 1)])
    ok &= check("inglés: frase", pl.find_matches("hey fuck you man".split()) == [(1, 2)])
    ok &= check("chino de otra frase no da falsos positivos", pl.find_matches("大家 好 世界".split()) == [])
    ok &= check("duración de una letra china es de sílaba", Pipeline.estimate_duration("你好") < 0.5)

    print("15) Subtítulos: las palabras prohibidas salen como ***")
    pl = Pipeline(SR, match="parecida")
    pl.set_words(["hijo de puta", "mierda"])
    ok &= check("frase y palabra tapadas, el resto intacto",
                pl.mask_text("hola hijo de puta que mierda") == (["hola", "***", "que", "***"], True))
    ok &= check("sin coincidencias no se toca nada", pl.mask_text("hola que tal") == (["hola", "que", "tal"], False))

    print("16) Tiempos reales de Vosk: el pitido cae sobre la palabra aunque se reconozca tarde")
    pl = Pipeline(SR, delay=1.5, mode="silencio", match="exacta")
    pl.set_words(["mierda"])
    end = pl.push_input(np.ones(int(3.1 * SR), dtype=np.float32))   # la palabra se dijo en 2.0-2.5 s
    pl.on_partial("hola mierda", end, timed=[("hola", int(1.5 * SR), int(1.9 * SR)),
                                               ("mierda", int(2.0 * SR), int(2.5 * SR))])
    a, b = pl.mutes.intervals[0]
    ok &= check("cubre la palabra (2.0 a 2.5 s)", a <= 2.0 * SR and b >= 2.5 * SR)
    ok &= check("no se pasa de largo (menos de 0.9 s)", (b - a) < 0.9 * SR)

    print()
    print("TODO BIEN" if ok else "HAY FALLAS")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
