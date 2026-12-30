"""--demo: kart olmadan paneli denemek için sahte kaynaklar (arayüzde DEMO yazar)."""
import math
import random
import time

from .core import Source
from .serial_src import TextMixin


class DemoSerial(TextMixin, Source):
    kind = "serial"

    def __init__(self, hub):
        super().__init__(hub, "demo:serial", "ESP32 (DEMO)", "DEMO · COM7")
        self.init_text()

    def run(self):
        self.set_status("live")
        t = 0.0
        n = 0
        while not self._stop.wait(0.1):
            t += 0.1
            n += 1
            self.on_line(f"light: {int(1650 + 700 * math.sin(t / 5) + random.gauss(0, 15))} mV")
            if n % 5 == 1:
                self.on_line('{"DHT22 pin4 temperature_C":%.1f,"DHT22 pin4 humidity_pct":%.1f}' % (
                    24 + 2 * math.sin(t / 9) + random.gauss(0, .05), 48 + 6 * math.sin(t / 14 + 1)))
            if n % 3 == 0:
                led = int(t) % 2
                vin = int(2360 + random.gauss(0, 6))
                self.on_line('{"_tg":2,"chip":"ESP32","m":"tara","p":"0:i1,1:f1=TX0,2:o%d,3:f1=RX0,4:i1u,5:z0,'
                             '12:z0,13:z0,14:z0,15:z0,16:z0,17:z0,18:f%d=PWM,19:i%d,21:f1=SDA,22:f1=SCL,23:z0,25:z0,'
                             '26:z0,27:z0,32:z0,33:z0,34:a%d,35:a%d,36:a142,39:a139"}' % (
                                 led, n % 2, int(t % 4 < 1), int(1650 + 700 * math.sin(t / 5)), vin))
            if n % 30 == 1:
                self.on_line('{"_tg":2,"chip":"ESP32","i2c":"23|68:75=68:00=00|76:D0=60","bus":"21,22"}')
                self.on_line('{"_tg":2,"chip":"ESP32","w":"4=22"}')

    def info(self):
        return {"baud": 115200, "baud_auto": True, "native": False, **self.text_info()}

    def action(self, op, a):
        if op == "send":
            self.log(str(a.get("text", ""))[:200], "tx")
        elif op not in ("baud", "reset", "scan"):
            super().action(op, a)


class DemoSwd(Source):
    kind = "swd"
    VARS = {"adc_filtered": "f32", "motor_rpm": "i16", "target_rpm": "i16", "pid.integral": "f32",
            "battery_mV": "u16", "state": "u8", "counter": "u32", "imu.accel[0]": "f32", "imu.accel[1]": "f32"}

    def __init__(self, hub):
        super().__init__(hub, "demo:swd", "STM32F411 (DEMO)", "DEMO · SWD")
        self.watch = ["adc_filtered", "motor_rpm", "target_rpm", "battery_mV", "pid.integral", "state"]
        self.rate = 20
        self.pin_watch = {"PA0"}

    def run(self):
        self.set_status("live")
        self.log("demo_motor.elf: 9 variables", "sys")
        t, rpm, integ = 0.0, 0.0, 0.0
        while not self._stop.wait(1 / self.rate):
            t += 1 / self.rate
            hedef = [0, 1200, 2400, 900][int(t / 5) % 4]
            integ += (hedef - rpm) * .002
            rpm += (hedef - rpm) * .08 + random.gauss(0, 6)
            v = {"adc_filtered": 1.65 + .8 * math.sin(t * 1.3) + random.gauss(0, .01), "motor_rpm": int(rpm),
                 "target_rpm": hedef, "pid.integral": integ, "battery_mV": int(12400 - t * 1.5 + random.gauss(0, 4)),
                 "state": int(t / 5) % 4, "counter": int(t * 1000), "imu.accel[0]": math.sin(t), "imu.accel[1]": math.cos(t)}
            self.push({k: (v[k], "") for k in self.watch})
            mode = {0: "in", 1: "in", 2: "af", 3: "af", 5: "out", 6: "af", 7: "af", 13: "af", 14: "af"}
            a = [{"n": f"PA{i}", "m": mode.get(i, "an"),
                  "v": int((t % 4) < .6) if i == 0 else int(t * 2) % 2 if i == 5 else int(i in (1, 13))} for i in range(16)]
            c = [{"n": f"PC{i}", "m": "out" if i == 13 else "in", "v": int(i == 13 and int(t) % 2)} for i in range(16)]
            self.set_pins([{"g": "GPIOA", "pins": a}, {"g": "GPIOC", "pins": c}])

    def info(self):
        return {"backend": "DEMO", "rate": self.rate, "max_rate": 100, "actual": self.rate, "chip": "STM32F411",
                "watch": self.watch, "fw_state": "auto",
                "fw": {"name": "demo_motor.elf", "path": "demo_motor.elf", "count": len(self.VARS), "match": True}}

    def variables(self, q):
        return [{"name": n, "type": t, "addr": hex(0x20000000 + 4 * i), "typed": True, "src": "main.c",
                 "on": n in self.watch} for i, (n, t) in enumerate(self.VARS.items()) if q.lower() in n.lower()]

    def action(self, op, a):
        if op == "watch" and a["name"] in self.VARS:
            self.watch = [w for w in self.watch if w != a["name"]] + ([a["name"]] if a.get("on") else [])
        elif op == "rate":
            self.rate = min(100, max(1, float(a["rate"])))
        elif op in ("file", "search"):
            raise ValueError("files cannot be picked in demo mode")
        else:
            super().action(op, a)


class DemoManager:
    def __init__(self, hub):
        self.hub = hub

    def start(self):
        self.hub.add(DemoSerial(self.hub))
        self.hub.add(DemoSwd(self.hub))

    def connect(self, sid):
        self.hub.sources[sid].start()

    def remove(self, sid):
        self.hub.remove(sid)

    def set_auto(self, on):
        self.hub.config["auto"] = bool(on)

    def scan_net(self):
        pass

    def add_net(self, addr):
        raise ValueError("network devices cannot be added in demo mode")

    def stop(self):
        for s in list(self.hub.sources.values()):
            s.stop()
