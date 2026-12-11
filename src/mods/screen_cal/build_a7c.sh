#!/bin/bash
# Build ScreenCal.mod (SMOD v2 + ACTION) for Sony ILCE-7C FW 2.00.
# Usage: bash src/mods/screen_cal/build_a7c.sh [OUT_DIR]
set -euo pipefail

D="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$D/../../.." && pwd)"
OUT="${1:-$ROOT/.lab/builds/sc-a7c}"

rm -rf "$OUT"
mkdir -p "$OUT"

CC=arm-linux-gnueabi-gcc
LD=arm-linux-gnueabi-ld
READELF=arm-linux-gnueabi-readelf
OBJDUMP=arm-linux-gnueabi-objdump

abi=(-mcpu=cortex-a5 -mfpu=vfpv3-d16 -mfloat-abi=softfp)
common=(-mthumb "${abi[@]}" -Os -ffreestanding -fno-builtin -nostdlib
        -nostartfiles -fno-stack-protector -fomit-frame-pointer -Wall -Wextra -Werror
        -fpie -fvisibility=hidden)

LD_SCRIPT="$ROOT/src/mlv2/mod_v2.ld"

"$CC" "${common[@]}" -c "$D/screen_cal.c" -o "$OUT/sc.o"

if "$READELF" -rW "$OUT/sc.o" | grep -E "R_ARM_(ABS32|GOT|TARGET1|PLT32|JUMP_SLOT|GLOB_DAT)"; then
    echo "$OUT/sc.o has absolute or GOT relocations; not position-independent" >&2
    exit 1
fi

"$LD" --build-id=none -T "$LD_SCRIPT" "$OUT/sc.o" -o "$OUT/sc.elf"
if "$OBJDUMP" -d "$OUT/sc.elf" | grep -qE "<(memcpy|memset|__aeabi_[a-z]*)>"; then
    echo "Unexpected runtime helper in sc.elf" >&2
    exit 1
fi

"$OBJDUMP" -d "$OUT/sc.elf" > "$OUT/sc.dis"
arm-linux-gnueabi-nm -n "$OUT/sc.elf" > "$OUT/sc.sym"

# No --reloc-layout: the mod resolves libBizFw.so at runtime out of
# /proc/self/maps, so it carries no static library addresses.
python3 "$ROOT/src/mlv2/pack_smod.py" \
    --elf "$OUT/sc.elf" \
    --name "Screen Cal" \
    --on sc_life \
    --off sc_life \
    --action \
    --bss 256 \
    --out "$OUT/ScreenCal.mod" | tee "$OUT/pack.json"

echo "Built $OUT/ScreenCal.mod"
