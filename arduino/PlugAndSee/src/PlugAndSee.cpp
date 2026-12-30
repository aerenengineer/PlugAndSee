#include "PlugAndSee.h"

#if defined(ESP32)
  #include "driver/gpio.h"
  #include "soc/gpio_periph.h"
  #include "soc/gpio_reg.h"
  #include "soc/gpio_sig_map.h"
  #include "soc/io_mux_reg.h"
  #include "esp_log.h"
  #ifndef TG_REG
    #define TG_REG(adres) REG_READ(adres)
  #endif
#endif

PlugAndSeeClass PlugAndSee;

// ---------------------------------------------------------------- kart farkları

#if defined(ESP32)

#if CONFIG_IDF_TARGET_ESP32
  #define TG_CHIP "ESP32"
  static bool flashPin(uint8_t p) { return p >= 6 && p <= 11; }
  static bool kritik(uint8_t p) { return p == 0 || p == 1 || p == 3; }
  static bool adcPin(uint8_t p) { return p >= 32 && p <= 39; }
#elif CONFIG_IDF_TARGET_ESP32S3
  #define TG_CHIP "ESP32-S3"
  static bool flashPin(uint8_t p) { return p >= 26 && p <= 37; }
  static bool kritik(uint8_t p) { return p == 0 || p == 19 || p == 20 || p == 43 || p == 44 || p == 45 || p == 46; }
  static bool adcPin(uint8_t p) { return p >= 1 && p <= 10; }
#elif CONFIG_IDF_TARGET_ESP32S2
  #define TG_CHIP "ESP32-S2"
  static bool flashPin(uint8_t p) { return p >= 26 && p <= 32; }
  static bool kritik(uint8_t p) { return p == 0 || p == 19 || p == 20 || p == 43 || p == 44 || p == 45 || p == 46; }
  static bool adcPin(uint8_t p) { return p >= 1 && p <= 10; }
#elif CONFIG_IDF_TARGET_ESP32C3
  #define TG_CHIP "ESP32-C3"
  static bool flashPin(uint8_t p) { return p >= 11 && p <= 17; }
  static bool kritik(uint8_t p) { return p == 9 || (p >= 18 && p <= 21); }
  static bool adcPin(uint8_t p) { return p <= 4; }
#else
  #define TG_CHIP "ESP32-?"
  static bool flashPin(uint8_t p) { return false; }
  static bool kritik(uint8_t p) { return true; }     // tanınmayan çipte pinlere dokunma
  static bool adcPin(uint8_t p) { return false; }
#endif
static const uint8_t PIN_SON = GPIO_PIN_COUNT;
static bool pinVar(uint8_t p) { return GPIO_IS_VALID_GPIO(p) && GPIO_PIN_MUX_REG[p] && !flashPin(p); }

struct Islev { uint16_t ilk, adet; const char *ad; };
static const Islev ISLEV[] = {
#ifdef LEDC_HS_SIG_OUT0_IDX
  {LEDC_HS_SIG_OUT0_IDX, 8, "PWM"},
#endif
#if CONFIG_IDF_TARGET_ESP32 || CONFIG_IDF_TARGET_ESP32S2 || CONFIG_IDF_TARGET_ESP32S3
  {LEDC_LS_SIG_OUT0_IDX, 8, "PWM"},
#else
  {LEDC_LS_SIG_OUT0_IDX, 6, "PWM"},
#endif
  {I2CEXT0_SDA_OUT_IDX, 1, "SDA"}, {I2CEXT0_SCL_OUT_IDX, 1, "SCL"},
#ifdef I2CEXT1_SDA_OUT_IDX
  {I2CEXT1_SDA_OUT_IDX, 1, "SDA1"}, {I2CEXT1_SCL_OUT_IDX, 1, "SCL1"},
#endif
  {U0TXD_OUT_IDX, 1, "TX0"}, {U1TXD_OUT_IDX, 1, "TX1"},
#ifdef U2TXD_OUT_IDX
  {U2TXD_OUT_IDX, 1, "TX2"},
#endif
#ifdef VSPICLK_OUT_IDX
  {VSPICLK_OUT_IDX, 1, "SCK"}, {VSPID_OUT_IDX, 1, "MOSI"}, {VSPIQ_OUT_IDX, 1, "MISO"}, {VSPICS0_OUT_IDX, 1, "CS"},
#endif
#ifdef FSPICLK_OUT_IDX
  {FSPICLK_OUT_IDX, 1, "SCK"}, {FSPID_OUT_IDX, 1, "MOSI"}, {FSPICS0_OUT_IDX, 1, "CS"},
#endif
};

static bool cikis(uint8_t p) {
#if SOC_GPIO_PIN_COUNT > 32
  if (p >= 32) return (TG_REG(GPIO_ENABLE1_REG) >> (p - 32)) & 1;
#endif
  return (TG_REG(GPIO_ENABLE_REG) >> p) & 1;
}
static bool seviye(uint8_t p) {
  uint32_t in, out;
#if SOC_GPIO_PIN_COUNT > 32
  if (p >= 32) { in = TG_REG(GPIO_IN1_REG) >> (p - 32); out = TG_REG(GPIO_OUT1_REG) >> (p - 32); } else
#endif
  { in = TG_REG(GPIO_IN_REG) >> p; out = TG_REG(GPIO_OUT_REG) >> p; }
  bool okunur = TG_REG(GPIO_PIN_MUX_REG[p]) & FUN_IE;
  return (okunur ? in : out) & 1;
}

#elif defined(ESP8266)

#define TG_CHIP "ESP8266"
static const uint8_t PIN_SON = 17;
static bool pinVar(uint8_t p) { return p <= 5 || (p >= 12 && p <= 16); }
static bool kritik(uint8_t p) { return p == 0 || p == 1 || p == 3 || p == 15 || p == 16; }
static bool adcPin(uint8_t p) { return p == A0; }
static bool cikis(uint8_t p) { return p == 16 ? (GP16E & 1) : ((GPE >> p) & 1); }
static bool seviye(uint8_t p) { return p == 16 ? (GP16I & 1) : ((GPI >> p) & 1); }

#elif defined(__AVR__)

#if defined(__AVR_ATmega2560__)
  #define TG_CHIP "MEGA2560"
#elif defined(__AVR_ATmega32U4__)
  #define TG_CHIP "ATMEGA32U4"
#elif defined(__AVR_ATmega328P__)
  #define TG_CHIP "ATMEGA328P"
#else
  #define TG_CHIP "AVR"
#endif
static const uint8_t PIN_SON = NUM_DIGITAL_PINS;
static bool pinVar(uint8_t p) { return digitalPinToPort(p) != NOT_A_PIN; }
#if defined(__AVR_ATmega32U4__)
  static bool kritik(uint8_t) { return false; }       // seri port USB üzerinden, 0/1 boşta
#else
  static bool kritik(uint8_t p) { return p < 2; }
#endif
static bool adcPin(uint8_t p) { return p >= A0 && p < A0 + NUM_ANALOG_INPUTS; }
static bool cikis(uint8_t p) { return *portModeRegister(digitalPinToPort(p)) & digitalPinToBitMask(p); }
static bool seviye(uint8_t p) { return *portInputRegister(digitalPinToPort(p)) & digitalPinToBitMask(p); }
static bool pwmMi(uint8_t p) {
  switch (digitalPinToTimer(p)) {
#ifdef TCCR0A
#ifdef COM0A1
    case TIMER0A: return TCCR0A & _BV(COM0A1);
    case TIMER0B: return TCCR0A & _BV(COM0B1);
#endif
#endif
#ifdef TCCR1A
    case TIMER1A: return TCCR1A & _BV(COM1A1);
    case TIMER1B: return TCCR1A & _BV(COM1B1);
#endif
#if defined(TCCR2A) && defined(COM2A1)
    case TIMER2A: return TCCR2A & _BV(COM2A1);
    case TIMER2B: return TCCR2A & _BV(COM2B1);
#endif
#ifdef TCCR3A
    case TIMER3A: return TCCR3A & _BV(COM3A1);
#ifdef COM3B1
    case TIMER3B: return TCCR3A & _BV(COM3B1);
#endif
#endif
#if defined(TCCR4A) && defined(COM4A1) && !defined(__AVR_ATmega32U4__)
    case TIMER4A: return TCCR4A & _BV(COM4A1);
    case TIMER4B: return TCCR4A & _BV(COM4B1);
#endif
    default: return false;
  }
}
// 1,1 V iç referansı besleme ile ölçerek besleme voltajını (5V pini) hesaplar. İç referans ±%10 sapabilir.
static long beslemeMv() {
#if defined(__AVR_ATmega2560__)
  ADMUX = _BV(REFS0) | _BV(MUX4) | _BV(MUX3) | _BV(MUX2) | _BV(MUX1);
  ADCSRB &= ~_BV(MUX5);
#elif defined(__AVR_ATmega32U4__)
  ADMUX = _BV(REFS0) | _BV(MUX4) | _BV(MUX3) | _BV(MUX2) | _BV(MUX1);
  ADCSRB &= ~_BV(MUX5);
#elif defined(__AVR_ATmega328P__)
  ADMUX = _BV(REFS0) | _BV(MUX3) | _BV(MUX2) | _BV(MUX1);
#else
  return 0;
#endif
  delay(2);
  unsigned a = 0;
  for (uint8_t i = 0; i < 2; i++) {      // ilk çevrim oturma içindir
    ADCSRA |= _BV(ADSC);
    while (ADCSRA & _BV(ADSC)) {}
    a = ADC;
  }
  return a ? 1125300L / a : 0;
}
static long besleme = 5000;

#else
  #error "PlugAndSee: bu kart henuz desteklenmiyor (AVR, ESP32, ESP8266)"
#endif

// --------------------------------------------------------------------- genel

void PlugAndSeeClass::begin(Stream &port, unsigned periyot_ms) {
  _p = &port;
  _per = periyot_ms < 50 ? 50 : periyot_ms;
  _tara = false;
#if defined(ESP32)
  esp_log_level_set("adc_cali", ESP_LOG_NONE);   // kalibrasyonsuz eski çiplerde her ölçümde hata basıyor
#endif
}

void PlugAndSeeClass::scanner(Stream &port) {
  begin(port, 300);
  _tara = true;
  for (uint8_t p = 0; p < PIN_SON; p++)
    if (pinVar(p) && !kritik(p)) pinMode(p, INPUT);
  Wire.begin();
#if defined(ESP32)
  Wire.setTimeOut(20);
#elif defined(__AVR__) && defined(WIRE_HAS_TIMEOUT)
  Wire.setWireTimeout(3000, true);          // kısa devre hat kartı kilitlemesin
#endif
  _w = &Wire;
}

void PlugAndSeeClass::measure(uint8_t pin) {
  if (_nOlc < sizeof(_olc)) _olc[_nOlc++] = pin;
}

void PlugAndSeeClass::i2c(TwoWire &hat) { _w = &hat; }

void PlugAndSeeClass::update() {
  if (!_p) return;
  if (_tara && _p->available() && _p->read() == 'S') telTara();
  unsigned long t = millis();
  if (t - _son >= _per) {
    _son = t;
    pinleriYaz();
  }
  if (_w && (_sonI2c == 0 || t - _sonI2c >= (_tara ? 3000UL : 10000UL))) {
    _sonI2c = t ? t : 1;
    i2cYaz();
  }
  if (_nb && t - _sonDeger >= 2500) {
    _sonDeger = t;
    degerYaz();
  }
}

bool PlugAndSeeClass::olculur(uint8_t pin) {
  if (_tara) return adcPin(pin) && pin != SDA && pin != SCL;
  for (uint8_t i = 0; i < _nOlc; i++) if (_olc[i] == pin) return true;
  return false;
}

long PlugAndSeeClass::milivolt(uint8_t pin) {
#if defined(ESP32)
  long mv = analogReadMilliVolts(pin);
  if (mv == 0) {                            // kalibrasyon verisi olmayan çip: ham değerden yaklaşık
    int ham = analogRead(pin);
    if (ham > 60) mv = ham * 3300L / 4095;
  }
  return mv;
#elif defined(ESP8266)
  return analogRead(pin) * 3300L / 1023;    // NodeMCU/Wemos bölücüsü; çıplak modülde 0-1 V
#else
  analogRead(pin);
  return analogRead(pin) * besleme / 1023;
#endif
}

void PlugAndSeeClass::adYaz(uint8_t pin) {
#if defined(__AVR__)
  if (pin >= A0) { _p->print('A'); _p->print(pin - A0); return; }
#elif defined(ESP8266)
  if (pin == A0) { _p->print(F("A0")); return; }
#endif
  _p->print(pin);
}

// biçim: ad:<i|o|f|a|z><seviye ya da mV>[u|d][=işlev]   (z: hiçbir şey bağlı değil / zayıf)
void PlugAndSeeClass::pinYaz(uint8_t pin, bool &ilk) {
  if (!ilk) _p->print(',');
  ilk = false;
  adYaz(pin);
  _p->print(':');

  bool sensorlu = false;
  for (uint8_t i = 0; i < _nb; i++) if (_b[i].pin == pin) sensorlu = true;

  if (olculur(pin) && !sensorlu) {
    long mv = milivolt(pin);
#if defined(ESP32)
    if (_tara && GPIO_IS_VALID_OUTPUT_GPIO(pin)) {
      gpio_set_pull_mode((gpio_num_t)pin, GPIO_PULLUP_ONLY);
      delayMicroseconds(100);
      long y = milivolt(pin);
      gpio_set_pull_mode((gpio_num_t)pin, GPIO_PULLDOWN_ONLY);
      delayMicroseconds(100);
      long d = milivolt(pin);
      gpio_set_pull_mode((gpio_num_t)pin, GPIO_FLOATING);
      if (y - d > 2600) { _p->print(F("z0")); return; }
    }
#endif
    _p->print('a');
    _p->print(mv);
    return;
  }

#if defined(ESP32)
  uint32_t mux = TG_REG(GPIO_PIN_MUX_REG[pin]);
  uint32_t fn = (mux >> MCU_SEL_S) & MCU_SEL_V;
  if (_tara && !sensorlu && !kritik(pin) && pin != SDA && pin != SCL && GPIO_IS_VALID_OUTPUT_GPIO(pin)) {
    pinMode(pin, INPUT_PULLUP);
    delayMicroseconds(30);
    bool y = digitalRead(pin);
    pinMode(pin, INPUT_PULLDOWN);
    delayMicroseconds(30);
    bool d = digitalRead(pin);
    pinMode(pin, INPUT);
    _p->print(y != d ? 'z' : 'i');
    _p->print(y == d && y ? 1 : 0);
    return;
  }
  bool s = seviye(pin);
  if (cikis(pin)) {
    uint32_t sec = TG_REG(GPIO_FUNC0_OUT_SEL_CFG_REG + 4 * pin) & GPIO_FUNC0_OUT_SEL_V;
    if (fn == PIN_FUNC_GPIO && sec != SIG_GPIO_OUT_IDX) {
      _p->print('f'); _p->print(s);
      for (const Islev &x : ISLEV)
        if (sec >= x.ilk && sec < (uint32_t)x.ilk + x.adet) { _p->print('='); _p->print(x.ad); break; }
      return;
    }
    if (fn == PIN_FUNC_GPIO) { _p->print('o'); _p->print(s); return; }
  }
  #if CONFIG_IDF_TARGET_ESP32
  if (fn != PIN_FUNC_GPIO && (pin == 1 || pin == 3)) {
    _p->print('f'); _p->print(s); _p->print(pin == 1 ? F("=TX0") : F("=RX0")); return;
  }
  #endif
  _p->print('i'); _p->print(s);
  if (mux & FUN_PU) _p->print('u'); else if (mux & FUN_PD) _p->print('d');

#elif defined(ESP8266)
  _p->print(cikis(pin) ? 'o' : 'i');
  _p->print(seviye(pin) ? 1 : 0);
  if (pin == 1 && !cikis(pin)) _p->print(F("=TX"));
  if (pin == 3 && !cikis(pin)) _p->print(F("=RX"));

#else
  bool c = cikis(pin), s = seviye(pin);
  #if !defined(__AVR_ATmega32U4__)
  if (pin < 2 && (UCSR0B & (pin ? _BV(TXEN0) : _BV(RXEN0)))) {
    _p->print('f'); _p->print(s); _p->print(pin ? F("=TX") : F("=RX")); return;
  }
  #endif
  if ((TWCR & _BV(TWEN)) && (pin == SDA || pin == SCL)) {
    _p->print('f'); _p->print(s); _p->print(pin == SDA ? F("=SDA") : F("=SCL")); return;
  }
  if (c && pwmMi(pin)) { _p->print('f'); _p->print(s); _p->print(F("=PWM")); return; }
  _p->print(c ? 'o' : 'i');
  _p->print(s);
  if (!c && (*portOutputRegister(digitalPinToPort(pin)) & digitalPinToBitMask(pin))) _p->print('u');
#endif
}

void PlugAndSeeClass::pinleriYaz() {
  _p->print(F("{\"_tg\":2,\"chip\":\"" TG_CHIP "\",\"m\":\""));
  _p->print(_tara ? F("tara") : F("kod"));
#if defined(__AVR__)
  if (_tara) {
    besleme = beslemeMv();
    if (besleme) { _p->print(F("\",\"v5\":\"")); _p->print(besleme); }
  }
#endif
  _p->print(F("\",\"p\":\""));
  bool ilk = true;
  for (uint8_t p = 0; p < PIN_SON; p++) if (pinVar(p)) pinYaz(p, ilk);
#if defined(ESP8266)
  if (olculur(A0)) pinYaz(A0, ilk);
#elif defined(__AVR__)
  for (uint8_t p = PIN_SON; p < A0 + NUM_ANALOG_INPUTS; p++) if (olculur(p)) pinYaz(p, ilk);   // Nano A6, A7
#endif
  _p->println(F("\"}"));
}

// ----------------------------------------------------------------------- I2C

// Yalnızca kimlik register'ları okunur; hangi modele denk geldiğine panel karar verir.
// Pin çoğaltıcıların (0x20-27, 0x38-3F) çıkışı yazılan baytla değiştiği için onlara dokunulmaz.
struct Kimlik { uint8_t ilk, son, reg, bayt; };
static const Kimlik KIMLIK[] PROGMEM = {
  {0x18, 0x19, 0x0F, 1}, {0x1C, 0x1E, 0x0F, 1}, {0x1D, 0x1D, 0x00, 1}, {0x1E, 0x1E, 0x0A, 1},
  {0x28, 0x29, 0x00, 1}, {0x29, 0x29, 0x92, 1}, {0x29, 0x29, 0xC0, 1},
  {0x40, 0x47, 0xFF, 2}, {0x53, 0x53, 0x00, 1}, {0x57, 0x57, 0xFF, 1}, {0x5A, 0x5B, 0x20, 1},
  {0x68, 0x69, 0x75, 1}, {0x68, 0x69, 0x00, 1}, {0x6A, 0x6B, 0x0F, 1}, {0x76, 0x77, 0xD0, 1}, {0x76, 0x77, 0x00, 1},
};

static void hex2(Stream *p, uint8_t v) {
  if (v < 16) p->print('0');
  p->print(v, HEX);
}

void PlugAndSeeClass::i2cYaz() {
  _p->print(F("{\"_tg\":2,\"i2c\":\""));
  bool ilk = true;
  uint8_t adet = 0;
  bool dur = false;
#if defined(__AVR__)
  // Direnç yoksa hat LOW'da kalır, her adres zaman aşımına düşer
  dur = _tara && !(seviye(SDA) && seviye(SCL));
#endif
  for (uint8_t a = 0x08; a < 0x78 && !dur; a++) {
    _w->beginTransmission(a);
    uint8_t h = _w->endTransmission();
    if (h == 5) dur = true;                  // hat takılı
    if (h != 0 || ++adet > 24) continue;
    if (!ilk) _p->print('|');
    ilk = false;
    hex2(_p, a);
    for (uint8_t i = 0; i < sizeof(KIMLIK) / sizeof(KIMLIK[0]); i++) {
      Kimlik k;
      memcpy_P(&k, &KIMLIK[i], sizeof(k));
      if (a < k.ilk || a > k.son) continue;
      _w->beginTransmission(a);
      _w->write(k.reg);
      if (_w->endTransmission(false) != 0) { _w->endTransmission(true); continue; }
      if (_w->requestFrom(a, k.bayt) != k.bayt) continue;
      _p->print(':'); hex2(_p, k.reg); _p->print('=');
      for (uint8_t n = 0; n < k.bayt; n++) hex2(_p, _w->read());
    }
  }
  if (_tara) { _p->print(F("\",\"bus\":\"")); adYaz(SDA); _p->print(','); adYaz(SCL); }
  _p->println(dur ? F("\",\"stuck\":1}") : F("\"}"));
}

// --------------------------------------------- tek telli sensörler (DHT, 1-Wire)

// Hat hep "ya LOW'a çek ya serbest bırak" biçiminde sürülür, HIGH basılmaz.
struct Tel {
  uint8_t pin;
#if defined(__AVR__)
  volatile uint8_t *ddr, *port, *giris;
  uint8_t m;
  explicit Tel(uint8_t p) : pin(p) {
    pinMode(p, INPUT_PULLUP);
    uint8_t k = digitalPinToPort(p);
    ddr = portModeRegister(k); port = portOutputRegister(k); giris = portInputRegister(k);
    m = digitalPinToBitMask(p);
  }
  void dusuk() { *port &= ~m; *ddr |= m; }
  void birak() { *ddr &= ~m; *port |= m; }
  bool oku() { return *giris & m; }
#elif defined(ESP32)
  explicit Tel(uint8_t p) : pin(p) {
    pinMode(p, INPUT_PULLUP);
    gpio_set_level((gpio_num_t)p, 1);
    gpio_set_drive_capability((gpio_num_t)p, GPIO_DRIVE_CAP_0);    // ~5 mA
    gpio_set_direction((gpio_num_t)p, GPIO_MODE_INPUT_OUTPUT_OD);
  }
  void dusuk() { gpio_set_level((gpio_num_t)pin, 0); }
  void birak() { gpio_set_level((gpio_num_t)pin, 1); }
  bool oku() { return gpio_get_level((gpio_num_t)pin); }
#else
  explicit Tel(uint8_t p) : pin(p) { pinMode(p, INPUT_PULLUP); }
  void dusuk() { digitalWrite(pin, LOW); pinMode(pin, OUTPUT); }
  void birak() { pinMode(pin, INPUT_PULLUP); }
  bool oku() { return digitalRead(pin); }
#endif
  // Hattı LOW'a çeker; karşıda güçlü bir çıkış varsa vazgeçer
  bool cek() {
    dusuk();
    delayMicroseconds(5);
    if (!oku()) return true;
    birak();
    return false;
  }
};

static bool owReset(Tel &t) {
  t.birak();
  delayMicroseconds(50);
  if (!t.oku() || !t.cek()) return false;
  delayMicroseconds(480);
  noInterrupts();
  t.birak();
  delayMicroseconds(70);
  bool var = !t.oku();
  interrupts();
  delayMicroseconds(410);
  return var && t.oku();
}

static void owYaz(Tel &t, uint8_t v) {
  for (uint8_t i = 0; i < 8; i++, v >>= 1) {
    noInterrupts();
    t.dusuk();
    delayMicroseconds(v & 1 ? 5 : 62);
    t.birak();
    interrupts();
    delayMicroseconds(v & 1 ? 62 : 5);
  }
}

static uint8_t owOku(Tel &t) {
  uint8_t v = 0;
  for (uint8_t i = 0; i < 8; i++) {
    noInterrupts();
    t.dusuk();
    delayMicroseconds(3);
    t.birak();
    delayMicroseconds(8);
    if (t.oku()) v |= 1 << i;
    interrupts();
    delayMicroseconds(55);
  }
  return v;
}

static uint8_t crc8(const uint8_t *d, uint8_t n) {
  uint8_t c = 0;
  while (n--) {
    uint8_t b = *d++;
    for (uint8_t i = 0; i < 8; i++, b >>= 1) c = ((c ^ b) & 1) ? (c >> 1) ^ 0x8C : c >> 1;
  }
  return c;
}

static bool dhtOku(uint8_t pin, uint8_t d[5]) {
  memset(d, 0, 5);
  Tel h(pin);
  delayMicroseconds(50);
  if (!h.cek()) return false;
  delay(20);
  noInterrupts();
  h.birak();
  unsigned long t = pulseIn(pin, HIGH, 1000);        // sensörün "hazırım" darbesi ~80 us
  bool ok = t > 50 && t < 120;
  for (uint8_t i = 0; ok && i < 40; i++) {
    t = pulseIn(pin, HIGH, 1000);
    if (!t) ok = false;
    d[i / 8] = (d[i / 8] << 1) | (t > 48);
  }
  interrupts();
  return ok && (d[0] | d[1] | d[2] | d[3]) && (uint8_t)(d[0] + d[1] + d[2] + d[3]) == d[4];
}

bool PlugAndSeeClass::telAday(uint8_t pin) {
  if (!pinVar(pin) || kritik(pin) || pin == SDA || pin == SCL) return false;
#if defined(ESP32)
  if (!GPIO_IS_VALID_OUTPUT_GPIO(pin)) return false;
#endif
  pinMode(pin, INPUT_PULLUP);
  delayMicroseconds(100);
  return digitalRead(pin);
}

void PlugAndSeeClass::telTara() {
  _nb = 0;
  _donusum = false;
  for (uint8_t p = 0; p < PIN_SON && _nb < 6; p++) {
    if (!telAday(p)) continue;
    uint8_t d[8], tur = 0;
    Tel hat(p);
    if (owReset(hat)) {
      owYaz(hat, 0x33);
      for (uint8_t i = 0; i < 8; i++) d[i] = owOku(hat);
      tur = (crc8(d, 7) == d[7] && d[0]) ? d[0] : 1;    // 1: hatta birden çok cihaz
    } else {
      delay(2);
      // DHT11 nemi ilk bayta tam sayı yazar (>3); DHT22'de ilk bayt en çok 3'tür (100,0 = 0x03E8)
      if (dhtOku(p, d)) tur = d[0] > 3 ? 11 : 22;
    }
    if (tur) { _b[_nb].pin = p; _b[_nb++].tur = tur; }
    else { digitalWrite(p, LOW); pinMode(p, INPUT); }
  }
  _sira = 0;
  _sonDeger = millis();
  telYaz();
}

void PlugAndSeeClass::telYaz() {
  _p->print(F("{\"_tg\":2,\"w\":\""));
  for (uint8_t i = 0; i < _nb; i++) {
    if (i) _p->print('|');
    adYaz(_b[i].pin);
    _p->print('=');
    _p->print(_b[i].tur);
  }
  _p->println(F("\"}"));
}

// Bulunan tek telli sensörlerin değerleri (her çağrıda bir sensör)
void PlugAndSeeClass::degerYaz() {
  Bulunan &x = _b[_sira % _nb];
  uint8_t d[9];
  if (x.tur == 11 || x.tur == 22) {
    _sira++;
    if (!dhtOku(x.pin, d)) return;
    float nem, isi;
    if (x.tur == 11) { nem = d[0] + d[1] * 0.1f; isi = d[2] + (d[3] & 0x7F) * 0.1f; if (d[3] & 0x80) isi = -isi; }
    else { nem = (d[0] * 256 + d[1]) * 0.1f; isi = ((d[2] & 0x7F) * 256 + d[3]) * 0.1f; if (d[2] & 0x80) isi = -isi; }
    _p->print(F("{\"DHT")); _p->print(x.tur); _p->print(F(" pin")); adYaz(x.pin);
    _p->print(F(" temperature_C\":")); _p->print(isi, 1);
    _p->print(F(",\"DHT")); _p->print(x.tur); _p->print(F(" pin")); adYaz(x.pin);
    _p->print(F(" humidity_pct\":")); _p->print(nem, 1);
    _p->println('}');
    return;
  }
  if (x.tur != 0x28) { _sira++; return; }
  Tel hat(x.pin);
  if (!_donusum) {                                   // önce ölçümü başlat, sonraki turda oku
    if (owReset(hat)) { owYaz(hat, 0xCC); owYaz(hat, 0x44); _donusum = true; } else _sira++;
    return;
  }
  _donusum = false;
  _sira++;
  if (!owReset(hat)) return;
  owYaz(hat, 0xCC);
  owYaz(hat, 0xBE);
  for (uint8_t i = 0; i < 9; i++) d[i] = owOku(hat);
  if (crc8(d, 8) != d[8]) return;
  _p->print(F("{\"DS18B20 pin")); adYaz(x.pin); _p->print(F(" temperature_C\":"));
  _p->print((int16_t)(d[1] << 8 | d[0]) / 16.0f, 2);
  _p->println('}');
}
