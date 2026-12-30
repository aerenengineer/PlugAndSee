#include <stdint.h>
typedef struct { float kp, ki; struct { int32_t hata; uint8_t bayrak; } ic; uint32_t bit1 : 1; } Pid;
