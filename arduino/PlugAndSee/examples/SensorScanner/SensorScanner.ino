// For an empty board: shows attached sensors and pin voltages in PlugAndSee.
// REPLACES the program on the board; upload your own sketch again when you are done.
// Boş kart için: takılı sensörleri ve pin voltajlarını gösterir. Karttaki kodun YERİNE geçer.
#include <PlugAndSee.h>

void setup() {
  Serial.begin(115200);
  PlugAndSee.scanner();
}

void loop() {
  PlugAndSee.update();
}
