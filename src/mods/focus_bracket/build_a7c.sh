#!/bin/bash
# Build FocusBracket.mod (SMOD v2 + ACTION + RLC1) for Sony ILCE-7C FW 2.00.
# Usage: bash src/mods/focus_bracket/build_a7c.sh [OUT_DIR]
set -euo pipefail

D="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$D/../../.." && pwd)"
OUT="${1:-$ROOT/.lab/builds/fb-a7c}"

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

LAYOUT="$D/reference_layout_ilce7c.txt"
LD_SCRIPT="$ROOT/src/mlv2/mod_v2.ld"

"$CC" "${common[@]}" -c "$D/a7c_focus_bracket.c" -o "$OUT/fb_sm.o"
"$CC" "${common[@]}" -c "$D/a7c_fb_sony_backend.c" -o "$OUT/fb_be.o"
"$CC" "${common[@]}" -c "$D/focus_bracket_mod.c" -o "$OUT/fb_mod.o"

for o in "$OUT/fb_sm.o" "$OUT/fb_be.o" "$OUT/fb_mod.o"; do
    if "$READELF" -rW "$o" | grep -E "R_ARM_(ABS32|GOT|TARGET1|PLT32|JUMP_SLOT|GLOB_DAT)"; then
        echo "$o has absolute or GOT relocations; not position-independent" >&2
        exit 1
    fi
done

"$LD" --build-id=none -T "$LD_SCRIPT" "$OUT/fb_sm.o" "$OUT/fb_be.o" "$OUT/fb_mod.o" -o "$OUT/fb.elf"
if "$OBJDUMP" -d "$OUT/fb.elf" | grep -qE "<(memcpy|memset|__aeabi_[a-z]*)>"; then
    echo "Unexpected runtime helper in fb.elf" >&2
    exit 1
fi

"$OBJDUMP" -d "$OUT/fb.elf" > "$OUT/fb.dis"
arm-linux-gnueabi-nm -n "$OUT/fb.elf" > "$OUT/fb.sym"

python3 "$ROOT/src/mlv2/pack_smod.py" \
    --elf "$OUT/fb.elf" \
    --name "Focus Bracket" \
    --on fb_life \
    --off fb_life \
    --action \
    --bss 256 \
    --reloc-layout "$LAYOUT" \
    --out "$OUT/FocusBracket.mod" | tee "$OUT/pack.json"

echo "Built $OUT/FocusBracket.mod"
