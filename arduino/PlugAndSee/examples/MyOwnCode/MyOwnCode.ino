// Two lines show your own code's pins in PlugAndSee: begin() and update().
// Kendi kodunun pinlerini görmek için iki satır yeter: begin() ve update().
#include <PlugAndSee.h>

const int LED_PIN = 2;      // 13 on an Uno / Uno'da 13
const int BUTTON_PIN = 4;
const int PWM_PIN = 5;

void setup() {
  Serial.begin(115200);
  pinMode(LED_PIN, OUTPUT);
  pinMode(BUTTON_PIN, INPUT_PULLUP);
  analogWrite(PWM_PIN, 100);

  PlugAndSee.begin();
}

void loop() {
  digitalWrite(LED_PIN, (millis() / 1000) % 2);

  PlugAndSee.update();      // avoid long delay() calls / uzun delay() kullanma
}
