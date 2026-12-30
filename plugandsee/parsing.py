"""Seri/ağ üzerinden gelen metin satırlarını {kanal: (değer, birim)} sözlüğüne çevirir.

Desteklenen biçimler (hiçbir ayar gerekmez):
    temp=24.5 hum=50            Sicaklik: 24.5 C, Nem: %50 / 50 %
    {"imu": {"ax": 0.1}}        JSON (iç içe olabilir)
    24.5,50,1013                CSV (varsa önceki başlık satırı isim olur)
    512                         tek sayı
"""
import json
import math
import re

NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_UNIT = r"(?:\s?(?P<unit>°\s?[CFK]?|%|[A-Za-zµμΩ][A-Za-zµμΩ/²0-9]{0,5})(?![\w]*\s*[:=]))?"
_KV = re.compile(
    r"(?P<key>[^\W\d][\w.\-/\[\]]*(?:\s[^\W\d][\w.\-/\[\]]*){0,3})"
    r"(?:\s?\([^)]{0,12}\))?\s*[:=]\s*%?\s*"
    r"(?:(?P<num>" + NUM + r")(?![\w.:]*:)(?!x[0-9a-fA-F])(?![\d.]*\.\d)" + _UNIT + r"(?![\w])"
    r"|(?P<word>ON|OFF|HIGH|LOW|TRUE|FALSE|AÇIK|KAPALI|ACIK)\b)",
    re.IGNORECASE,
)
_WORDS = {"on": 1, "high": 1, "true": 1, "açık": 1, "acik": 1,
          "off": 0, "low": 0, "false": 0, "kapali": 0, "kapalı": 0}
_SPLIT = re.compile(r"[,;\t ]+")
_NUM_ONLY = re.compile(r"^" + NUM + r"$")
MAX_CHANNELS = 64


def _flatten(obj, prefix, out):
    if isinstance(obj, bool):
        out[prefix or "value"] = (int(obj), "")
    elif isinstance(obj, (int, float)):
        if math.isfinite(obj):
            out[prefix or "value"] = (obj, "")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _flatten(v, f"{prefix}.{k}" if prefix else str(k), out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:32]):
            _flatten(v, f"{prefix}[{i}]", out)


def _num(text):
    v = float(text)
    if not math.isfinite(v):
        return None
    return int(v) if re.match(r"^[-+]?\d+$", text) and abs(v) < 2**53 else v


class LineParser:
    """Durumlu ayrıştırıcı: CSV başlığını ve hangi kanalların tekrar ettiğini hatırlar.

    Açılış mesajlarındaki tek seferlik "boot: 1" gibi alanlar kanal olmasın diye
    anahtar=değer kanalları ancak ikinci görülüşte kabul edilir.
    """

    def __init__(self):
        self.header = None
        self.seen = {}
        self.channels = set()

    def feed(self, line):
        line = line.strip()
        if not line:
            return {}
        if line[0] in "{[":
            try:
                obj = json.loads(line)
            except (ValueError, RecursionError):
                obj = None
            if obj is not None:
                out = {}
                _flatten(obj, "", out)
                return self._admit(out, sure=True)

        parts = [p for p in _SPLIT.split(line) if p]
        if parts and all(_NUM_ONLY.match(p) for p in parts):
            names = None
            if self.header and len(self.header) == len(parts):
                names = self.header
            elif len(parts) == 1:
                names = ["value"]
            else:
                names = [f"ch{i + 1}" for i in range(len(parts))]
            out = {}
            for n, p in zip(names, parts):
                v = _num(p)
                if v is not None:
                    out[n] = (v, "")
            return self._admit(out, sure=True)

        out = {}
        for m in _KV.finditer(line):
            key = m.group("key").strip()
            if m.group("num") is not None:
                v = _num(m.group("num"))
                if v is not None:
                    out[key] = (v, (m.group("unit") or "").strip())
            else:
                out[key] = (_WORDS[m.group("word").lower().replace("i̇", "i")], "")
        if out:
            return self._admit(out, sure=False)

        # "zaman,sicaklik,nem" gibi bir başlık satırı olabilir
        cells = [c.strip().strip('"') for c in re.split(r"[,;\t]", line)]
        if 2 <= len(cells) <= 32 and all(
            c and len(c) <= 32 and re.match(r"^[^\W\d]", c) for c in cells
        ) and len(set(cells)) == len(cells):
            self.header = cells
        return {}

    def _admit(self, out, sure):
        good = {}
        for k, v in out.items():
            k = k[:48]
            if k not in self.channels:
                n = self.seen[k] = self.seen.get(k, 0) + 1
                if len(self.seen) > 1000:
                    self.seen.clear()
                if (not sure and n < 2) or len(self.channels) >= MAX_CHANNELS:
                    continue
                self.channels.add(k)
            good[k] = v
        return good


# --- baud otomatik bulma ----------------------------------------------------

BAUDS = [115200, 9600, 57600, 38400, 19200, 230400, 921600, 460800, 74880,
         250000, 500000, 1000000, 4800, 2400]


def text_score(data):
    """0..1: verinin ne kadarı okunabilir metin."""
    if not data:
        return 0.0
    good = 0
    text = data.decode("utf-8", errors="replace")
    total = 0
    for ch in text:
        n = len(ch.encode("utf-8")) if ch != "\ufffd" else 1
        total += n
        if ch in "\r\n\t" or (ch.isprintable() and ch != "\ufffd"
                              and (ord(ch) < 0x250 or ch in "°µμΩω²³→•✓─│█")):
            good += n
    return good / max(total, 1)


class BaudHunter:
    """Gelen baytlara bakıp doğru baud'u arar. feed() yeni baud ya da None döner."""

    MIN = 48

    def __init__(self, start=115200):
        self.order = [start] + [b for b in BAUDS if b != start]
        self.i = 0
        self.tried = 0
        self.buf = b""
        self.t0 = None
        self.scores = {}
        self.locked = False
        self.binary = False

    @property
    def baud(self):
        return self.order[self.i]

    def feed(self, data, now):
        if self.binary:
            return None
        if self.t0 is None:
            self.t0 = now
        self.buf = (self.buf + data)[-256:]
        if self.locked:
            # Karta başka baud'lu yazılım atılmış olabilir
            if len(self.buf) >= 200 and text_score(self.buf) < 0.6:
                self.locked = False
                self.tried = 0
                self.scores = {}
                return self._next()
            return None
        if len(self.buf) < self.MIN and not (len(self.buf) >= 10 and now - self.t0 > 1.5):
            return None
        s = text_score(self.buf[1:])  # ilk bayt yarım yakalanmış olabilir
        self.scores[self.baud] = max(s, self.scores.get(self.baud, 0))
        if s >= 0.95:
            # Yanlış baud'da da tesadüfen "okunur" ama tekdüze baytlar gelebilir
            kinds = len(set(self.buf))
            if kinds >= 3 and (b"\n" in self.buf or b"\r" in self.buf) or kinds >= 8 and len(self.buf) >= 200:
                self.locked = True
                return None
            if len(self.buf) < 200 and now - self.t0 < 4:
                return None
        return self._next()

    def _next(self):
        self.tried += 1
        self.buf = b""
        self.t0 = None
        if self.tried >= 2 * len(self.order):
            best = max(self.scores, key=self.scores.get)
            self.i = self.order.index(best)
            self.binary = True
            return self.baud
        self.i = (self.i + 1) % len(self.order)
        return self.baud
