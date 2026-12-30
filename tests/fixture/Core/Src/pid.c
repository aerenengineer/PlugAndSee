#include "pid.h"
static uint8_t yerel;              /* main.c ile aynı isim: ayırt edilmeli */
void pid_calis(Pid *p) { p->ic.hata--; yerel++; }
