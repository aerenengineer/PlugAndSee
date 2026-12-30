"""Ağ kaynağı: Raspberry Pi ajanı veya TCP'den satır basan herhangi bir kart (ESP32 WiFi vb.)."""
import socket
import time

from .core import Source
from .serial_src import TextMixin

PORT = 8770


class NetSource(TextMixin, Source):
    kind = "net"

    def __init__(self, hub, addr, title=None):
        host, _, port = addr.partition(":")
        self.host, self.port = host.strip(), int(port or PORT)
        super().__init__(hub, f"net:{self.host}:{self.port}", title or self.host, f"{self.host}:{self.port}")
        self.init_text()

    def run(self):
        self.init_text()
        try:
            s = socket.create_connection((self.host, self.port), timeout=4)
        except OSError as e:
            self.set_status("error", str(e)[:200])
            return
        with s:
            s.settimeout(0.3)
            opened = time.time()
            while not self._stop.is_set():
                try:
                    data = s.recv(8192)
                except socket.timeout:
                    if time.time() - max(self.last_rx, opened) > 5:
                        self.set_status("silent")
                    continue
                except OSError as e:
                    self.set_status("unplugged", str(e)[:200])
                    return
                if not data:
                    self.set_status("unplugged")
                    return
                self.ingest(data)
                self.set_status("live")

    def info(self):
        return self.text_info()


def discover(wait=1.2):
    """Yerel ağa 'orada mısın' der; ajan çalışan Pi'ler cevap verir. [(host, port, ad)]"""
    found = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.settimeout(0.2)
        for dst in ("255.255.255.255", "127.0.0.1"):
            try:
                s.sendto(b"PLUGANDSEE?", (dst, PORT))
            except OSError:
                pass
        end = time.time() + wait
        while time.time() < end:
            try:
                data, (ip, _) = s.recvfrom(256)
            except OSError:
                continue
            p = data.decode("utf-8", "replace").split("|")
            if len(p) == 3 and p[0] == "PLUGANDSEE!" and p[1].isdigit():
                found[ip] = (ip, int(p[1]), p[2][:40])
    return list(found.values())
