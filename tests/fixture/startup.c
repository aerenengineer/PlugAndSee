#include <stdint.h>
extern uint32_t _sidata, _sdata, _edata, _sbss, _ebss;
int main(void);
void Reset(void) {
  uint32_t *s = &_sidata, *d = &_sdata;
  while (d < &_edata) *d++ = *s++;
  for (d = &_sbss; d < &_ebss; ) *d++ = 0;
  main();
}
__attribute__((section(".isr"), used)) void *const vektor[16] = {(void *)0x20010000, (void *)Reset};
const uint8_t dolgu[600] __attribute__((used)) = {1, 2, 3};
