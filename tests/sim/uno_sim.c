/* Uno yazılımını simavr'da çalıştırır; D4'e DHT22, D5'e DS18B20, I2C'ye MPU6050 (0x68) ve 0x23 bağlar.
 * gcc uno_sim.c -o uno_sim -lsimavr -lelf ; ./uno_sim fw.elf saniye [S-gönderme anı] */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <simavr/sim_avr.h>
#include <simavr/sim_elf.h>
#include <simavr/avr_ioport.h>
#include <simavr/avr_twi.h>
#include <simavr/avr_uart.h>
#include <simavr/avr_adc.h>

static avr_t *avr;
static double us(void) { return avr->cycle * 1e6 / avr->frequency; }

typedef struct { int pin, last, mlow; double tfall, trise; avr_irq_t *irq; } Hat;

/* --- DHT22: %48.3, -5.2 C --- */
static double dt[90]; static int dn, di; static int dht_low;
static void dht_plan(double t) {
  uint8_t b[5] = {483 >> 8, 483 & 255, 0x80, 52, 0}; b[4] = b[0] + b[1] + b[2] + b[3];
  dn = di = 0; t += 30; dt[dn++] = t; t += 80; dt[dn++] = t; t += 80;
  for (int i = 0; i < 40; i++) { dt[dn++] = t; t += 50; dt[dn++] = t; t += (b[i / 8] >> (7 - i % 8)) & 1 ? 70 : 26; }
  dt[dn++] = t; dt[dn++] = t + 50;
}
/* --- DS18B20: 23.4375 C --- */
static uint8_t crc8(const uint8_t *d, int n) { uint8_t c = 0; while (n--) { uint8_t b = *d++; for (int i = 0; i < 8; i++, b >>= 1) c = ((c ^ b) & 1) ? (c >> 1) ^ 0x8C : c >> 1; } return c; }
static uint8_t rom[8] = {0x28, 1, 2, 3, 4, 5, 6}, sp[9] = {0x77, 0x01, 0x4B, 0x46, 0x7F, 0xFF, 0x0C, 0x10};
static double ds_from, ds_to; static uint8_t in; static int nin, nout, have, conv; static uint8_t *out;

static void step_line(Hat *h, int devlow, int *mfall, int *mrise) {
  int ml = (avr->data[0x2A] >> h->pin & 1) && !(avr->data[0x2B] >> h->pin & 1);
  *mfall = ml && !h->mlow; *mrise = !ml && h->mlow;
  if (*mfall) h->tfall = us();
  if (*mrise) h->trise = us();
  h->mlow = ml;
  avr_raise_irq(h->irq, !(ml || devlow));
}

/* --- I2C --- */
static avr_irq_t *twi; static uint8_t sel, reg; static int first;
static void twi_hook(struct avr_irq_t *irq, uint32_t v, void *p) {
  avr_twi_msg_irq_t m; m.u.v = v;
  if (m.u.twi.msg & TWI_COND_STOP) sel = 0;
  if (m.u.twi.msg & TWI_COND_START) {
    uint8_t a = m.u.twi.addr >> 1; sel = 0;
    if (a == 0x68 || a == 0x23) { sel = m.u.twi.addr | 1; first = 1; avr_raise_irq(twi + TWI_IRQ_INPUT, avr_twi_irq_msg(TWI_COND_ACK, m.u.twi.addr, 1)); }
  }
  if (!sel) return;
  if (m.u.twi.msg & TWI_COND_WRITE) { avr_raise_irq(twi + TWI_IRQ_INPUT, avr_twi_irq_msg(TWI_COND_ACK, sel, 1)); if (first) reg = m.u.twi.data; first = 0; }
  if (m.u.twi.msg & TWI_COND_READ) avr_raise_irq(twi + TWI_IRQ_INPUT, avr_twi_irq_msg(TWI_COND_READ, sel, reg == 0x75 ? 0x68 : 0));
}
static void uart_out(struct avr_irq_t *irq, uint32_t v, void *p) { putchar(v); }

int main(int c, char **v) {
  elf_firmware_t f = {0};
  if (elf_read_firmware(v[1], &f)) return 2;
  avr = avr_make_mcu_by_name("atmega328p"); avr_init(avr); f.frequency = 16000000; avr_load_firmware(avr, &f);
  avr->vcc = avr->avcc = 5000;
  rom[7] = crc8(rom, 7); sp[8] = crc8(sp, 8);
  Hat d = {4}, s = {5};
  d.irq = avr_io_getirq(avr, AVR_IOCTL_IOPORT_GETIRQ('D'), 4); s.irq = avr_io_getirq(avr, AVR_IOCTL_IOPORT_GETIRQ('D'), 5);
  twi = avr_alloc_irq(&avr->irq_pool, 0, TWI_IRQ_COUNT, (const char *[]){"i", "o", "s"});
  avr_irq_register_notify(twi + TWI_IRQ_OUTPUT, twi_hook, 0);
  avr_connect_irq(twi + TWI_IRQ_INPUT, avr_io_getirq(avr, AVR_IOCTL_TWI_GETIRQ(0), TWI_IRQ_INPUT));
  avr_connect_irq(avr_io_getirq(avr, AVR_IOCTL_TWI_GETIRQ(0), TWI_IRQ_OUTPUT), twi + TWI_IRQ_OUTPUT);
  /* I2C hattının pull-up dirençleri */
  avr_raise_irq(avr_io_getirq(avr, AVR_IOCTL_IOPORT_GETIRQ('C'), 4), 1); avr_raise_irq(avr_io_getirq(avr, AVR_IOCTL_IOPORT_GETIRQ('C'), 5), 1);
  uint32_t fl = 0; avr_ioctl(avr, AVR_IOCTL_UART_GET_FLAGS('0'), &fl); fl &= ~AVR_UART_FLAG_STDIO; avr_ioctl(avr, AVR_IOCTL_UART_SET_FLAGS('0'), &fl);
  avr_irq_register_notify(avr_io_getirq(avr, AVR_IOCTL_UART_GETIRQ('0'), UART_IRQ_OUTPUT), uart_out, 0);
  avr_raise_irq(avr_io_getirq(avr, AVR_IOCTL_ADC_GETIRQ, ADC_IRQ_ADC0), 1650);
  double end = atof(v[2]) * 1e6, ts = c > 3 ? atof(v[3]) * 1e6 : -1;
  while (us() < end) {
    int st = avr_run(avr); if (st == cpu_Done || st == cpu_Crashed) return 3;
    if (ts > 0 && us() > ts) { ts = -1; avr_raise_irq(avr_io_getirq(avr, AVR_IOCTL_UART_GETIRQ('0'), UART_IRQ_INPUT), 'S'); }
    int mf, mr; double t = us();
    while (di < dn && t >= dt[di]) { dht_low = !(di & 1); di++; }
    step_line(&d, dht_low, &mf, &mr);
    if (mr && t - d.tfall > 1000) dht_plan(t);
    step_line(&s, t >= ds_from && t < ds_to, &mf, &mr);
    if (mf && out && nout) { int b = out[have / 8] >> (have % 8) & 1; if (!b) { ds_from = t; ds_to = t + 30; } have++; if (!--nout) out = 0; else continue; }
    else if (mr) {
      double w = t - s.tfall;
      if (w > 400) { ds_from = t + 30; ds_to = t + 150; in = nin = 0; out = 0; nout = 0; }
      else if (!out) {
        in = in >> 1 | (w < 15 ? 0x80 : 0);
        if (++nin == 8) { nin = 0; have = 0;
          if (in == 0x33) { out = rom; nout = 64; } else if (in == 0x44) conv = 1; else if (in == 0xBE && conv) { out = sp; nout = 72; } }
      }
    }
  }
  return 0;
}
