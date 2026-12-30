#!/usr/bin/env python3
"""PlugAndSee agent for Raspberry Pi. Run on the Pi:  python3 pi_agent.py
Single file, nothing to install, read-only. Serves JSON lines on TCP 8770.

PlugAndSee Raspberry Pi ajanı. Pi üzerinde çalıştır:  python3 pi_agent.py

Tek dosyadır, kurulum gerektirmez. CPU sıcaklığı/yükü, RAM, disk, GPIO seviyeleri,
I2C'ye takılı sensörler ve DS18B20 sıcaklıklarını okur; TCP 8770'ten satır satır JSON yayınlar. Gelen veriyi yok sayar, hiçbir şeyi değiştirmez.
Kendi değerlerini eklemek için extra() fonksiyonunu doldur. / Fill in extra() to add your own values.
"""
import ctypes
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time

PORT = 8770
PERIOD = 0.5


def extra():
    """Kendi sensörlerin: return {"distance_cm": 12.3}"""
    return {}


def _read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


_cpu = [0, 0]


def cpu_percent():
    f = [int(x) for x in _read("/proc/stat").split("\n")[0].split()[1:9]]
    if not f:
        return None
    total, idle = sum(f), f[3] + f[4]
    dt, di = total - _cpu[0], idle - _cpu[1]
    _cpu[:] = [total, idle]
    return round(100 * (1 - di / dt), 1) if dt > 0 else None


def system():
    d = {}
    t = _read("/sys/class/thermal/thermal_zone0/temp").strip()
    if t.lstrip("-").isdigit():
        d["cpu_C"] = int(t) / 1000
    c = cpu_percent()
    if c is not None:
        d["cpu_pct"] = c
    m = dict(re.findall(r"^(\w+):\s+(\d+)", _read("/proc/meminfo"), re.M))
    if "MemTotal" in m and "MemAvailable" in m:
        d["ram_pct"] = round(100 * (1 - int(m["MemAvailable"]) / int(m["MemTotal"])), 1)
    u = shutil.disk_usage("/")
    d["disk_pct"] = round(100 * u.used / u.total, 1)
    return d


GPIO_CMD = next((c for c in ("pinctrl", "raspi-gpio") if shutil.which(c)), None)


def parse_gpio(text):
    """pinctrl ve raspi-gpio çıktısı -> "4:i1,17:o0,14:f1=TXD1" (40 pinli başlıktaki GPIO0-27)"""
    pins = {}
    for ln in text.splitlines():
        m = re.match(r"\s*(\d+):\s+(\w+)\b.*?\|\s*(hi|lo)\b(?:.*=\s*(\w+))?", ln)             # pinctrl
        if m:
            n, f, v, r = int(m[1]), {"ip": "i", "op": "o", "no": "z"}.get(m[2], "f"), int(m[3] == "hi"), m[4]
        else:
            m = re.match(r"\s*GPIO (\d+): level=(\d).*?func=(\w+)", ln)                          # raspi-gpio
            if not m:
                continue
            n, f, v, r = int(m[1]), {"INPUT": "i", "OUTPUT": "o"}.get(m[3], "f"), int(m[2]), m[3]
        pins[n] = "%d:%s%d%s" % (n, f, v, "=" + r[:10] if f == "f" and r else "")
    return ",".join(pins[n] for n in sorted(pins) if n < 28)


def gpio():
    if not GPIO_CMD:
        return ""
    try:
        out = subprocess.run([GPIO_CMD, "get"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=2).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return parse_gpio(out.decode("utf-8", "replace"))


# --- I2C: yalnızca kimlik register'ları okunur ---------------------------------

KIMLIK = [(0x18, 0x19, 0x0F, 1), (0x1C, 0x1E, 0x0F, 1), (0x1D, 0x1D, 0x00, 1), (0x1E, 0x1E, 0x0A, 1),
          (0x28, 0x29, 0x00, 1), (0x29, 0x29, 0x92, 1), (0x29, 0x29, 0xC0, 1),
          (0x40, 0x47, 0xFF, 2), (0x53, 0x53, 0x00, 1), (0x57, 0x57, 0xFF, 1), (0x5A, 0x5B, 0x20, 1),
          (0x68, 0x69, 0x75, 1), (0x68, 0x69, 0x00, 1), (0x6A, 0x6B, 0x0F, 1), (0x76, 0x77, 0xD0, 1),
          (0x76, 0x77, 0x00, 1)]


class _Msg(ctypes.Structure):
    _fields_ = [("addr", ctypes.c_uint16), ("flags", ctypes.c_uint16), ("len", ctypes.c_uint16),
                ("buf", ctypes.POINTER(ctypes.c_uint8))]


class _Rdwr(ctypes.Structure):
    _fields_ = [("msgs", ctypes.POINTER(_Msg)), ("nmsgs", ctypes.c_uint32)]


class _Smbus(ctypes.Structure):
    _fields_ = [("rw", ctypes.c_uint8), ("cmd", ctypes.c_uint8), ("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


I2C_SLAVE, I2C_RDWR, I2C_SMBUS = 0x0703, 0x0707, 0x0720


def i2c_scan(dev="/dev/i2c-1"):
    """"68:75=68|3C" biçiminde; I2C kapalıysa ya da izin yoksa None"""
    try:
        import fcntl
        fd = os.open(dev, os.O_RDWR)
    except (ImportError, OSError):
        return None
    out = []
    try:
        for a in range(0x08, 0x78):
            try:
                fcntl.ioctl(fd, I2C_SLAVE, a)
            except OSError:
                out.append("%02X" % a)      # çekirdek sürücüsü kullanıyor: takılı, ama dokunma
                continue
            # i2cdetect ile aynı yoklama: EEPROM bölgesinde okuma, diğerlerinde boş yazma
            oku = 0x30 <= a <= 0x37 or 0x50 <= a <= 0x5F
            veri = (ctypes.c_uint8 * 34)()
            q = _Smbus(1 if oku else 0, 0, 1 if oku else 0, ctypes.cast(veri, ctypes.c_void_p) if oku else None)
            try:
                fcntl.ioctl(fd, I2C_SMBUS, q)
            except OSError:
                continue
            t = "%02X" % a
            for lo, hi, reg, n in KIMLIK:
                if lo <= a <= hi:
                    w, r = (ctypes.c_uint8 * 1)(reg), (ctypes.c_uint8 * n)()
                    ms = (_Msg * 2)(_Msg(a, 0, 1, w), _Msg(a, 1, n, r))
                    try:
                        fcntl.ioctl(fd, I2C_RDWR, _Rdwr(ms, 2))
                        t += ":%02X=%s" % (reg, bytes(r).hex().upper())
                    except OSError:
                        pass
            out.append(t)
    finally:
        os.close(fd)
    return "|".join(out)


def w1_temps():
    """Raspberry Pi 1-Wire sürücüsü açıksa DS18B20 değerleri"""
    d = {}
    for p in glob.glob("/sys/bus/w1/devices/28-*/temperature")[:8]:
        t = _read(p).strip()
        if t.lstrip("-").isdigit():
            d["DS18B20 %s temperature_C" % p.split("/")[-2][-4:]] = int(t) / 1000
    return d


VC = shutil.which("vcgencmd")


def besleme():
    """Yalnızca Pi 5 kendi 5V girişini ölçebilir (mV)"""
    if not VC:
        return None
    try:
        o = subprocess.run([VC, "pmic_read_adc", "EXT5V_V"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=2).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"=\s*([\d.]+)V", o)
    return int(float(m[1]) * 1000) if m else None


clients, lock = [], threading.Lock()


def sampler():
    son, w1 = 0, {}
    while True:
        with lock:
            active = bool(clients)
        if active:
            d = system()
            try:
                d.update(extra())
            except Exception as e:
                print("extra() error:", e)
            lines = [d]
            p = gpio()
            if p:
                x = {"_tg": 2, "chip": "RASPBERRY PI", "m": "kod", "p": p}
                v = besleme()
                if v:
                    x["v5"] = str(v)
                lines.append(x)
            if time.time() - son > 5:
                son = time.time()
                w1 = w1_temps()
                b = i2c_scan()
                if b is not None:
                    lines.append({"_tg": 2, "chip": "RASPBERRY PI", "i2c": b, "bus": "2,3"})
                if w1:
                    lines.append({"_tg": 2, "chip": "RASPBERRY PI", "w": "|".join("w1=40" for _ in w1)})
            d.update(w1)
            msg = "".join(json.dumps(x) + "\n" for x in lines).encode()
            with lock:
                for c in clients[:]:
                    try:
                        c.sendall(msg)
                    except OSError:
                        clients.remove(c)
                        c.close()
        time.sleep(PERIOD)


def beacon():
    """Paneldeki 'Ağda ara' düğmesine cevap verir."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("", PORT))
    while True:
        data, addr = s.recvfrom(64)
        if data == b"PLUGANDSEE?":
            s.sendto(("PLUGANDSEE!|%d|%s" % (PORT, socket.gethostname())).encode(), addr)


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("", PORT))
    srv.listen(8)
    for f in (sampler, beacon):
        threading.Thread(target=f, daemon=True).start()
    print("PlugAndSee agent ready: %s.local:%d" % (socket.gethostname(), PORT))
    while True:
        c, _ = srv.accept()
        c.settimeout(2)
        with lock:
            clients.append(c)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
