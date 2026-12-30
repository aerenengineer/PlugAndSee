# P.A.S. Plug And See (Tak Gör)

**Kartı tak, veriyi gör.** STM32, Arduino, ESP32, Pico ve Raspberry Pi için tek canlı veri paneli. [English](README.md)

![PlugAndSee paneli (demo verisi)](docs/panel-tr.png)

> **Durum:** v0.2.0, erken sürüm. Henüz gerçek donanımda test edilmedi; simülatör ve otomatik testlerle denendi. Sorun görürsen issue aç.

Port, baud ya da değişken adresi ayarlamazsın: kart takılınca tanınır, bağlanılır ve değerleri çizilir. Aynı anda birden çok kart çalışır.

## Başlat

- **Windows:** `start.bat` dosyasına çift tıkla (Python 3.10+ gerekir; ilk açılışta kendi ortamını kurar).
- **Linux / macOS:** `./start.sh`
- **Kart olmadan denemek için:** `start.bat --demo`

## Hangi karttan ne okunur?

| Bağlantı | Kartlar | Ne görürsün | Kartta kod gerekir mi? |
|---|---|---|---|
| ST-Link (SWD) | STM32 | Değişkenler, GPIO pin durumları | Hayır. Kart durdurulmaz, belleğine yazılmaz |
| USB / seri | Arduino, ESP32, ESP8266, Pico, STM32 (UART/CDC) | Kartın yazdığı sayılar, seri monitör | Evet, `Serial.print` yapmalı |
| Ağ | Raspberry Pi | CPU sıcaklığı ve yükü, RAM, disk, GPIO, I2C sensörleri, DS18B20 | Pi'de `agents/pi_agent.py` çalışır |

USB seri port, karttaki bir değişkeni dışarıdan okumaya izin vermez; yalnızca kartın gönderdiğini görürsün. Pinleri ve takılı sensörleri görmek için aşağıdaki kart kütüphanesi gerekir.

### STM32 + ST-Link

1. ST-Link'i tak. Çip tanınır, GPIO pinleri görünür.
2. Panel, olağan proje klasörlerindeki `.elf` dosyalarını çipin flash'ıyla karşılaştırır ve **aynı olanı** kendisi açar. Bulamazsa dosyayı panele sürükle.
3. “Değişken seç” ile istediğini işaretle. `float`, `struct`, dizi ve `static` değişkenler tipleriyle gelir.

`.elf` çiptekiyle aynı değilse panel uyarır; eski dosyayla yanlış adres okumazsın. `.map` da açılır ama içinde tip bilgisi olmadığından tipi sen seçersin.

Okuma pyOCD ile kalıcı bağlantı üzerinden yapılır (varsayılan 20 Hz, 100 Hz'e kadar istenebilir). pyOCD bağlanamazsa kuruluysa STM32CubeProgrammer kullanılır (~1 Hz). İzlenecek değişken global veya `static` olmalı; derleyicinin yok ettiği değişken listede çıkmaz, `volatile` bunu önler.

### USB seri

Şu biçimlerin hepsi kendiliğinden tanınır:

```
sicaklik: 24.5 °C, nem: 48 %
x=0.12 y=-0.98
{"imu": {"ax": 0.1, "ay": 9.8}}
24.5,48,1013
```

Baud, gelen veriye bakılarak bulunur. Elle de seçilebilir.

### Kart şeması ve sensör tanıma (Arduino, ESP32, ESP8266)

Kütüphaneyi panelden indir (“Kütüphaneyi indir”) ya da `arduino/PlugAndSee` klasörünü `Belgeler/Arduino/libraries` içine kopyala. İki kullanımı var:

**Kendi kodunla:** pinlerin giriş/çıkış yönü, seviyesi ve işlevi (PWM, SDA, TX…) görünür. Hiçbir pin ayarı değişmez.

```cpp
#include <PlugAndSee.h>
void setup() { Serial.begin(115200); PlugAndSee.begin(); }
void loop()  { PlugAndSee.update(); /* kodun */ }
```

İsteğe bağlı: `PlugAndSee.measure(34)` bir analog pinin voltajını, `PlugAndSee.i2c(Wire)` I2C cihazlarını da gönderir.

**Boş kartla:** `Dosya → Örnekler → PlugAndSee → SensorScanner` yükle. Karttaki kodun yerine geçer; takılı sensörleri ve voltajları gösterir.

| Sensör | Tanınma |
|---|---|
| MPU6050, BME280, BMP280, ADXL345, VL53L0X, MAX30102, LSM6DS3… | Kesin, kimlik register'ından |
| BH1750, OLED, AHT20, SHT3x, ADS1115, DS3231… | Tahmin, yalnızca I2C adresinden |
| DHT11/22, DS18B20 | “Tek telli sensör ara” ile; değerleri de çizilir |
| LDR, LM35, NTC, potansiyometre | Tanınamaz, yalnızca voltaj görünür |

I2C sensörleri yalnızca tanınır, ölçümleri okunmaz. Tarama kartın varsayılan I2C pinlerinde yapılır (ESP32: 21/22, Uno: A4/A5).

**Voltajlar:** Uno/Nano kendi 5V pinini yaklaşık ölçer. ESP32 VIN'i ölçemez: iki eşit dirençle bölüp analog bir pine bağla ve panelde pini ve oranı seç. **VIN'i doğrudan GPIO'ya bağlama, pin yanar.** Dijital pinlerde voltaj değil 0/1 görünür.

### Raspberry Pi

`agents/pi_agent.py` dosyasını Pi'ye kopyala ve `python3 pi_agent.py` çalıştır. Panelde “Ağ cihazı ekle” → “Ağda ara”. Ajan salt okunurdur ama şifresizdir: aynı ağdaki herkes bu değerleri görebilir.

TCP 8770'ten satır basan her cihaz (ör. WiFi'li ESP32) aynı yolla eklenebilir.

## Bilmen gerekenler

- **Yazılım yüklemeden önce “Bırak”a bas.** Bir portu ya da ST-Link'i aynı anda tek program kullanabilir.
- SWD ile saniyede en fazla ~100 örnek alınır; mikrosaniyelik olaylar için osiloskop ya da lojik analizör gerekir.
- Linux'ta seri port için kullanıcını `dialout` grubuna ekle, ST-Link için [pyOCD udev kurallarını](https://github.com/pyocd/pyOCD/tree/main/udev) kur.
- Panel yalnızca `127.0.0.1`'i dinler, internete veri göndermez.

## Geliştirme

```
pip install -e . pytest
pytest -q tests
```

`v0.1.0` gibi bir etiket gönderildiğinde GitHub Actions `PlugAndSee.exe` üretip sürüme ekler. Yeni STM32 ailesi `plugandsee/chips.py`, yeni sensör `plugandsee/sensors.py`, yeni kart şeması `plugandsee/web/index.html` içindeki `BOARDS` tablosuna eklenir. `tests/sim/uno_sim.c`, Uno yazılımını simavr'da sahte DHT22, DS18B20 ve MPU6050 ile çalıştırır.

## Lisans

MIT
