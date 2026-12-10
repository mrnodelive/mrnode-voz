"""
MRnode voz - enlace local de subtítulos (para una fuente de navegador de OBS, TikTok Studio, etc.).

Sirve una página con fondo TRANSPARENTE que muestra el mismo subtítulo que la cámara,
con el mismo retraso. Solo escucha en este computador (127.0.0.1).
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>MRnode voz - subtitulos</title>
<style>
html,body{margin:0;background:transparent;overflow:hidden;height:100%%}
#w{position:fixed;left:0;right:0;%(pos)s:4%%;text-align:center;padding:0 5%%}
#t{display:inline-block;max-width:90%%;color:#fff;background:rgba(0,0,0,.6);border-radius:8px;
   padding:.25em .6em;font:600 %(size)spx/1.25 "Segoe UI",Arial,sans-serif;display:none}
</style></head><body><div id="w"><span id="t"></span></div>
<script>
var t=document.getElementById('t'),last=null;
function tick(){fetch('subs.json',{cache:'no-store'}).then(function(r){return r.json()}).then(function(d){
 if(d.text!==last){last=d.text;t.textContent=d.text;t.style.display=d.text?'inline-block':'none';}
}).catch(function(){}).finally(function(){setTimeout(tick,150)});}
tick();
</script></body></html>"""


class SubsServer:
    def __init__(self, track, port=8765):
        self.track = track
        self.port = port
        self.position = "abajo"
        self.size = "pequeña"
        self._httpd = None

    @property
    def url(self):
        return "http://127.0.0.1:%d/subs.html" % self.port

    def start(self):
        if self._httpd:
            return
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, body, ctype):
                data = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                path = self.path.split("?")[0]
                if path == "/subs.json":
                    text = outer.track.current(time.monotonic())
                    self._send(json.dumps({"text": text or ""}), "application/json; charset=utf-8")
                elif path in ("/", "/subs.html"):
                    page = PAGE % {"pos": "top" if outer.position == "arriba" else "bottom",
                                   "size": 34 if outer.size == "pequeña" else 46}
                    self._send(page, "text/html; charset=utf-8")
                else:
                    self.send_error(404)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self._httpd.daemon_threads = True
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()

    def stop(self):
        if self._httpd:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except Exception:
                pass
            self._httpd = None
