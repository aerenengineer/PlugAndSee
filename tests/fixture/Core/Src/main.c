/* Test yazılımı: tests/fixture/build.sh ile derlenir (STM32F4, HAL yok). */
#include <stdint.h>
#include <stdbool.h>
#include "pid.h"
typedef enum { BEKLE, CALIS, HATA } Durum;
volatile float sicaklik = 24.5f;
volatile int16_t motor_rpm = -1200;
volatile uint32_t sayac;
volatile bool buton = true;
volatile Durum durum = CALIS;
volatile uint16_t adc[4] = {100, 200, 300, 400};
volatile int8_t matris[2][3] = {{1, -2, 3}, {4, 5, -6}};
Pid pid = {.kp = 1.5f, .ki = 0.25f, .ic = {.hata = -7, .bayrak = 3}};
double hassas = 3.141592653589793;
char *mesaj;
extern volatile uint32_t surucu_tik;
void pid_calis(Pid *p);
int main(void) {
  static uint16_t yerel = 7;
  for (;;) { sayac++; yerel ^= 1; surucu_tik++; pid_calis(&pid); }
}
