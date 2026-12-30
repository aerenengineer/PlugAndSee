"""USB seri kartlar: tanıma, otomatik baud, metin okuma."""
import json
import re
import threading
import time

import serial
from serial.tools import list_ports

from . import sensors
from .core import Source
from .parsing import BaudHunter, LineParser

# Üzerinde ayrı USB-seri çevirici olan Arduino'lar; diğer Arduino PID'leri doğal USB'dir
_ARDUINO_BRIDGE = {0x0001, 0x0010, 0x003F, 0x0042, 0x0043, 0x0044, 0x0243}
_NAMES = {
    (0x2341, 0x0043): "Arduino Uno", (0x2341, 0x0001): "Arduino Uno", (0x2A03, 0x0043): "Arduino Uno",
    (0x2341, 0x0010): "Arduino Mega", (0x2341, 0x0042): "Arduino Mega", (0x2341, 0x8036): "Arduino Leonardo",
    (0x2341, 0x8037): "Arduino Micro", (0x2341, 0x1002): "Arduino Uno R4 WiFi",
    (0x2341, 0x0069): "Arduino Uno R4 Minima", (0x2E8A, 0x000C): "Raspberry Pi Debug Probe (UART)",
    (0x2E8A, 0x0005): "Raspberry Pi Pico (MicroPython)", (0x2E8A, 0x000A): "Raspberry Pi Pico",
    (0x303A, 0x1001): "ESP32 (USB)", (0x0483, 0x5740): "STM32 (USB CDC)",
}


def classify(vid, pid):
    """(ad, doğal USB mi) ya da tanınmıyorsa None."""
    if vid is None:
        return None
    name = _NAMES.get((vid, pid))
    if vid in (0x2341, 0x2A03):
        return name or "Arduino", pid not in _ARDUINO_BRIDGE
    if vid == 0x0483:
        if 0x3740 <= (pid or 0) <= 0x375F:
            return "ST-Link UART (Nucleo/Discovery)", False
        return name or "STM32 (USB)", True
    table = {0x303A: ("ESP32 (USB)", True), 0x2E8A: ("Raspberry Pi Pico", True),
             0x1A86: ("Arduino / ESP (CH340)", False), 0x10C4: ("ESP32 / CP210x", False),
             0x0403: ("USB-seri (FTDI)", False), 0x067B: ("USB-seri (Prolific)", False),
             0x239A: ("Adafruit", True), 0x16C0: ("Teensy", True), 0x2886: ("Seeed", True)}
    if vid in table:
        d, native = table[vid]
        return name or d, native
    return None


def ports():
    """[{id, port, title, detail, known, native}]"""
    out = []
    for p in list_ports.comports():
        c = classify(p.vid, p.pid)
        ident = f"{p.vid:04X}:{p.pid:04X}" if p.vid is not None else ""
        out.append({"id": "serial:" + p.device, "port": p.device,
                    "title": c[0] if c else (p.description or p.device),
                    "detail": " · ".join(x for x in (p.device, ident) if x),
                    "known": bool(c), "native": c[1] if c else False})
    return out


class TextMixin:
    """Metin akışını satırlara böler, kanal ve pinleri çıkarır."""

    def init_text(self, skip_first=False):
        self.parser = LineParser()
        self._tail = b""
        self.board = None
        self.found = {}
        self.i2c_stuck = self.scanned = False
        self.pins = None
        self._skip = skip_first      # akışın ortasından girince ilk satır yarımdır

    def ingest(self, data):
        self._tail += data
        parts = re.split(rb"\r\n|\n|\r", self._tail)
        self._tail = parts.pop()
        if len(self._tail) > 4096:
            parts.append(self._tail)
            self._tail = b""
        if self._skip and parts:
            parts.pop(0)
            self._skip = False
        for raw in parts:
            if not raw.strip(b"\0 \t"):
                continue
            line = raw.decode("utf-8", "replace").replace("\0", "")
            self.on_line(line)

    def on_line(self, line):
        i = line.find('{"_tg"')
        if i > 0:                    # kullanıcının satır sonu koymadan yazdığı metne yapışmış olabilir
            self.on_line(line[:i])
            line = line[i:]
        if i >= 0 and self._tg(line):
            self.last_rx = time.time()
            return
        try:
            vals = self.parser.feed(line)
        except (ValueError, KeyError, OverflowError):
            vals = {}
        self.log(line)
        self.push(vals)
        self.last_rx = time.time()

    def _tg(self, line):
        """PlugAndSee kart kütüphanesinin satırı: pinler, sensörler, besleme."""
        try:
            d = json.loads(line)
        except ValueError:
            return False
        chip = str(d.get("chip") or (self.board or {}).get("chip") or "")[:16]
        if isinstance(d.get("p"), str):
            v5 = str(d.get("v5", ""))
            self.board = {"chip": chip, "mode": "tara" if d.get("m") == "tara" else "kod",
                          "v5": int(v5) if v5.isdigit() else None}
            pins = sensors.decode_pins(chip, d["p"])
            if pins:
                self.set_pins([{"g": chip, "pins": pins}])
        if isinstance(d.get("i2c"), str):
            self.found["i2c"] = sensors.decode_i2c(chip, d["i2c"], str(d.get("bus", "")))
            self.i2c_stuck = bool(d.get("stuck"))
        if isinstance(d.get("w"), str):
            self.found["w"] = sensors.decode_wire(chip, d["w"])
            self.scanned = True
        return True

    def text_info(self):
        return {"board": self.board, "sensors": self.found.get("w", []) + self.found.get("i2c", []),
                "i2c_stuck": self.i2c_stuck, "scanned": self.scanned}


class SerialSource(TextMixin, Source):
    kind = "serial"

    def __init__(self, hub, info, opener=None):
        super().__init__(hub, info["id"], info["title"], info["detail"])
        self.port = info["port"]
        self.native = info["native"]
        self.opener = opener or self._open
        self.fixed_baud = None
        self.hunter = BaudHunter()
        self.ser = None
        self.io = threading.Lock()
        self.init_text()

    def _open(self, baud):
        s = serial.Serial()
        s.port, s.baudrate, s.timeout, s.write_timeout = self.port, baud, 0.1, 1
        # Çeviricili kartlarda DTR/RTS reset hattıdır: bırak ki kart çalışmaya devam etsin.
        # Doğal USB'li kartlar ise DTR gelmeden veri göndermez.
        s.dtr = self.native
        s.rts = False
        s.open()
        return s

    @property
    def baud(self):
        return self.fixed_baud or self.hunter.baud

    def run(self):
        self.init_text(skip_first=True)
        try:
            self.ser = self.opener(self.baud)
        except (serial.SerialException, OSError) as e:
            busy = any(x in str(e) for x in ("Access", "denied", "Erişim", "busy", "PermissionError"))
            linux_perm = "Errno 13" in str(e) and "/dev/" in str(e)
            self.set_status("perm" if linux_perm else "busy" if busy else "error", str(e)[:200])
            return
        opened = time.time()
        pend = b""
        self.last_rx = 0
        try:
            while not self._stop.is_set():
                data = self.ser.read(self.ser.in_waiting or 1)
                now = time.time()
                if data:
                    if self.native or self.fixed_baud:
                        self.ingest(data)
                        self.set_status("live")
                        continue
                    pend += data
                    new = self.hunter.feed(data, now)
                    if new:
                        self.ser.baudrate = new
                        self.ser.reset_input_buffer()
                        self.init_text(skip_first=True)
                        pend = b""
                    elif self.hunter.binary:
                        self.set_status("binary")
                        pend = b""
                    elif self.hunter.locked:
                        self.ingest(pend)
                        self.set_status("live")
                        pend = b""
                    else:
                        self.set_status("baud")
                elif now - max(self.last_rx, opened) > 4 and self.status not in ("binary", "baud"):
                    self.set_status("silent")
        except (serial.SerialException, OSError, TypeError) as e:
            self.set_status("unplugged", str(e)[:200])
        finally:
            try:
                self.ser.close()
            except Exception:
                pass
            self.ser = None

    def on_line(self, line):
        m = re.search(r"ESP-ROM:(esp32\w*)", line)
        if m or re.search(r"^ets [A-Z][a-z]{2} ", line):
            self.title = m[1].upper().replace("ESP32", "ESP32-").rstrip("-") if m else (
                "ESP8266" if "2013" in line else "ESP32")
        super().on_line(line)

    def info(self):
        return {"baud": None if self.native else self.baud, "baud_auto": self.fixed_baud is None,
                "native": self.native, **self.text_info()}

    def action(self, op, a):
        if op == "send":
            s = self.ser
            if not s:
                raise ValueError("port is not open")
            text = str(a.get("text", ""))[:1000]
            with self.io:
                s.write((text + {"lf": "\n", "crlf": "\r\n", "none": ""}[a.get("eol", "lf")]).encode())
            self.log(text, "tx")
        elif op == "baud":
            b = a.get("baud")
            self.fixed_baud = int(b) if b else None
            if self.fixed_baud and not 300 <= self.fixed_baud <= 4000000:
                self.fixed_baud = None
                raise ValueError("invalid baud rate")
            self.hunter = BaudHunter()
            self.stop()
            self.start()
        elif op == "scan":
            if not self.ser or not self.board or self.board["mode"] != "tara":
                raise ValueError("the board is not running the SensorScanner sketch")
            with self.io:
                self.ser.write(b"S")
        elif op == "reset":
            self._reset()
        else:
            super().action(op, a)

    def _reset(self):
        s = self.ser
        if not s or self.native:
            raise ValueError("this board cannot be reset from here")
        with self.io:
            s.dtr = False            # ESP32/ESP8266: RTS -> EN
            s.rts = True
            time.sleep(0.1)
            s.rts = False
            if not self.title.startswith("ESP"):
                time.sleep(0.25)
                s.dtr = True         # Arduino: DTR kenarı -> RESET
                time.sleep(0.1)
                s.dtr = False
        self.log("— reset —", "sys")
