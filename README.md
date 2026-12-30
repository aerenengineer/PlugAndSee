# P.A.S. Plug And See (Tak Gör)

**Plug in a board, see its data.** One live dashboard for STM32, Arduino, ESP32, Pico and Raspberry Pi. [Türkçe](README.tr.md)

![PlugAndSee dashboard (demo data)](docs/panel.png)

> **Status:** v0.2.0, early release. Not yet tested on real hardware, only with simulators and automated tests. Please open an issue if something breaks.

No port, baud rate or variable address to set up: a board is recognised when you plug it in, connected, and its values are charted. Several boards can run at once. The interface is in English and Turkish.

## Start

- **Windows:** double-click `start.bat` (needs Python 3.10+; it sets up its own environment the first time).
- **Linux / macOS:** `./start.sh`
- **Without a board:** `start.bat --demo`

## What can it read?

| Connection | Boards | What you see | Code needed on the board? |
|---|---|---|---|
| ST-Link (SWD) | STM32 | Variables, GPIO pin states | No. The core is not halted and its memory is not written |
| USB / serial | Arduino, ESP32, ESP8266, Pico, STM32 (UART/CDC) | Numbers the board prints, serial monitor | Yes, it has to use `Serial.print` |
| Network | Raspberry Pi | CPU temperature and load, RAM, disk, GPIO, I2C sensors, DS18B20 | `agents/pi_agent.py` runs on the Pi |

A USB serial port gives no outside access to a board's variables; you only see what the board sends. Pin states and attached sensors need the board library below.

### STM32 + ST-Link

1. Plug in the ST-Link. The chip is identified and its GPIO pins appear.
2. The dashboard compares the `.elf` files in your usual project folders with the chip's flash and opens **the one that matches**. If it finds none, drag the file onto the page.
3. Tick what you want under "Choose variables". `float`, `struct`, array and `static` variables come with their types.

If the `.elf` does not match the chip you get a warning, so you do not read wrong addresses from an old build. `.map` files work too, but they carry no types, so you pick the type.

Reading uses a persistent pyOCD connection (20 Hz by default, up to 100 Hz can be requested). If pyOCD cannot connect, STM32CubeProgrammer is used when installed (~1 Hz). Variables must be global or `static`; one the compiler removed will not be listed, `volatile` prevents that.

### USB serial

All of these are understood without configuration:

```
temperature: 24.5 °C, humidity: 48 %
x=0.12 y=-0.98
{"imu": {"ax": 0.1, "ay": 9.8}}
24.5,48,1013
```

The baud rate is worked out from the incoming data. You can also set it by hand.

### Board diagram and sensor detection (Arduino, ESP32, ESP8266)

Download the library from the dashboard ("Download library") or copy `arduino/PlugAndSee` to `Documents/Arduino/libraries`. There are two ways to use it.

**With your own code:** shows each pin's direction, level and function (PWM, SDA, TX…). It changes no pin setting.

```cpp
#include <PlugAndSee.h>
void setup() { Serial.begin(115200); PlugAndSee.begin(); }
void loop()  { PlugAndSee.update(); /* your code */ }
```

Optional: `PlugAndSee.measure(34)` also sends an analog pin's voltage, `PlugAndSee.i2c(Wire)` also sends I2C devices.

**On an empty board:** upload `File → Examples → PlugAndSee → SensorScanner`. It replaces the program on the board and shows attached sensors and voltages.

| Sensor | Detection |
|---|---|
| MPU6050, BME280, BMP280, ADXL345, VL53L0X, MAX30102, LSM6DS3… | Certain, from the ID register |
| BH1750, OLED, AHT20, SHT3x, ADS1115, DS3231… | A guess, from the I2C address only |
| DHT11/22, DS18B20 | With "Find single-wire sensors"; their values are charted too |
| LDR, LM35, NTC, potentiometer | Cannot be identified, only the voltage is shown |

I2C sensors are only identified, their measurements are not read. The scan uses the board's default I2C pins (ESP32: 21/22, Uno: A4/A5). "Find single-wire sensors" sends short LOW pulses to idle pins: do not use it while relays or other outputs are connected.

**Voltages:** an Uno/Nano measures its own 5V pin approximately. An ESP32 cannot measure VIN: divide it with two equal resistors, wire the midpoint to an analog pin, then pick that pin and the ratio in the dashboard. **Never wire VIN straight to a GPIO, it will destroy the pin.** Digital pins show 0/1, not a voltage.

### Raspberry Pi

Copy `agents/pi_agent.py` to the Pi and run `python3 pi_agent.py`. In the dashboard choose "Add network device", then "Scan network". The agent is read-only but has no password: anyone on the same network can read these values.

Any device that prints lines on TCP 8770 (a WiFi ESP32, for example) can be added the same way.

## Good to know

- **Press "Release" before flashing.** Only one program can use a port or an ST-Link at a time.
- SWD gives about 100 samples per second at most; microsecond events need an oscilloscope or logic analyser.
- On Linux, add your user to the `dialout` group for serial ports and install the [pyOCD udev rules](https://github.com/pyocd/pyOCD/tree/main/udev) for the ST-Link.
- The dashboard listens on `127.0.0.1` only and sends nothing to the internet.

## Development

```
pip install -e . pytest
pytest -q tests
```

Pushing a tag such as `v0.2.0` makes GitHub Actions build `PlugAndSee.exe` and attach it to the release. New STM32 families go in `plugandsee/chips.py`, new sensors in `plugandsee/sensors.py`, new board diagrams in the `BOARDS` table in `plugandsee/web/index.html`. `tests/sim/uno_sim.c` runs the Uno sketch in simavr with a simulated DHT22, DS18B20 and MPU6050. Code comments are mostly in Turkish.

## License

MIT
