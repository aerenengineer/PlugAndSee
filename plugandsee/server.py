"""Yalnızca bu bilgisayara açık küçük web sunucusu."""
import io
import json
import os
import re
import sys
import tempfile
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import __version__

BASE = os.path.join(getattr(sys, "_MEIPASS", ""), "plugandsee") if hasattr(sys, "_MEIPASS") else os.path.dirname(__file__)
MAX_UPLOAD = 128 * 1024 * 1024
CSP = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:"


def library_zip():
    """Arduino IDE'nin 'Add .ZIP Library' ile kuracağı kütüphane."""
    root = next((r for r in (os.path.join(BASE, "arduino"), os.path.join(BASE, "..", "arduino")) if os.path.isdir(r)), None)
    if not root:
        raise ValueError("the library is not in this install; use the arduino/PlugAndSee folder from the GitHub repo")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for d, _, fs in os.walk(os.path.join(root, "PlugAndSee")):
            for f in sorted(fs):
                p = os.path.join(d, f)
                z.write(p, os.path.relpath(p, root))
    return buf.getvalue()


def make_server(hub, manager, port):
    class H(BaseHTTPRequestHandler):
        server_version = "PlugAndSee/" + __version__
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8", extra=()):
            if not isinstance(body, bytes):
                body = (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode()
            self.send_response(code)
            for k, v in (("Content-Type", ctype), ("Content-Length", str(len(body))),
                         ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                         ("Content-Security-Policy", CSP), *extra):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _local(self):
            """DNS rebinding'e karşı: yalnızca yerel ad ile gelen istekler."""
            host = re.sub(r":\d+$", "", self.headers.get("Host", ""))
            if host in ("127.0.0.1", "localhost"):
                return True
            self.close_connection = True
            self._send(403, {"error": "yalnızca yerel erişim"})
            return False

        def _src(self, sid):
            s = hub.sources.get(sid)
            if not s:
                raise ValueError("device not found")
            return s

        def do_GET(self):
            if not self._local():
                return
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if u.path == "/":
                    with open(os.path.join(BASE, "web", "index.html"), "rb") as f:
                        self._send(200, f.read(), "text/html; charset=utf-8")
                elif u.path == "/api/ping":
                    self._send(200, {"app": "plugandsee", "version": __version__})
                elif u.path == "/api/state":
                    self._send(200, hub.state(int(q.get("since", 0)), q.get("epoch")))
                elif u.path == "/api/lib":
                    self._send(200, library_zip(), "application/zip",
                               [("Content-Disposition", 'attachment; filename="PlugAndSee-kutuphane.zip"')])
                elif u.path == "/api/vars":
                    self._send(200, self._src(q.get("id")).variables(q.get("q", "")))
                elif u.path == "/api/csv":
                    s = self._src(q.get("id"))
                    name = re.sub(r"[^\w.-]+", "_", s.title, flags=re.ASCII).strip("_") or "plugandsee"
                    self._send(200, "\ufeff" + s.csv(), "text/csv; charset=utf-8",
                               [("Content-Disposition", f'attachment; filename="{name}.csv"')])
                else:
                    self._send(404, {"error": "yok"})
            except (ValueError, AttributeError) as e:
                self._send(400, {"error": str(e)})
            except (ConnectionError, BrokenPipeError):
                pass

        def do_POST(self):
            if not self._local():
                return
            # Özel başlık, başka sitelerin tarayıcı üzerinden komut göndermesini engeller (CORS preflight)
            if self.headers.get("X-PlugAndSee") != "1":
                self.close_connection = True
                return self._send(403, {"error": "yetkisiz"})
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                n = int(self.headers.get("Content-Length", 0))
                if not 0 <= n <= MAX_UPLOAD:
                    self.close_connection = True
                    raise ValueError("file is too large")
                body = self.rfile.read(n)
                if u.path == "/api/upload":
                    self._upload(q, body)
                elif u.path == "/api/action":
                    self._action(json.loads(body))
                else:
                    return self._send(404, {"error": "yok"})
                self._send(200, {"ok": True})
            except (ConnectionError, BrokenPipeError):
                pass
            except Exception as e:
                self._send(400, {"error": str(e) or type(e).__name__})

        def _upload(self, q, body):
            s = self._src(q.get("id"))
            name = re.sub(r"[^\w.-]+", "_", os.path.basename(q.get("name", "")))[-80:]
            if not name.lower().endswith((".elf", ".map", ".axf", ".out")):
                raise ValueError("pick a .elf or .map file")
            d = os.path.join(tempfile.gettempdir(), "plugandsee")
            os.makedirs(d, exist_ok=True)
            p = os.path.join(d, name)
            with open(p, "wb") as f:
                f.write(body)
            s.use_file(p)

        def _action(self, a):
            op, sid = a.get("op"), a.get("id")
            if op == "auto":
                manager.set_auto(a.get("on"))
            elif op == "scan_net":
                manager.scan_net()
            elif op == "add_net":
                manager.add_net(str(a.get("addr", "")))
            elif op == "remove":
                manager.remove(sid)
            elif op == "connect":
                manager.connect(str(sid))
            else:
                self._src(sid).action(op, a)

    class S(ThreadingHTTPServer):
        daemon_threads = True
        # Windows'ta SO_REUSEADDR aynı portu iki programa açtırır
        allow_reuse_address = os.name != "nt"

        def handle_error(self, request, client_address):
            pass

    return S(("127.0.0.1", port), H)
