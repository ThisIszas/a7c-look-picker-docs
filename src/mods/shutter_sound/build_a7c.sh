#!/bin/bash
# Build ShutterSound.mod (SMOD v2, relocatable) for Sony ILCE-7C FW 2.00.
# Usage: bash src/mods/shutter_sound/build_a7c.sh [OUT_DIR]
set -euo pipefail

D="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$D/../../.." && pwd)"
OUT="${1:-$ROOT/.lab/builds/ss-a7c}"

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

# viewUnified2.so + 0x47ca2c (reference base 0x155e6000) and its original 8 bytes.
HOOK_TARGET=0x15a62a2c
ORIG_BYTES=2de9f041054600af14200021
LAYOUT="$D/reference_layout_ilce7c.txt"
LD_SCRIPT="$ROOT/src/mlv2/mod_v2.ld"

"$CC" "${common[@]}" -c "$D/shutter_sound.c" -o "$OUT/ss.o"
"$CC" "${common[@]}" -c "$D/shutter_sound_trampoline.S" -o "$OUT/ss_tramp.o"

for o in "$OUT/ss.o" "$OUT/ss_tramp.o"; do
    if "$READELF" -rW "$o" | grep -E "R_ARM_(ABS32|GOT|TARGET1|PLT32|JUMP_SLOT|GLOB_DAT)"; then
        echo "$o has absolute or GOT relocations; not position-independent" >&2
        exit 1
    fi
done

"$LD" --build-id=none -T "$LD_SCRIPT" "$OUT/ss.o" "$OUT/ss_tramp.o" -o "$OUT/ss.elf"
if "$OBJDUMP" -d "$OUT/ss.elf" | grep -qE "<(memcpy|memset|__aeabi_[a-z]*)>"; then
    echo "Unexpected runtime helper in ss.elf" >&2
    exit 1
fi

"$OBJDUMP" -d "$OUT/ss.elf" > "$OUT/ss.dis"
arm-linux-gnueabi-nm -n "$OUT/ss.elf" > "$OUT/ss.sym"

python3 "$ROOT/src/mlv2/pack_smod.py" \
    --elf "$OUT/ss.elf" \
    --name "Shutter Sound" \
    --on ss_life \
    --off ss_life \
    --bss 256 \
    --hook "${HOOK_TARGET}:${ORIG_BYTES}:ss_shutter_trampoline" \
    --reloc-layout "$LAYOUT" \
    --out "$OUT/ShutterSound.mod" | tee "$OUT/pack.json"

echo "Built $OUT/ShutterSound.mod"