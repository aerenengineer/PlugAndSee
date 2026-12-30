"""Takılan/çıkarılan kartları izler, tanınanlara kendiliğinden bağlanır."""
import threading
import time

from . import net_src, serial_src, swd_src


class Manager:
    def __init__(self, hub, list_ports=serial_src.ports, list_probes=swd_src.probes,
                 serial_cls=serial_src.SerialSource, swd_cls=swd_src.SwdSource):
        self.hub = hub
        self.list_ports, self.list_probes = list_ports, list_probes
        self.serial_cls, self.swd_cls = serial_cls, swd_cls
        self.found_net = {}
        self.absent = {}
        self.probe_cache = []
        self._stop = threading.Event()
        self._wake = threading.Event()

    def start(self):
        for addr in list(self.hub.config["net"])[:16]:
            try:
                self.hub.add(net_src.NetSource(self.hub, str(addr)))
            except ValueError:
                pass
        threading.Thread(target=self._loop, daemon=True).start()
        threading.Thread(target=self.scan_net, daemon=True).start()

    def _loop(self):
        while not self._stop.is_set():
            try:
                self.scan()
            except Exception as e:
                self.hub.notes["scan"] = str(e)[:200]
            self._wake.wait(1.5)
            self._wake.clear()

    def scan(self):
        hub = self.hub
        avail = []
        # -- seri portlar
        seen = set()
        for info in self.list_ports():
            seen.add(info["id"])
            src = hub.sources.get(info["id"])
            if src:
                self._back(src)
            elif info["known"] and hub.config["auto"]:
                hub.add(self.serial_cls(hub, info))
            else:
                avail.append({"id": info["id"], "title": info["title"], "detail": info["detail"],
                              "known": info["known"], "kind": "serial"})
        # -- debug probe'lar (açık oturum varken USB'yi yeniden taramak onu bozabilir)
        # ve "bırakılmış" probe'u başka bir program (CubeIDE) kullanıyor olabilir.
        busy = any(s.kind == "swd" and (getattr(s, "be", None) or s.status == "released")
                   for s in hub.sources.values())
        if not busy:
            self.probe_cache = self.list_probes()
            for info in self.probe_cache:
                seen.add(info["id"])
                src = hub.sources.get(info["id"])
                if src:
                    self._back(src)
                elif hub.config["auto"]:
                    hub.add(self.swd_cls(hub, info))
                else:
                    avail.append({"id": info["id"], "title": info["title"], "detail": "SWD",
                                  "known": True, "kind": "swd"})
        # -- çıkarılanlar
        for sid, src in list(hub.sources.items()):
            if src.kind not in ("serial", "swd") or sid in seen or (src.kind == "swd" and busy):
                self.absent.pop(sid, None)
                continue
            n = self.absent[sid] = self.absent.get(sid, 0) + 1
            if n == 2 and src.status != "unplugged":
                src.stop("unplugged")
        for (ip, port), name in self.found_net.items():
            if f"net:{ip}:{port}" not in hub.sources:
                avail.append({"id": f"net:{ip}:{port}", "title": name, "detail": ip, "known": True, "kind": "net"})
        hub.available = avail

    def _back(self, src):
        """Yeniden takılan kart; kullanıcı 'bırak' dediyse dokunma."""
        if src.status == "unplugged" and not src.running:
            src.start()

    def connect(self, sid):
        hub = self.hub
        if sid in hub.sources:
            hub.sources[sid].start()
            return
        if sid.startswith("serial:"):
            info = next((p for p in self.list_ports() if p["id"] == sid), None)
            cls = self.serial_cls
        elif sid.startswith("swd:"):
            info = next((p for p in self.probe_cache if p["id"] == sid), None)
            cls = self.swd_cls
        else:
            return self.add_net(sid[4:])
        if not info:
            raise ValueError("device is no longer plugged in")
        hub.add(cls(hub, info))
        self._wake.set()

    def add_net(self, addr):
        addr = addr.strip()
        host, _, port = addr.partition(":")
        if not host or any(c in addr for c in "/ \\@") or (port and not (port.isdigit() and 0 < int(port) < 65536)):
            raise ValueError("example address: raspberrypi.local or 192.168.1.20:8770")
        src = net_src.NetSource(self.hub, addr, self.found_net.get((host, int(port or net_src.PORT))))
        if src.id not in self.hub.sources:
            self.hub.add(src)
            self.hub.config["net"] = [a for a in self.hub.config["net"] if a != src.detail] + [src.detail]
            self.hub.save()
        self._wake.set()

    def scan_net(self):
        for ip, port, name in net_src.discover():
            self.found_net[(ip, port)] = name
        self._wake.set()

    def remove(self, sid):
        src = self.hub.sources.get(sid)
        if src and src.kind == "net":
            self.hub.config["net"] = [a for a in self.hub.config["net"] if a != src.detail]
            self.hub.save()
        if src and src.kind != "net" and src.status != "unplugged":
            raise ValueError("unplug the board first")
        self.hub.remove(sid)

    def set_auto(self, on):
        self.hub.config["auto"] = bool(on)
        self.hub.save()
        self._wake.set()

    def stop(self):
        self._stop.set()
        for s in list(self.hub.sources.values()):
            s.stop()
