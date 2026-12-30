import argparse
import json
import sys
import threading
import urllib.request
import webbrowser

from plugandsee import __version__
from plugandsee.core import CONFIG, Hub
from plugandsee.server import make_server


def already_running(port):
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/api/ping", timeout=0.7) as r:
            return json.load(r).get("app") == "plugandsee"
    except Exception:
        return False


def main():
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")   # Windows konsolu
    ap = argparse.ArgumentParser(prog="plugandsee", description="Plug in a board, see its data.")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--demo", action="store_true", help="run with fake data, no board needed")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args()

    if already_running(a.port):
        print("PlugAndSee is already running, opening it in the browser. / Zaten çalışıyor, tarayıcıda açılıyor.")
        if not a.no_browser:
            webbrowser.open(f"http://127.0.0.1:{a.port}/")
        return

    hub = Hub(None if a.demo else CONFIG)
    if a.demo:
        from plugandsee.demo import DemoManager as M
    else:
        from plugandsee.manager import Manager as M
    man = M(hub)
    for port in range(a.port, a.port + 20):
        try:
            srv = make_server(hub, man, port)
            break
        except OSError:
            continue
    else:
        sys.exit("No free port found. / Boş port bulunamadı.")
    man.start()
    url = f"http://127.0.0.1:{port}/"
    print(f"PlugAndSee {__version__} → {url}\nClose this window or press Ctrl+C to quit. / Kapatmak için bu pencereyi kapat.")
    if not a.no_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        man.stop()


if __name__ == "__main__":
    main()
