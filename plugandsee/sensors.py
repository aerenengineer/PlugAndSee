"""Kart kütüphanesinin gönderdiği `_tg` satırlarını ve sensör kimliklerini çözer."""
import re

# (register, değer) -> model; adres aralığıyla sınırlı
_ID = [
    (0x68, 0x69, 0x75, {0x68: "MPU6050", 0x70: "MPU6500", 0x71: "MPU9250", 0x73: "MPU9255", 0x74: "MPU6515",
                        0x72: "MPU6050 (clone)", 0x12: "ICM-20602", 0x19: "MPU6886", 0x47: "ICM-42688-P",
                        0x67: "ICM-42670-P", 0x98: "ICM-20689"}),
    (0x68, 0x69, 0x00, {0xEA: "ICM-20948", 0xD1: "BMI160", 0x24: "BMI270"}),
    (0x76, 0x77, 0xD0, {0x60: "BME280", 0x58: "BMP280", 0x56: "BMP280", 0x57: "BMP280", 0x61: "BME680",
                        0x55: "BMP180"}),
    (0x76, 0x77, 0x00, {0x50: "BMP388", 0x60: "BMP390"}),
    (0x18, 0x19, 0x0F, {0x33: "LIS3DH", 0x44: "LIS2DW12"}),
    (0x1C, 0x1E, 0x0F, {0x3D: "LIS3MDL", 0x33: "LIS3DH"}),
    (0x1E, 0x1E, 0x0A, {0x48: "HMC5883L"}),
    (0x1D, 0x1D, 0x00, {0xE5: "ADXL345"}), (0x53, 0x53, 0x00, {0xE5: "ADXL345"}),
    (0x28, 0x29, 0x00, {0xA0: "BNO055"}),
    (0x29, 0x29, 0x92, {0x44: "TCS34725", 0x4D: "TCS34727"}),
    (0x29, 0x29, 0xC0, {0xEE: "VL53L0X"}),
    (0x40, 0x47, 0xFF, {0x2260: "INA226", 0x1050: "HDC1080"}),
    (0x57, 0x57, 0xFF, {0x15: "MAX30102", 0x11: "MAX30100"}),
    (0x5A, 0x5B, 0x20, {0x81: "CCS811"}),
    (0x6A, 0x6B, 0x0F, {0x69: "LSM6DS3", 0x6A: "LSM6DS3TR-C", 0x6B: "LSM6DSR", 0x6C: "LSM6DSO",
                        0xD4: "L3GD20", 0xD7: "L3GD20H"}),
]

# Yalnızca adresten tahmin: o adreste en sık rastlananlar
_GUESS = {
    0x0D: "QMC5883L (compass)", 0x10: "VEML7700 (light)", 0x23: "BH1750 (light)", 0x5C: "BH1750 (light) / AM2320",
    0x27: "LCD display (PCF8574)", 0x3F: "LCD display (PCF8574)", 0x36: "AS5600 / MAX17048",
    0x38: "AHT10/AHT20 (temperature-humidity) / FT6236 touch", 0x39: "APDS-9960 / TSL2561 (light)",
    0x3C: "OLED display (SSD1306/SH1106)", 0x3D: "OLED display (SSD1306/SH1106)",
    0x40: "INA219 / PCA9685 / HTU21D", 0x44: "SHT3x/SHT4x (temperature-humidity)", 0x45: "SHT3x (temperature-humidity)",
    0x48: "ADS1115 / PCF8591 / LM75", 0x49: "ADS1115 / LM75", 0x4A: "ADS1115 / BNO08x", 0x4B: "ADS1115 / BNO08x",
    0x50: "EEPROM (AT24Cxx)", 0x57: "EEPROM (clock module AT24C32)", 0x58: "SGP30 (gas)", 0x59: "SGP40 (gas)",
    0x5A: "MLX90614 / MPR121", 0x5B: "MPR121", 0x60: "MCP4725 / SI5351", 0x61: "SCD30 / MCP4725",
    0x62: "SCD40/41 (CO2)", 0x68: "DS3231/DS1307 (clock)", 0x69: "AMG8833 (thermal)", 0x70: "TCA9548A (I2C multiplexer)",
    0x76: "MS5611", 0x77: "MS5611", 0x29: "VL53L1X (distance) / TSL2591",
}
_GUESS.update({a: "PCF8574 / MCP23017 (pin expander)" for a in range(0x20, 0x27) if a != 0x23})

_WIRE = {11: "DHT11", 22: "DHT22", 0x28: "DS18B20", 0x10: "DS18S20", 0x22: "DS1822", 0x3B: "DS1825 / MAX31850",
         1: "1-Wire (several devices)"}


def identify(addr, regs):
    """(ad, kesin mi)"""
    for lo, hi, reg, table in _ID:
        if lo <= addr <= hi and regs.get(reg) in table:
            return table[regs[reg]], True
    return _GUESS.get(addr, "unknown device"), False


def pin_name(chip, tok):
    if tok.startswith("A"):
        return tok
    return ("GPIO" if chip.startswith(("ESP", "RASP")) else "D") + tok


_PIN = re.compile(r"^(A?\d{1,2}):([iofaz])(\d{1,6})([ud]?)(?:=([\w/+.-]{1,10}))?$")
_MODE = {"i": "in", "o": "out", "f": "af", "a": "an", "z": "nc"}


def decode_pins(chip, text):
    out = []
    for t in text.split(",")[:80]:
        m = _PIN.match(t)
        if not m:
            continue
        p = {"n": pin_name(chip, m[1]), "m": _MODE[m[2]], "v": 0}
        if m[2] == "a":
            p["mv"] = int(m[3])
        else:
            p["v"] = int(m[3] != "0")
        if m[4]:
            p["pull"] = m[4]
        if m[5]:
            p["r"] = m[5]
        out.append(p)
    return out


def decode_i2c(chip, text, bus=""):
    where = [pin_name(chip, x) for x in bus.split(",") if re.match(r"^A?\d{1,2}$", x)]
    out = []
    for t in text.split("|")[:32]:
        parts = t.split(":")
        try:
            addr = int(parts[0], 16)
            regs = {int(a, 16): int(b, 16) for a, b in (x.split("=") for x in parts[1:])}
        except ValueError:
            continue
        name, sure = identify(addr, regs)
        out.append({"bus": "I2C", "addr": f"0x{addr:02X}", "pins": where, "name": name, "sure": sure})
    return out


def decode_wire(chip, text):
    out = []
    for t in text.split("|")[:16]:
        a, _, b = t.partition("=")
        if not b.isdigit():
            continue
        ok = re.match(r"^A?\d{1,2}$", a)
        out.append({"bus": "single wire", "addr": "", "pins": [pin_name(chip, a)] if ok else [],
                    "name": _WIRE.get(int(b), f"1-Wire (family {int(b):02X})"), "sure": True})
    return out
