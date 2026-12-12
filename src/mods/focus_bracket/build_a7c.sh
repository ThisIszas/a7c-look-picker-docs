#!/bin/bash
# Build FocusBracket.mod (SMOD v2 + SUBMENU + RLC1) for Sony ILCE-7C FW 2.00.
# The parameter panel is the core's nested submenu (SMNU): the mod has no --action,
# so pressing it in the Mods page opens the panel instead of running right away.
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

# The panel rows, in the order the core renders them. The default indexes must
# match FB_DEF_* in focus_bracket_mod.c: the core only pushes the table into the
# bss when a row changes, so the mod starts from the same values.
#   row 0  张数  5 / 8 / 10 / 15 / 20 / 30
#   row 1  步进  1 / 2 / 3 / 5 / 6
#   row 2  延迟  1.5 / 2 / 3 / 5 / 8 seconds
#   row 3  拍摄  待机 / 开始   - the trigger, LAST: the user sets the
#         parameters first and shoots last
# Four parameter rows on purpose: 2 (Back + Mod Status) + 4 = 6 rows = exactly
# one page, so the panel never has to be paged.
# 76 = FB_SUB_OFF: magic (4) + status (72) in the bss area.
python3 "$ROOT/src/mlv2/pack_smod.py" \
    --elf "$OUT/fb.elf" \
    --name "对焦包围" \
    --on fb_life \
    --off fb_life \
    --bss 256 \
    --reloc-layout "$LAYOUT" \
    --submenu-item "张数:2:5|8|10|15|20|30" \
    --submenu-item "步进:3:1|2|3|5|6" \
    --submenu-item "延迟:2:1.5|2|3|5|8" \
    --submenu-item "拍摄:0:待机|开始" \
    --submenu-bss-off 76 \
    --submenu-cfg fb_cfg \
    --out "$OUT/FocusBracket.mod" | tee "$OUT/pack.json"

echo "Built $OUT/FocusBracket.mod"
