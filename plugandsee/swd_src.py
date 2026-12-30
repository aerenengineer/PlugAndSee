"""ST-Link (SWD) üzerinden çalışan STM32'yi durdurmadan okuma. Karta hiçbir şey yazılmaz."""
import glob
import os
import re
import shutil
import subprocess
import threading
import time

from . import chips, elf
from .core import Source

PROBE_LOCK = threading.RLock()      # aynı probe'a tek anda tek erişim


class ProbeError(Exception):
    """Bağlantı düzeyinde hata: yeniden bağlanmak gerekir."""


# --- arka uçlar --------------------------------------------------------------

class PyOcdBackend:
    """Kalıcı bağlantı; saniyede onlarca-yüzlerce okuma."""
    name = "pyOCD"
    rate = 20

    def __init__(self, uid=None):
        import logging
        logging.getLogger("pyocd").setLevel(logging.CRITICAL)
        from pyocd.core import exceptions
        from pyocd.core.helpers import ConnectHelper
        self.exc = exceptions
        self.session = ConnectHelper.session_with_chosen_probe(
            unique_id=uid, blocking=False, return_first=True, auto_open=False,
            options={"target_override": "cortex_m", "connect_mode": "attach", "frequency": 1800000,
                     "auto_unlock": False,          # kilitli çipi ASLA silme
                     "no_config": True, "cache.enable_memory": False})
        if self.session is None:
            raise ProbeError("no probe found")
        try:
            self.session.open()
            self.target = self.session.target
        except Exception as e:
            self.close()
            raise ProbeError(str(e) or type(e).__name__)

    def read_many(self, blocks):
        out = []
        for addr, size in blocks:
            try:
                ws = self.target.read_memory_block32(addr, size // 4)
                out.append(b"".join(int(w).to_bytes(4, "little") for w in ws))
            except self.exc.TransferFaultError:
                out.append(None)
            except Exception as e:
                raise ProbeError(str(e) or type(e).__name__)
        return out

    def close(self):
        try:
            self.session.close()
        except Exception:
            pass


class CliBackend:
    """STM32CubeProgrammer CLI: her çağrıda yeniden bağlanır (~1 Hz)."""
    name = "STM32CubeProgrammer"
    rate = 1

    def __init__(self, uid=None, exe=None):
        self.exe = exe or find_cli()
        if not self.exe:
            raise ProbeError("STM32CubeProgrammer not found")
        self.uid = uid
        self.chain = True          # tek çağrıda birden çok -r32
        if self.read_many([(0xE000ED00, 4)])[0] is None:
            raise ProbeError("the chip did not answer")

    def _call(self, blocks):
        cmd = [self.exe, "-c", "port=SWD", "mode=HOTPLUG", "freq=480"]
        if self.uid:
            cmd.append("sn=" + self.uid)
        for a, n in blocks:
            cmd += ["-r32", hex(a), str(n)]
        out = run_cli(cmd)
        if "0x" not in out or re.search(r"No STM32 target|No debug probe|No ST-?LINK|ST-?LINK error|"
                                        r"DEV_CONNECT_ERR|DEV_USB_COMM_ERR", out, re.I):
            err = next((ln.strip() for ln in out.splitlines() if "error" in ln.lower()), "could not connect")
            raise ProbeError(re.sub(r"\x1b\[[0-9;]*m", "", err))
        return parse_cli(out)

    def read_many(self, blocks):
        if not blocks:
            return []
        mem = self._call(blocks if self.chain else blocks[:1])
        out = [_pick(mem, a, n) for a, n in blocks]
        if len(blocks) > 1 and (not self.chain or None in out):
            for i, b in enumerate(blocks):
                if out[i] is None:
                    out[i] = _pick(self._call([b]), *b)
                    if out[i] is not None:
                        self.chain = False     # bu sürüm zincirlemeyi desteklemiyor
        return out

    def close(self):
        pass


def _pick(mem, addr, size):
    try:
        return b"".join(mem[a] for a in range(addr, addr + size, 4))
    except KeyError:
        return None


def parse_cli(text):
    """`0x20000000 : 00000001 0000ABCD` satırları -> {adres: 4 bayt (little-endian)}"""
    mem = {}
    for m in re.finditer(r"^\s*0x([0-9A-Fa-f]{8})\s*:((?:\s+[0-9A-Fa-f]{8})+)\s*$", text, re.M):
        a = int(m[1], 16)
        for i, w in enumerate(m[2].split()):
            mem[a + 4 * i] = int(w, 16).to_bytes(4, "little")
    return mem


def run_cli(cmd, timeout=15):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,
                           creationflags=flags, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ProbeError(str(e))
    return r.stdout.decode("utf-8", "replace")


_cli = [False, None]


def find_cli():
    if _cli[0]:
        return _cli[1]
    c = [os.environ.get("STM32_PROGRAMMER_CLI", "")]
    for n in ("STM32_Programmer_CLI", "STM32_Programmer_CLI.exe"):
        c.append(shutil.which(n) or "")
    sub = "STMicroelectronics/STM32Cube/STM32CubeProgrammer/bin/STM32_Programmer_CLI"
    for env in ("ProgramFiles", "ProgramFiles(x86)"):
        if os.environ.get(env):
            c.append(os.path.join(os.environ[env], sub + ".exe"))
    c.append(os.path.join(os.path.expanduser("~"), sub))
    c.append("/Applications/STMicroelectronics/STM32Cube/STM32CubeProgrammer/STM32CubeProgrammer.app"
             "/Contents/MacOs/bin/STM32_Programmer_CLI")
    ide = "/plugins/com.st.stm32cube.ide.mcu.externaltools.cubeprogrammer.*/tools/bin/STM32_Programmer_CLI*"
    for root in ("C:/ST/STM32CubeIDE_*/STM32CubeIDE", "/opt/st/stm32cubeide_*"):
        c += sorted(glob.glob(root + ide), reverse=True)
    _cli[1] = next((p for p in c if p and os.path.isfile(p)), None)
    _cli[0] = True
    return _cli[1]


_last_cli = [0.0, []]


def probes():
    """Takılı debug probe'lar: [{id, uid, title, via}]"""
    out = []
    with PROBE_LOCK:
        try:
            import logging
            logging.getLogger("pyocd").setLevel(logging.CRITICAL)
            from pyocd.core.helpers import ConnectHelper
            for p in ConnectHelper.get_all_connected_probes(blocking=False, print_wait_message=False):
                out.append({"id": "swd:" + p.unique_id, "uid": p.unique_id,
                            "title": p.product_name or "ST-Link", "via": "pyocd"})
        except Exception:
            pass
        if not out and find_cli():
            if time.time() - _last_cli[0] > 6:
                try:
                    txt = run_cli([find_cli(), "-l", "st-link"])
                except ProbeError:
                    txt = ""
                sns = re.findall(r"ST-LINK SN\s*:\s*(\w+)", txt)
                _last_cli[:] = [time.time(), [{"id": "swd:" + s, "uid": s, "title": "ST-Link", "via": "cli"}
                                              for s in sns]]
            out = _last_cli[1]
    return out


def open_backend(uid):
    errs = []
    for cls in (PyOcdBackend, CliBackend):
        if cls is CliBackend and not find_cli():
            continue
        try:
            return cls(uid)
        except ImportError:
            continue
        except ProbeError as e:
            errs.append(f"{cls.name}: {e}")
    raise ProbeError(" | ".join(errs) or "no ST-Link driver found")


def plan_blocks(items, gap=64, limit=1024):
    """[(adres, bayt)] -> 4'e hizalı, komşuları birleştirilmiş bloklar."""
    out = []
    for a, n in sorted(set(items)):
        s, e = a & ~3, (a + n + 3) & ~3
        if out and s - out[-1][1] <= gap and max(e, out[-1][1]) - out[-1][0] <= limit:
            out[-1][1] = max(e, out[-1][1])
        else:
            out.append([s, e])
    return [(s, e - s) for s, e in out]


# --- kaynak -------------------------------------------------------------------

class SwdSource(Source):
    kind = "swd"

    def __init__(self, hub, info, opener=None, roots=None):
        super().__init__(hub, info["id"], info["title"], "SWD")
        self.uid = info["uid"]
        self.opener = opener or open_backend
        self.roots = roots
        self.fw = None
        self.fw_match = None         # True / False / None (doğrulanamadı)
        self.fw_state = "none"       # none, searching, auto, manual, missing
        self.manual_path = None
        self.watch = []              # [ad]
        self.chip = None
        self.family = None
        self.rate = None
        self.actual = 0.0
        self.be = None
        self._ports = None
        self._gen = 0

    # -- bağlanma
    def run(self):
        with PROBE_LOCK:
            try:
                be = self.opener(self.uid)
            except ProbeError as e:
                self.set_status("error", str(e)[:300])
                return
        self.be = be
        try:
            self._identify()
            self.set_status("live")
            if self.manual_path:
                self._load(self.manual_path, "manual")
            else:
                threading.Thread(target=self._search, daemon=True).start()
            self._loop()
        except ProbeError as e:
            self.set_status("unplugged", str(e)[:300])
        finally:
            with PROBE_LOCK:
                be.close()
            self.be = None

    def _read(self, blocks):
        with PROBE_LOCK:
            if not self.be:
                raise ProbeError("connection closed")
            return self.be.read_many(blocks)

    def _identify(self):
        self.chip = self.family = None
        self._ports = None
        for a in chips.IDCODE_ADDRS:
            d = self._read([(a, 4)])[0]
            hit = chips.identify(int.from_bytes(d, "little")) if d else None
            if hit:
                self.chip, self.family = hit
                break
        self.detail = f"SWD · {self.be.name}"
        if self.chip:
            self.title = self.chip

    # -- firmware eşleştirme
    def _matches(self, samples):
        if not samples:
            return None
        got = self._read([(a, len(d)) for a, d in samples])
        if any(g is None for g in got):
            return None               # okuma koruması (RDP) olabilir
        return all(g == s[1] for g, s in zip(got, samples))

    def _search(self):
        """Bilgisayardaki .elf'ler arasından çipteki yazılımla birebir aynı olanı bulur."""
        self.fw_state = "searching"
        try:
            head = self._read([(0x08000000, 32)])[0]
            for p in elf.find_elfs(self.roots or elf.default_roots()):
                if self._stop.is_set() or self.manual_path:
                    return
                try:
                    sm = elf.quick_samples(p)
                except Exception:
                    continue
                if not sm or (sm[0][0] == 0x08000000 and head is not None and sm[0][1] != head):
                    continue
                if self._matches(sm):
                    self._load(p, "auto")
                    return
            self.fw_state = "missing"
        except ProbeError:
            self.fw_state = "none"

    def _load(self, path, state):
        try:
            fw = elf.Firmware(path)
        except Exception as e:
            self.log(f"{os.path.basename(path)}: {e}", "sys")
            if state == "manual":
                self.manual_path = None
                self.fw_state = "none"
            return str(e)
        self.fw_match = self._matches(fw.samples) if self.be else None
        self.fw = fw
        saved = self.hub.config["watch"].get(path)
        names = [n for n in saved if n in fw.by_name] if isinstance(saved, list) else []
        if not names:
            names = [n for n in self.watch if n in fw.by_name] or (
                fw.defaults() if not path.lower().endswith(".map") else [])
        self.watch = names
        self.fw_state = state
        self.log(f"{os.path.basename(path)}: {len(fw.vars)} variables", "sys")
        return None

    # -- okuma döngüsü
    def _loop(self):
        slow = self.be.rate <= 2
        next_pins = next_fw = 0.0
        n, t0 = 0, time.monotonic()
        dead = 0
        while not self._stop.is_set():
            start = time.monotonic()
            vs = []
            fw = self.fw
            if fw:
                vs = [fw.by_name[x] for x in list(self.watch) if x in fw.by_name]
            blocks = plan_blocks([(v.addr, v.size) for v in vs])
            ports = []
            if self.family and start >= next_pins:
                ports = self._port_list(slow)
                next_pins = start + (0 if slow else 0.1)
            pb = [(a, s) for _, a, s in ports]
            ping = [] if blocks or pb else [(0xE000ED00, 4)]
            t = time.time()
            data = self._read(blocks + pb + ping)
            if all(d is None for d in data):
                dead += 1
                if dead >= 5:
                    raise ProbeError("the chip stopped answering")
            else:
                dead = 0
                self.last_rx = t
            vals = {}
            for (a, s), d in zip(blocks, data):
                if d is None:
                    continue
                for v in vs:
                    if a <= v.addr and v.addr + v.size <= a + s:
                        x = elf.decode(v.type, d[v.addr - a:])
                        if x is not None:
                            vals[v.name] = (x, "")
            self.push(vals, t)
            if ports:
                self._pins_in(ports, data[len(blocks):], t)
            n += 1
            now = time.monotonic()
            if now - t0 >= 2:
                self.actual, n, t0 = n / (now - t0), 0, now
            if now >= next_fw:
                next_fw = now + 2
                self._check_rebuilt()
            period = 1.0 / (self.rate or self.be.rate)
            self._stop.wait(max(0.0 if not slow else 0.05, period - (time.monotonic() - start)))

    def _port_list(self, slow):
        if self._ports is None:
            cand = chips.port_blocks(self.family, "ABC" if slow else chips.PORTS)
            got = self._read([(a, s) for _, a, s in cand])
            self._ports = [c for c, g in zip(cand, got) if g is not None]
        return self._ports

    def _pins_in(self, ports, data, t):
        groups = []
        for (p, _, _), d in zip(ports, data):
            pins = chips.decode_port(self.family, p, d) if d else None
            if pins:
                groups.append({"g": "GPIO" + p, "pins": pins})
        self.set_pins(groups, t)

    def _check_rebuilt(self):
        """Proje yeniden derlendiyse adresler kaymış olabilir."""
        fw = self.fw
        if not fw:
            return
        try:
            m = os.path.getmtime(fw.path)
        except OSError:
            return
        if m != fw.mtime and time.time() - m > 1:
            err = self._load(fw.path, self.fw_state)
            if err:
                fw.mtime = m
        elif self.fw_match is False and fw.samples:
            self.fw_match = self._matches(fw.samples)

    # -- arayüz
    def info(self):
        fw = self.fw
        return {"backend": self.be.name if self.be else None, "rate": self.rate or (self.be.rate if self.be else None),
                "max_rate": 1 if self.be and self.be.rate <= 2 else 100, "actual": round(self.actual, 1),
                "chip": self.chip, "watch": list(self.watch), "fw_state": self.fw_state,
                "fw": {"name": os.path.basename(fw.path), "path": fw.path, "count": len(fw.vars),
                       "match": self.fw_match} if fw else None}

    def variables(self, q, limit=200):
        if not self.fw:
            return []
        words = q.lower().split()
        on = set(self.watch)
        hits = [v for v in self.fw.vars if all(w in v.name.lower() for w in words)]
        if not words:
            own = set(self.fw.defaults(10 ** 6))
            hits.sort(key=lambda v: (v.name not in on, v.name not in own))
        return [{"name": v.name, "type": v.type, "addr": hex(v.addr), "typed": v.typed,
                 "src": os.path.basename(v.src.replace("\\", "/")), "on": v.name in on} for v in hits[:limit]]

    def use_file(self, path):
        path = os.path.abspath(os.path.expanduser(path.strip().strip('"')))
        if not os.path.isfile(path) or not path.lower().endswith((".elf", ".map", ".axf", ".out")):
            raise ValueError(".elf or .map file not found")
        self.manual_path = path
        err = self._load(path, "manual")
        if err:
            raise ValueError(err)

    def action(self, op, a):
        if op == "watch":
            n = a["name"]
            if not self.fw or n not in self.fw.by_name:
                raise ValueError("no such variable")
            typ = a.get("type")
            if typ:
                v = self.fw.by_name[n]
                if elf.SIZE.get(typ) != v.size:
                    raise ValueError("type size does not match")
                nv = v._replace(type=typ)
                self.fw.by_name[n] = nv
                self.fw.vars[self.fw.vars.index(v)] = nv
            w = [x for x in self.watch if x != n]
            if a.get("on"):
                if len(w) >= 64:
                    raise ValueError("64 variables at most")
                w.append(n)
            self.watch = w
            self.hub.config["watch"][self.fw.path] = w
            self.hub.save()
        elif op == "file":
            self.use_file(a["path"])
        elif op == "rate":
            self.rate = min(100.0, max(0.2, float(a["rate"])))
        elif op == "search":
            self.manual_path = None
            if self.be:
                threading.Thread(target=self._search, daemon=True).start()
        else:
            super().action(op, a)

