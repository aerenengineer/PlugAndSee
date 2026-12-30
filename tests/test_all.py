import json
import os
import stat
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agents"))
from plugandsee import chips, elf, net_src, sensors, serial_src, swd_src  # noqa: E402
from plugandsee.core import Hub  # noqa: E402
from plugandsee.manager import Manager  # noqa: E402
from plugandsee.parsing import BAUDS, BaudHunter, LineParser  # noqa: E402
from plugandsee.server import make_server  # noqa: E402

FX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixture")
ELF = os.path.join(FX, "fw.elf")


def until(f, t=8):
    end = time.time() + t
    while time.time() < end:
        r = f()
        if r:
            return r
        time.sleep(0.02)
    raise AssertionError("zaman aşımı")


# --- ayrıştırma -----------------------------------------------------------

@pytest.mark.parametrize("line,want", [
    ("temp=24.5 hum=50", {"temp": 24.5, "hum": 50}),
    ("temp:24.5,hum:50", {"temp": 24.5, "hum": 50}),
    ("Sıcaklık: 24.50 °C, Nem: %48", {"Sıcaklık": 24.5, "Nem": 48}),
    ("Humidity: 50.00%  Temperature: 24.00°C", {"Humidity": 50, "Temperature": 24}),
    ("Distance: 12.5 cm", {"Distance": 12.5}),
    ("Voltage (V): 3.30", {"Voltage": 3.3}),
    ("x:-1.5e-3\ty:.5", {"x": -0.0015, "y": 0.5}),
    ("Role: ON LED=LOW", {"Role": 1, "LED": 0}),
    ("1,2.5,-3", {"ch1": 1, "ch2": 2.5, "ch3": -3}),
    ("512", {"value": 512}),
    ('{"imu":{"ax":0.5},"ok":true,"d":[1,2],"s":"x"}', {"imu.ax": 0.5, "ok": 1, "d[0]": 1, "d[1]": 2}),
])
def test_formats(line, want):
    p = LineParser()
    p.feed(line)
    assert {k: v[0] for k, v in p.feed(line).items()} == want


def test_units_and_header():
    p = LineParser()
    p.feed("T: 24 °C H: 5 %")
    assert p.feed("T: 24 °C H: 5 %") == {"T": (24, "°C"), "H": (5, "%")}
    p = LineParser()
    assert p.feed("zaman,sicaklik,nem") == {}
    assert list(p.feed("1,2,3")) == ["zaman", "sicaklik", "nem"]


@pytest.mark.parametrize("line", [
    "rst:0x1 (POWERON_RESET),boot:0x13 (SPI_FAST_FLASH_BOOT)", "saat 12:30:45", "Time: 12:30:45", "merhaba",
    "{bozuk", "[[[[", "NaN", "a=nan", "MAC: 24:6F:28:AA:BB:CC", "IP: 192.168.1.20"])
def test_noise(line):
    p = LineParser()
    for _ in range(3):
        assert p.feed(line) == {}


def test_single_boot_message_is_not_a_channel():
    p = LineParser()
    assert p.feed("mode: 2") == {}


# --- baud: gerçek UART bit örneklemesi simülasyonu ---------------------------

def uart(data, tx, rx):
    """tx hızında yollanan baytları rx hızında örnekleyen alıcının göreceği baytlar."""
    bits = []
    for b in data:
        bits += [0] + [(b >> i) & 1 for i in range(8)] + [1]
    bits += [1] * 20
    n, out, t = len(bits) / tx, [], 0.0
    at = lambda s: bits[min(int(s * tx), len(bits) - 1)]  # noqa: E731
    step = 1 / rx / 8
    while t < n:
        if at(t) == 0:
            by = sum(at(t + (1.5 + i) / rx) << i for i in range(8))
            out.append(by)
            t += 9.5 / rx
            while t < n and at(t) == 0:
                t += step
        t += step
    return bytes(out)


@pytest.mark.parametrize("real", BAUDS)
def test_baud_found(real):
    h, now, sent = BaudHunter(), 0.0, 0
    msg = "Sicaklik: 24.53 C, Nem: 48.10 %, adc=1023\r\n".encode()
    while not h.locked and now < 60:
        h.feed(uart(msg, real, h.baud), now)
        now += 0.1
    assert h.locked and h.baud == real


def test_baud_rehunt_and_binary():
    h = BaudHunter()
    h.feed(b"deger: 12\r\n" * 10, 0)
    assert h.locked and h.baud == 115200
    assert h.feed(uart(b"deger: 12\r\n" * 60, 9600, 115200), 1) or not h.locked or h.feed(b"\xff\x80" * 200, 2)
    h = BaudHunter()
    rnd = bytes((i * 151 + 90) % 256 | 0x80 for i in range(64))
    for i in range(100):
        h.feed(rnd, i)
    assert h.binary


# --- ELF / chip ------------------------------------------------------------

def test_elf_types():
    fw = elf.Firmware(ELF)
    t = {v.name: v.type for v in fw.vars}
    assert t["sicaklik"] == "f32" and t["motor_rpm"] == "i16" and t["durum"] == "u8" and t["buton"] == "bool"
    assert t["hassas"] == "f64" and t["pid.ic.hata"] == "i32" and t["matris[1][2]"] == "i8"
    assert "yerel (main.c)" in t and "yerel (pid.c)" in t and "pid.bit1" not in t
    assert "surucu_tik" not in fw.defaults(99) and "mesaj" not in fw.defaults(99)


def test_map_same_addresses():
    a = {v.name: v.addr for v in elf.Firmware(ELF).vars}
    m = {v.name: v.addr for v in elf.Firmware(os.path.join(FX, "fw.map")).vars}
    for n in ("sicaklik", "motor_rpm", "sayac"):
        assert a[n] == m[n]


def test_gpio_decode():
    f4 = bytearray(24)
    f4[0:4] = (0xA8000000 | 1 << 10 | 3 << 2).to_bytes(4, "little")
    f4[16:20] = (1 << 5 | 1 << 0).to_bytes(4, "little")
    p = chips.decode_port("F4", "A", bytes(f4))
    assert p[5] == {"n": "PA5", "m": "out", "v": 1} and p[1]["m"] == "an" and p[13]["m"] == "af" and p[0]["v"] == 1
    assert chips.decode_port("F4", "B", bytes(24)) is None
    f1 = (0x44444444).to_bytes(4, "little") + (0x44344444).to_bytes(4, "little") + (1 << 13).to_bytes(4, "little") + bytes(4)
    p = chips.decode_port("F1", "C", f1)
    assert p[13] == {"n": "PC13", "m": "out", "v": 1} and p[0]["m"] == "in"


def test_plan_blocks():
    assert swd_src.plan_blocks([(0x20000001, 1), (0x20000006, 2), (0x20001000, 4)]) == [
        (0x20000000, 8), (0x20001000, 4)]
    b = swd_src.plan_blocks([(0x20000000 + 4 * i, 4) for i in range(600)])
    assert all(n <= 1024 for _, n in b) and sum(n for _, n in b) == 2400


# --- SWD: ELF'in belleğe yüklenmiş hâlini taklit eden çip ---------------------

class FakeChip:
    name, rate = "sahte", 50

    def __init__(self, path=ELF):
        from elftools.elf.elffile import ELFFile
        self.mem = {}
        with open(path, "rb") as f:
            for s in ELFFile(f).iter_segments():
                if s["p_type"] == "PT_LOAD":
                    for base in {s["p_paddr"], s["p_vaddr"]}:
                        for i, b in enumerate(s.data()):
                            self.mem[base + i] = b
        self.put(0xE0042000, (0x10006423).to_bytes(4, "little"))
        self.put(0xE000ED00, (0x410FC241).to_bytes(4, "little"))
        for p in range(3):
            self.put(0x40020000 + 0x400 * p, bytes(24))
        self.put(0x40020000, (0xA8000400).to_bytes(4, "little"))
        self.gone = False
        self.writes = 0

    def put(self, a, bs):
        for i, b in enumerate(bs):
            self.mem[a + i] = b

    def read_many(self, blocks):
        if self.gone:
            raise swd_src.ProbeError("koptu")
        out = []
        for a, n in blocks:
            if a not in self.mem and not 0x20000000 <= a < 0x20010000:
                out.append(None)
            else:
                out.append(bytes(self.mem.get(a + i, 0) for i in range(n)))
        return out

    def close(self):
        pass


def swd(hub, chip, roots):
    return swd_src.SwdSource(hub, {"id": "swd:1", "uid": "1", "title": "ST-Link"}, opener=lambda u: chip, roots=roots)


def test_swd_end_to_end():
    hub, chip = Hub(None), FakeChip()
    s = hub.add(swd(hub, chip, [FX]))
    try:
        until(lambda: s.fw)
        assert s.fw_state == "auto" and s.fw_match is True and s.chip == "STM32F401xB/C"
        s.action("watch", {"name": "pid.ic.hata", "on": True})
        s.action("watch", {"name": "adc[2]", "on": True})
        s.action("pin_watch", {"name": "PA5", "on": True})
        chip.put(0x40020010, (1 << 5).to_bytes(4, "little"))
        v = {}

        def ok():
            for x in s.snapshot(0)["frames"]:
                v.update(x[1])
            return "adc[2]" in v and v.get("PA5") == 1
        until(ok)
        assert v["sicaklik"] == 24.5 and v["motor_rpm"] == -1200 and v["pid.ic.hata"] == -7 and v["adc[2]"] == 300
        assert v["buton"] == 1 and v["durum"] == 1 and abs(v["hassas"] - 3.141592653589793) < 1e-15
        chip.gone = True
        until(lambda: s.status == "unplugged")
        chip.gone = False
        until(lambda: s.status == "live")
        assert "sicaklik" in s.csv().splitlines()[0]
    finally:
        s.stop()


def test_swd_wrong_firmware_flagged():
    hub, chip = Hub(None), FakeChip()
    chip.put(0x08000100, b"\xAA" * 512)
    s = hub.add(swd(hub, chip, [FX]))
    try:
        until(lambda: s.fw_state == "missing")
        assert s.fw is None
        s.action("file", {"path": ELF})
        assert s.fw_match is False
        s.action("file", {"path": os.path.join(FX, "fw.map")})
        assert s.fw_match is None
        s.action("watch", {"name": "sicaklik", "on": True, "type": "f32"})
        until(lambda: any(f[1].get("sicaklik") == 24.5 for f in s.snapshot(0)["frames"]))
    finally:
        s.stop()


FAKE_CLI = r'''#!%s
import re, sys
a = sys.argv[1:]
print("      -----\n       STM32CubeProgrammer v2.17.0\n      -----\n")
if %r == "yok":
    print("Error: No STM32 target found!"); sys.exit(1)
assert "mode=HOTPLUG" in a and not any(x in a for x in ("-w", "-w32", "-e", "-rst", "-hardRst"))
print("ST-LINK SN  : 066FFF\nDevice ID   : 0x423\n")
r = [i for i, x in enumerate(a) if x == "-r32"]
if %r == "tek": r = r[:1]
for i in r:
    ad, n = int(a[i + 1], 16), int(a[i + 2])
    if ad == 0x50000000: print("Error: Data read failed"); continue
    print("Reading 32-bit memory content\n  Size          : %%d Bytes\n  Address:      : 0x%%08X\n" %% (n, ad))
    for o in range(0, n, 16):
        print("0x%%08X : %%s " %% (ad + o, " ".join("%%08X" %% (ad + o + k) for k in range(0, min(16, n - o), 4))))
'''


@pytest.mark.skipif(os.name == "nt", reason="posix betiği")
@pytest.mark.parametrize("mode", ["zincir", "tek"])
def test_cli_backend(tmp_path, mode):
    exe = tmp_path / "cli"
    exe.write_text(FAKE_CLI % (sys.executable, mode, mode))
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    b = swd_src.CliBackend(None, str(exe))
    r = b.read_many([(0x20000000, 24), (0x50000000, 4), (0x40020000, 24)])
    assert r[0][:8] == bytes.fromhex("0000002004000020") and len(r[0]) == 24 and r[1] is None
    assert r[2][20:] == bytes.fromhex("14000240")


@pytest.mark.skipif(os.name == "nt", reason="posix betiği")
def test_cli_no_target(tmp_path):
    exe = tmp_path / "cli"
    exe.write_text(FAKE_CLI % (sys.executable, "yok", "yok"))
    exe.chmod(0o755)
    with pytest.raises(swd_src.ProbeError, match="No STM32"):
        swd_src.CliBackend(None, str(exe))


def test_pyocd_is_opened_safely(monkeypatch):
    helpers = pytest.importorskip("pyocd.core.helpers")
    from pyocd.core.options import BUILTIN_OPTIONS
    got = {}

    def fake(**kw):
        got.update(kw)
        return None
    monkeypatch.setattr(helpers.ConnectHelper, "session_with_chosen_probe", staticmethod(fake))
    with pytest.raises(swd_src.ProbeError):
        swd_src.PyOcdBackend("x")
    o = got["options"]
    assert o["connect_mode"] == "attach" and o["auto_unlock"] is False
    assert set(o) <= {x.name for x in BUILTIN_OPTIONS}


# --- seri uçtan uca ----------------------------------------------------------

@pytest.mark.skipif(os.name == "nt", reason="pty yok")
def test_serial_over_pty():
    import pty
    import tty
    m, sl = pty.openpty()
    tty.setraw(sl)
    hub = Hub(None)
    s = hub.add(serial_src.SerialSource(hub, {"id": "serial:x", "port": os.ttyname(sl), "title": "t",
                                              "detail": "", "native": False}))
    try:
        run = [True]

        def tx():
            n = 0
            while run[0]:
                os.write(m, f"adc: {n} mV, led=ON\r\n".encode())
                n += 1
                time.sleep(0.02)
        threading.Thread(target=tx, daemon=True).start()
        until(lambda: s.status == "live" and len(s.frames) > 5)
        snap = s.snapshot(0)
        assert snap["units"]["adc"] == "mV" and snap["frames"][-1][1]["led"] == 1
        s.action("send", {"text": "merhaba"})
        assert os.read(m, 64) == b"merhaba\n"
        run[0] = False
        until(lambda: s.status == "silent")
        s.action("release", {})
        assert s.status == "released" and not s.running
    finally:
        s.stop()


def test_classify():
    assert serial_src.classify(0x2341, 0x0043) == ("Arduino Uno", False)
    assert serial_src.classify(0x2341, 0x8036)[1] is True
    assert serial_src.classify(0x0483, 0x374B)[1] is False
    assert serial_src.classify(0x0483, 0x5740)[1] is True
    assert serial_src.classify(None, None) is None and serial_src.classify(0x1234, 1) is None


# --- tak/çıkar -----------------------------------------------------------------

def test_hotplug():
    class Dummy(serial_src.SerialSource):
        def run(self):
            self.set_status("live")
            self._stop.wait()
    ports = []
    hub = Hub(None)
    m = Manager(hub, lambda: list(ports), lambda: [], serial_cls=Dummy)
    a = {"id": "serial:A", "port": "A", "title": "Uno", "detail": "", "known": True, "native": False}
    b = {"id": "serial:B", "port": "B", "title": "?", "detail": "", "known": False, "native": False}
    ports[:] = [a, b]
    m.scan()
    assert list(hub.sources) == ["serial:A"] and [x["id"] for x in hub.available] == ["serial:B"]
    s = hub.sources["serial:A"]
    ports[:] = [b]
    m.scan(), m.scan()
    assert s.status == "unplugged"
    ports[:] = [a, b]
    m.scan()
    until(lambda: s.status == "live")
    s.action("release", {})
    m.scan()
    assert s.status == "released"      # kullanıcı bıraktıysa geri kapma
    m.connect("serial:A")
    until(lambda: s.status == "live")
    m.stop()


# --- Raspberry Pi ajanı ----------------------------------------------------------

def test_pi_agent():
    import pi_agent
    threading.Thread(target=pi_agent.main, daemon=True).start()
    time.sleep(0.3)
    assert any(x[1] == 8770 for x in net_src.discover(0.6))
    hub = Hub(None)
    s = hub.add(net_src.NetSource(hub, "127.0.0.1"))
    try:
        until(lambda: s.frames)
        assert "disk_pct" in s.frames[-1][2]
    finally:
        s.stop()


def test_pi_gpio_text():
    import pi_agent
    a = pi_agent.parse_gpio(" 4: ip    pu | hi // GPIO4 = input\n17: op dh pn | lo // GPIO17 = output\n"
                            "14: a4    pn | hi // GPIO14 = TXD1\n 5: no    pu | -- // GPIO5 = none\n")
    assert a == "4:i1,14:f1=TXD1,17:o0"
    b = pi_agent.parse_gpio("GPIO 2: level=1 fsel=4 alt=0 func=SDA1 pull=UP\nGPIO 5: level=0 fsel=1 func=OUTPUT")
    assert b == "2:f1=SDA1,5:o0"


@pytest.mark.skipif(os.name == "nt", reason="fcntl yok")
def test_pi_i2c_scan(monkeypatch, tmp_path):
    import ctypes
    import fcntl

    import pi_agent

    def ioctl(fd, op, arg):
        if op == pi_agent.I2C_SLAVE:
            ioctl.a = arg
            if arg == 0x1A:
                raise OSError(16, "busy")
        elif op == pi_agent.I2C_SMBUS:
            if ioctl.a not in (0x23, 0x68):
                raise OSError(121, "yok")
            assert (arg.rw, arg.size) == ((1, 1) if 0x50 <= ioctl.a < 0x60 else (0, 0))
        else:
            w, r = arg.msgs[0], arg.msgs[1]
            assert w.flags == 0 and r.flags == 1 and w.addr == r.addr == 0x68
            r.buf[0] = 0x68 if w.buf[0] == 0x75 else 0
    monkeypatch.setattr(fcntl, "ioctl", ioctl)
    f = tmp_path / "i2c"
    f.write_text("")
    assert pi_agent.i2c_scan(str(f)) == "1A|23|68:75=68:00=00"
    assert pi_agent.i2c_scan("/yok") is None
    assert ctypes.sizeof(pi_agent._Msg) == 8 + ctypes.sizeof(ctypes.c_void_p)


# --- kart kütüphanesi ---------------------------------------------------------------

class Text(serial_src.TextMixin, net_src.Source):
    def __init__(self):
        super().__init__(Hub(None), "x", "x")
        self.init_text()


def test_board_lines_from_simulated_uno():
    """tests/sim/uno.log: SensorScanner yazılımının simavr'daki gerçek çıktısı."""
    s = Text()
    s.pin_watch = {"A0"}
    with open(os.path.join(os.path.dirname(FX), "sim", "uno.log"), "rb") as f:
        s.ingest(f.read())
    i = s.text_info()
    assert i["board"]["chip"] == "ATMEGA328P" and i["board"]["mode"] == "tara"
    assert [(x["name"], x["sure"], x["pins"]) for x in i["sensors"]] == [
        ("DHT22", True, ["D4"]), ("DS18B20", True, ["D5"]),
        ("BH1750 (light)", False, ["A4", "A5"]), ("MPU6050", True, ["A4", "A5"])]
    v = {}
    for f in s.frames:
        v.update(f[2])
    assert v["DHT22 pin4 temperature_C"] == -5.2 and v["DHT22 pin4 humidity_pct"] == 48.3
    assert v["DS18B20 pin5 temperature_C"] == 23.44 and s.units["A0"] == "mV"


def test_esp32_modes_and_glued_line():
    s = Text()
    s.on_line('x=1 {"_tg":2,"chip":"ESP32","m":"kod","p":"2:o1,4:i1u,5:f0=PWM,21:f1=SDA,34:a1650,99999:x,25:z0"}')
    p = {x["n"]: x for x in s.pins[0]["pins"]}
    assert p["GPIO2"]["m"] == "out" and p["GPIO4"]["pull"] == "u" and p["GPIO5"]["r"] == "PWM"
    assert p["GPIO34"]["mv"] == 1650 and p["GPIO25"]["m"] == "nc" and len(p) == 6
    assert s.lines[-1][3].startswith("x=1")
    s.on_line('{"_tg":2,"i2c":"bozuk|76:D0=58|:::","bus":"21,22"}')
    assert [x["name"] for x in s.text_info()["sensors"]] == ["BMP280"]


def test_same_address_told_apart():
    assert sensors.identify(0x68, {0x75: 0x68}) == ("MPU6050", True)
    assert sensors.identify(0x68, {0x75: 0x00, 0x00: 0x32}) == ("DS3231/DS1307 (clock)", False)
    assert sensors.identify(0x76, {0xD0: 0x60})[0] == "BME280"


# --- sunucu -----------------------------------------------------------------------

def test_server_security():
    hub = Hub(None)
    man = Manager(hub, lambda: [], lambda: [])
    srv = make_server(hub, man, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def req(path, data=None, **h):
        try:
            with op.open(urllib.request.Request(url + path, data, h)) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    assert srv.server_address[0] == "127.0.0.1"
    assert req("/")[0] == 200 and json.loads(req("/api/state?since=0")[1])["sources"] == []
    assert req("/api/state", Host="kotu.example")[0] == 403
    body = json.dumps({"op": "auto", "on": False}).encode()
    assert req("/api/action", body)[0] == 403 and hub.config["auto"] is True
    assert req("/api/action", body, **{"X-PlugAndSee": "1"})[0] == 200 and hub.config["auto"] is False
    import io
    import zipfile
    names = zipfile.ZipFile(io.BytesIO(req("/api/lib")[1])).namelist()
    assert "PlugAndSee/library.properties" in names and "PlugAndSee/src/PlugAndSee.cpp" in names
    assert req("/../core.py")[0] == 404 and req("/api/csv?id=yok")[0] == 400
    srv.shutdown()
