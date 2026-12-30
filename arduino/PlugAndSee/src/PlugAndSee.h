/* PlugAndSee board library (Arduino Uno/Nano/Mega/Leonardo, ESP32 family, ESP8266)
 *
 *   #include <PlugAndSee.h>
 *   void setup() { Serial.begin(115200); PlugAndSee.begin(); }
 *   void loop()  { PlugAndSee.update(); ... }
 *
 * begin():    Runs next to your own code. Only reads registers, changes no pin setting.
 *             Kendi kodunla çalışır. Yalnızca register okur, hiçbir pin ayarını değiştirmez.
 * scanner():  For an empty board (SensorScanner example). Scans I2C, probes pins with the
 *             internal resistors, measures voltage. Do NOT combine it with your own code.
 *             Boş kart içindir. Kendi kodunla birlikte KULLANMA.
 */
#pragma once
#include <Arduino.h>
#include <Wire.h>

class PlugAndSeeClass {
 public:
  void begin(Stream &port = Serial, unsigned periyot_ms = 250);
  void scanner(Stream &port = Serial);
  void update();                 // call often in loop() / loop() içinde sık sık çağır

  // Optional, with your own code / Kendi kodunda isteğe bağlı:
  void measure(uint8_t pin);         // also send this analog pin's voltage (calls analogRead) / bu pinin voltajını da gönder
  void i2c(TwoWire &hat);        // after Wire.begin(): also send attached I2C devices / I2C cihazlarını da gönder

 private:
  struct Bulunan { uint8_t pin; uint8_t tur; };   // tür: 11, 22 (DHT), 1-Wire'da aile kodu
  Stream *_p = nullptr;
  TwoWire *_w = nullptr;
  unsigned long _son = 0, _sonI2c = 0, _sonDeger = 0;
  unsigned _per = 250;
  bool _tara = false, _donusum = false;
  uint8_t _olc[8], _nOlc = 0;
  Bulunan _b[6];
  uint8_t _nb = 0, _sira = 0;

  void pinleriYaz();
  void pinYaz(uint8_t pin, bool &ilk);
  void i2cYaz();
  void telTara();
  void telYaz();
  void degerYaz();
  void adYaz(uint8_t pin);
  bool olculur(uint8_t pin);
  bool telAday(uint8_t pin);
  long milivolt(uint8_t pin);
};

extern PlugAndSeeClass PlugAndSee;
