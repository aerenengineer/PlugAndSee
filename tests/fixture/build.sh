#!/bin/sh
# Gerekli: arm-none-eabi-gcc
cd "$(dirname "$0")" && arm-none-eabi-gcc -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard -g3 -Og \
  -ffunction-sections -fdata-sections -fno-tree-loop-distribute-patterns -nostdlib -T link.ld \
  -ffile-prefix-map="$PWD"=. -Wl,-Map=fw.map startup.c Core/Src/main.c Core/Src/pid.c Drivers/drv.c -o fw.elf
