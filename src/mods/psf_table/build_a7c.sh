#!/bin/bash
# Build PsfTable.mod (SMOD v2, auto-on, submenu) for Sony ILCE-7C FW 2.00.
# Usage: bash src/mods/psf_table/build_a7c.sh [OUT_DIR]
set -euo pipefail

D="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$D/../../.." && pwd)"
OUT="${1:-$ROOT/.lab/builds/psf-a7c}"

rm -rf "$OUT"
mkdir -p "$OUT"

CC=arm-linux-gnueabi-gcc
LD=arm-linux-gnueabi-ld
READELF=arm-linux-gnueabi-readelf
OBJDUMP=arm-linux-gnueabi-objdump

abi=(-mcpu=cortex-a5 -mfpu=vfpv3-d16 -mfloat-abi=softfp)
common=(-mthumb "${abi[@]}" -Os -ffreestanding -fno-builtin -nostdlib
        -nostartfiles -fno-stack-protector -fomit-frame-pointer -Wall -Wextra -Werror
        -fpie -fvisibility=hidden -Wno-unused-function -I"$ROOT/src/boot")

LD_SCRIPT="$ROOT/src/mlv2/mod_v2.ld"

# The mist kernels live in one JSON file: regenerate the Q14 constants the
# module carries, so the camera and the offline tool always agree.
python3 "$D/gen_mist_header.py"

"$CC" "${common[@]}" -c "$D/psf_table.c" -o "$OUT/psf.o"

if "$READELF" -rW "$OUT/psf.o" | grep -E "R_ARM_(ABS32|GOT|TARGET1|PLT32|JUMP_SLOT|GLOB_DAT)"; then
    echo "$OUT/psf.o has absolute or GOT relocations; not position-independent" >&2
    exit 1
fi

"$LD" --build-id=none -T "$LD_SCRIPT" "$OUT/psf.o" -o "$OUT/psf.elf"
if "$OBJDUMP" -d "$OUT/psf.elf" | grep -qE "<(memcpy|memset|__aeabi_[a-z]*)>"; then
    echo "Unexpected runtime helper in psf.elf" >&2
    exit 1
fi

"$OBJDUMP" -d "$OUT/psf.elf" > "$OUT/psf.dis"
arm-linux-gnueabi-nm -n "$OUT/psf.elf" > "$OUT/psf.sym"

# No --reloc-layout: the mod resolves nothing at a static address, it only
# uses syscalls and its own bss.
python3 "$ROOT/src/mlv2/pack_smod.py" \
    --elf "$OUT/psf.elf" \
    --name "黑柔" \
    --on psf_life \
    --off psf_life \
    --bss 57872 \
    --auto-on \
    --submenu-item "柔光:1:弱|中|高" \
    --submenu-bss-off 16 \
    --submenu-cfg psf_mist_cfg \
    --out "$OUT/PsfTable.mod" | tee "$OUT/pack.json"

echo "Built $OUT/PsfTable.mod"
