"""Ortak kaynak sınıfı ve merkez (Hub)."""
import collections
import csv
import io
import json
import os
import threading
import time
import uuid

CONFIG = os.path.join(os.path.expanduser("~"), ".plugandsee.json")
MAX_FRAMES = 40000


class Source:
    kind = "?"

    def __init__(self, hub, sid, title, detail=""):
        self.hub = hub
        self.id = sid
        self.title = title
        self.detail = detail
        self.status = "connecting"
        self.status_detail = ""
        self.frames = collections.deque(maxlen=MAX_FRAMES)   # (seq, t, {ad: değer})
        self.lines = collections.deque(maxlen=1000)          # (seq, t, yön, metin)
        self.units = {}
        self.pins = None
        self.pin_watch = set()
        self.last_rx = 0.0
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None

    # -- yaşam döngüsü
    def start(self):
        if self._thread and self._thread.is_alive():
            if not self._stop.is_set():
                return
            self._thread.join(20)
        self._stop.clear()
        self.set_status("connecting")
        self._thread = threading.Thread(target=self._guard, name=self.id, daemon=True)
        self._thread.start()

    def stop(self, status="released"):
        self._stop.set()
        t = self._thread
        if t and t is not threading.current_thread():
            t.join(5)
        self.set_status(status)

    @property
    def running(self):
        return bool(self._thread and self._thread.is_alive() and not self._stop.is_set())

    def _guard(self):
        while not self._stop.is_set():
            try:
                self.run()
            except Exception as e:             # tek kaynağın hatası paneli düşürmesin
                self.set_status("error", f"{type(e).__name__}: {e}"[:300])
            if self._stop.wait(3):
                break

    def run(self):
        raise NotImplementedError

    # -- veri girişi
    def set_status(self, code, detail=""):
        self.status, self.status_detail = code, detail

    def push(self, values, t=None):
        """values: {ad: (değer, birim)}"""
        if not values:
            return
        t = t or time.time()
        with self.lock:
            for k, (_, u) in values.items():
                if u or k not in self.units:
                    self.units[k] = u
            self.frames.append((self.hub.next_seq(), round(t, 3), {k: v[0] for k, v in values.items()}))
        self.last_rx = time.time()

    def log(self, text, direction="rx"):
        with self.lock:
            self.lines.append((self.hub.next_seq(), round(time.time(), 3), direction, text[:500]))

    def set_pins(self, groups, t=None):
        """groups: [{"g": "GPIOA", "pins": [{"n","m","v"}]}]"""
        self.pins = groups
        w = {p["n"]: (p["mv"], "mV") if "mv" in p else (p["v"], "") for g in groups for p in g["pins"] if p["n"] in self.pin_watch}
        self.push(w, t)

    # -- çıkış
    def info(self):
        return {}

    def snapshot(self, since):
        with self.lock:
            fr, ln = [], []
            for f in reversed(self.frames):
                if f[0] <= since or len(fr) >= 6000:
                    break
                fr.append(f[1:])
            for x in reversed(self.lines):
                if x[0] <= since or len(ln) >= 400:
                    break
                ln.append(x[1:])
            d = {"id": self.id, "kind": self.kind, "title": self.title, "detail": self.detail,
                 "status": self.status, "status_detail": self.status_detail, "units": dict(self.units),
                 "pins": self.pins, "pin_watch": sorted(self.pin_watch),
                 "frames": fr[::-1], "lines": ln[::-1]}
        d.update(self.info())
        return d

    def clear(self):
        with self.lock:
            self.frames.clear()
            self.lines.clear()
            self.units.clear()

    def csv(self):
        with self.lock:
            frames = list(self.frames)
        names = []
        for _, _, v in frames:
            for k in v:
                if k not in names:
                    names.append(k)
        out = io.StringIO()
        w = csv.writer(out)
        # Elektronik tablo formülü olarak yorumlanabilecek başlıklar etkisizleştirilir
        w.writerow(["unix_time"] + [("'" + n) if n[:1] in "=+-@" else n for n in names])
        for _, t, v in frames:
            w.writerow([f"{t:.3f}"] + [v.get(n, "") for n in names])
        return out.getvalue()

    def action(self, op, a):
        if op == "release":
            self.stop()
        elif op == "connect":
            self.start()
        elif op == "clear":
            self.clear()
        elif op == "pin_watch":
            n = str(a["name"])
            (self.pin_watch.add if a.get("on") else self.pin_watch.discard)(n)
        else:
            raise ValueError("unknown action: " + str(op))


class Hub:
    def __init__(self, config_path=CONFIG):
        self.epoch = uuid.uuid4().hex[:8]
        self.sources = {}
        self.available = []          # bağlanılmamış portlar / ağdaki cihazlar
        self.lock = threading.RLock()
        self._seq = 0
        self._seq_lock = threading.Lock()
        self.config_path = config_path
        self.notes = {}
        self.config = {"auto": True, "net": [], "watch": {}}
        try:
            with open(config_path or os.devnull, encoding="utf-8") as f:
                c = json.load(f)
            for k, d in self.config.items():
                if isinstance(c.get(k), type(d)):
                    self.config[k] = c[k]
        except (OSError, ValueError, AttributeError):
            pass

    def next_seq(self):
        with self._seq_lock:
            self._seq += 1
            return self._seq

    def save(self):
        if not self.config_path:
            return
        with self.lock:
            try:
                tmp = self.config_path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self.config, f, ensure_ascii=False, indent=1)
                os.replace(tmp, self.config_path)
            except OSError:
                pass

    def add(self, src):
        with self.lock:
            self.sources[src.id] = src
        src.start()
        return src

    def remove(self, sid):
        with self.lock:
            s = self.sources.pop(sid, None)
        if s:
            s.stop()

    def state(self, since, epoch):
        if epoch != self.epoch:
            since = 0
        seq = self._seq                 # önce al: arada gelen veri bir sonraki isteğe kalır
        with self.lock:
            srcs = list(self.sources.values())
        return {"epoch": self.epoch, "seq": seq, "now": time.time(), "auto": self.config["auto"],
                "available": self.available, "notes": self.notes,
                "sources": [s.snapshot(since) for s in srcs]}
