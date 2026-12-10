<p align="center">
  <img src="mrnode_voz/recursos/logo.png" alt="MRnode voz" width="160">
</p>

<h1 align="center">MRnode voz</h1>

<p align="center">
  Censura en tiempo real las palabras que tú elijas durante tus directos: pitido en el micrófono,<br>
  cámara virtual con el mismo retraso y subtítulos para OBS. Gratis, sin nube y 100 % en tu computador.
</p>

---

## ¿Qué hace?

Escucha tu micrófono, reconoce lo que dices **sin conectarse a internet** y, cuando detecta una palabra o frase de tu lista, la tapa con un pitido antes de que le llegue a tu audiencia.

- **Pitido sobre la palabra.** El audio pasa por una línea de retraso, así que el pitido cae justo sobre la palabra y no después.
- **Micrófono virtual.** El audio ya censurado sale por un micrófono virtual (VB-CABLE) que eliges en OBS, Discord, TikTok Live, etc.
- **Cámara virtual sincronizada.** La imagen se retrasa lo mismo que el sonido para que voz y video sigan alineados (Unity Capture).
- **Subtítulos para OBS.** Un enlace local que se agrega como fuente de navegador. Los subtítulos salen en el idioma en que hablas y las palabras censuradas aparecen tapadas.
- **16 idiomas**, con modelo de voz rápido o preciso por idioma, descargable desde la app.
- **Tu lista de palabras.** Escribe palabras o frases, y usa **Exportar / Importar** para guardarlas en un `.txt`, editarlas a mano o compartirlas.
- **Mezcla opcional del audio del escritorio** en el micrófono virtual.
- **Sin cuentas, sin anuncios, sin telemetría.**

## Instalación (usuarios)

1. Descarga `MRnode-voz-instalador.exe` desde la sección **Releases** de este repositorio.
2. Ábrelo y sigue el asistente. Puede instalar la cámara virtual y el micrófono virtual (VB-CABLE, que se descarga de vb-audio.com en ese momento).
3. Reinicia el computador si Windows lo pide.
4. Abre **MRnode voz**, elige tu micrófono real, el idioma y descarga el modelo de voz.

> Requiere Windows 10/11 de 64 bits.

## Uso rápido

1. En **Micrófono** elige el real, y en **Salida** el `CABLE Input` (VB-CABLE).
2. Agrega las palabras a censurar (separadas por comas) o usa **Importar**.
3. Ajusta el **retraso**. Con 4 s todo se silencia bien. Bájalo si tu equipo lo permite.
4. Pulsa **Activar filtro**. El botón muestra "Iniciando…" mientras carga el modelo.
5. En OBS usa `CABLE Output` como micrófono y, si quieres, la cámara **Unity Video Capture**.
6. Para subtítulos: activa **Subtítulos para OBS**, pulsa **Copiar enlace** y agrégalo en OBS como *Fuente de navegador*.

### Si no tapa una palabra

- Sube el retraso. El reconocimiento tarda entre 2 y 4 s según el modelo.
- El registro de la app muestra qué entendió el modelo (`oyó: …`). Si lo escribió distinto a como lo tienes en la lista, agrega esa grafía.
- El modo sensible y el modelo rápido son los valores por defecto. Con el modelo grande es más preciso pero más lento.
- Ajusta **Adelantar pitido** (ms) si el pitido llega un poco tarde.

### Formato de las palabras exportadas

Un archivo de texto, una palabra o frase por línea. Las líneas vacías y las que empiezan con `#` se ignoran al importar.

```text
# MRnode voz - lista de palabras
palabra uno
otra frase completa
```

## Ejecutar desde el código

Requiere Python 3.13.

```bat
INSTALAR.bat            :: instala las librerías
INSTALAR_DRIVERS.bat    :: cámara y micrófono virtuales (pide administrador)
EJECUTAR.bat            :: abre la app
```

O a mano:

```bat
py -3.13 -m pip install -r requirements.txt
py -3.13 main.py
```

Pruebas del núcleo de audio (no necesitan micrófono):

```bat
PROBAR_NUCLEO.bat
```

## Construir el instalador `.exe`

1. Instala [Inno Setup 6](https://jrsoftware.org/isdl.php) (gratis).
2. Ejecuta `CONSTRUIR_INSTALADOR.bat`. Usa PyInstaller y luego Inno Setup.
3. El resultado queda en `salida\MRnode-voz-instalador.exe`.

## Estructura

| Archivo | Función |
|---|---|
| `main.py` | Punto de entrada |
| `gui.py`, `models_window.py` | Interfaz (tkinter) y gestor de modelos |
| `engine.py` | Captura, reconocimiento (Vosk) y salida de audio |
| `core.py` | Línea de retraso y lógica de silenciado por tiempos |
| `camera.py` | Cámara virtual retrasada |
| `subtitles.py`, `subs_server.py` | Subtítulos y servidor local para OBS |
| `desktop_audio.py` | Mezcla opcional del audio del escritorio |
| `config.py` | Idiomas, valores por defecto y configuración |
| `instalador/` | Script de Inno Setup y utilidades de drivers |

## Datos y privacidad

Todo se procesa en tu computador. El audio no se envía a ningún servidor. Los modelos de voz se descargan una vez y tu configuración y palabras se guardan en `%APPDATA%\MRnode voz`.

## Componentes de terceros

- [Vosk](https://alphacephei.com/vosk/): reconocimiento de voz sin conexión (Apache 2.0).
- [VB-CABLE](https://vb-audio.com/Cable/): micrófono virtual, donationware de VB-Audio. **No** se incluye en este repositorio, se descarga desde su sitio oficial al instalar. Revisa su licencia antes de redistribuir.
- [Unity Capture](https://github.com/schellingb/UnityCapture): cámara virtual DirectShow (MIT).
- [pyvirtualcam](https://github.com/letmaik/pyvirtualcam): puente de cámara virtual (GPL-2.0). Ten en cuenta esta licencia si distribuyes el programa.
- sounddevice, NumPy, OpenCV, Pillow, PyAudioWPatch.

## Limitaciones conocidas

- El reconocimiento no es perfecto. Una palabra mal entendida por el modelo no se tapa. Por eso conviene un retraso generoso y agregar las variantes que el registro muestre.
- Los modelos pequeños no conocen todas las palabras (jergas, insultos poco comunes). Agrega la grafía que aparezca en el registro.
- Solo Windows.

## Apoyo

La app es gratuita. Si te sirve y quieres apoyar el proyecto, puedes hacerlo aquí:
[Donar con PayPal](https://www.paypal.com/donate/?hosted_button_id=Z35UG2WYQ8KNC)

## Licencia

Define aquí la licencia de tu código (por ejemplo MIT) y agrega el archivo `LICENSE`. Si distribuyes el programa con pyvirtualcam, revisa las condiciones de la GPL-2.0.
