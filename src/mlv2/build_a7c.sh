#!/bin/bash
# Build Mod Loader v2 for Sony ILCE-7C (alpha7C) FW 2.00 (39119_05.2021111501).
# Usage: bash src/mlv2/build_a7c.sh [OUT_DIR]
set -euo pipefail

D="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$D/../.." && pwd)"
OUT="${1:-$ROOT/.lab/builds/mlv2-a7c}"

rm -rf "$OUT"
mkdir -p "$OUT"

CC=arm-linux-gnueabi-gcc
LD=arm-linux-gnueabi-ld
READELF=arm-linux-gnueabi-readelf
OBJDUMP=arm-linux-gnueabi-objdump
STRIP=arm-linux-gnueabi-strip

abi=(-mcpu=cortex-a5 -mfpu=vfpv3-d16 -mfloat-abi=softfp)
common=(-mthumb "${abi[@]}" -Os -ffreestanding -fno-builtin -nostdlib
        -nostartfiles -fno-stack-protector -fomit-frame-pointer -Wall -Wextra -Werror
        -Wno-unused-parameter)
target_defs=(-DMLV2_TARGET_A7C=1)

# 1. Shim (linked twice so package.py records viewUnified2.so & libtestcmd.so relocations).
sed -e 's/0x05662800/0x05663800/' -e 's/0x05663000/0x05664000/' "$D/shim.ld" > "$OUT/shim-reloc.ld"
RELOC_SHIM=0x05663800u
RELOC_VIEW=0x155f6000u

"$CC" "${common[@]}" "${target_defs[@]}" -fno-pic -Wl,--build-id=none -T "$D/shim.ld" \
    "$D/shim.c" "$D/mlv2_trampoline.S" -o "$OUT/shim.elf"
"$CC" "${common[@]}" "${target_defs[@]}" -fno-pic -Wl,--build-id=none -T "$OUT/shim-reloc.ld" \
    -DMLV2_SHIM_ADDR="$RELOC_SHIM" -DMLV2_VIEW_BASE="$RELOC_VIEW" \
    "$D/shim.c" "$D/mlv2_trampoline.S" -o "$OUT/shim-reloc.elf"

# 2. Core (position-independent Thumb image, zero absolute/GOT relocations).
"$CC" "${common[@]}" "${target_defs[@]}" -fpie -fvisibility=hidden -c "$D/core.c" -o "$OUT/core.o"
"$CC" "${common[@]}" "${target_defs[@]}" -fpie -fvisibility=hidden -c "$D/mlv2_mtl.S" -o "$OUT/core_mtl.o"
for obj in "$OUT/core.o" "$OUT/core_mtl.o"; do
    if "$READELF" -rW "$obj" | grep -E "R_ARM_(ABS32|GOT|TARGET1|PLT32|JUMP_SLOT|GLOB_DAT)"; then
        echo "$obj has absolute or GOT relocations; it would not be position-independent" >&2
        exit 1
    fi
done
"$LD" --build-id=none -T "$D/core.ld" "$OUT/core.o" "$OUT/core_mtl.o" -o "$OUT/core.elf" \
    "$("$CC" -mthumb "${abi[@]}" -print-libgcc-file-name)"

for f in "$OUT/shim.elf" "$OUT/core.elf"; do
    if "$OBJDUMP" -d "$f" | grep -qE "<(memcpy|memset|__aeabi_[a-z]*div[a-z]*)>"; then
        echo "Unexpected runtime helper in $f" >&2
        exit 1
    fi
done

python3 "$D/package.py" "$OUT" --target a7c

# 3. On-camera guard (static ARM binary, Cortex-A5 softfp).
"$CC" -static -O2 -Wall -Wextra -Werror "${abi[@]}" \
    "${target_defs[@]}" "$D/mlv2_guard.c" -o "$OUT/mlv2_guard_arm"

# 4. Compact dynamic guard (< 32 KiB for 1 MiB /tmp_bt) if extracted FW 2.00 libc-2.11.2.so is present.
LIBC_FW200="$ROOT/.lab/bins/libc-2.11.2.so"
if [[ -f "$LIBC_FW200" ]]; then
    "$CC" -O2 -Wall -Wextra -Werror "${abi[@]}" \
        -nostdlib -fno-stack-protector \
        -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=0 -U_TIME_BITS -D_TIME_BITS=32 \
        -U_FILE_OFFSET_BITS -D_FILE_OFFSET_BITS=32 \
        "${target_defs[@]}" \
        -Wl,-e,_start,-z,defs,-z,max-page-size=4096,--dynamic-linker=/lib/ld-linux.so.3,--build-id=none,--hash-style=both \
        "$D/probe_start.S" "$D/mlv2_guard.c" \
        "$LIBC_FW200" -lgcc \
        -o "$OUT/mlv2_guard_compact.elf"
    "$STRIP" -s "$OUT/mlv2_guard_compact.elf"
fi

# 4b. Custom beep sound hook (compact dynamic, same libc recipe as the guard).
#      Patches the live im.elf beep table so the camera loads our own PCM file.
if [[ -f "$LIBC_FW200" ]]; then
    "$CC" -O2 -Wall -Wextra -Werror "${abi[@]}"         -nostdlib -fno-stack-protector         -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=0 -U_TIME_BITS -D_TIME_BITS=32         -U_FILE_OFFSET_BITS -D_FILE_OFFSET_BITS=32         "${target_defs[@]}"         -Wl,-e,_start,-z,defs,-z,max-page-size=4096,--dynamic-linker=/lib/ld-linux.so.3,--build-id=none,--hash-style=both         "$D/probe_start.S" "$D/a7c_soundhook.c"         "$LIBC_FW200" -lgcc         -o "$OUT/a7c_soundhook_compact.elf"
    "$STRIP" -s "$OUT/a7c_soundhook_compact.elf"
fi

# 5. SMOD v2 test mods for Unicorn harness and live QEMU smoke testing.
"$CC" "${common[@]}" -fpie -fvisibility=hidden -c "$D/test_mod.c" -o "$OUT/test_mod.o"
"$LD" --build-id=none -T "$D/mod_v2.ld" "$OUT/test_mod.o" -o "$OUT/test_mod.elf"

python3 "$D/pack_smod.py" --elf "$OUT/test_mod.elf" --name "Test Mod" --on t_life --off t_life \
    --hook 0x33000100:2de9f04788b04ff014080122:t_hook --out "$OUT/TestMod.mod" > /dev/null
python3 "$D/pack_smod.py" --elf "$OUT/test_mod.elf" --name "USB Streaming Test" --on t_life --off t_life \
    --action --out "$OUT/ActionTest.mod" > /dev/null
python3 "$D/pack_smod.py" --elf "$OUT/test_mod.elf" --name "Submenu Test" --on t_life --off t_life \
    --bss 16 --submenu-bss-off 4 --submenu-cfg t_cfg \
    --hook 0x33000100:2de9f04788b04ff014080122:t_hook \
    --submenu-item "Binning Mode:0:2x2 Bayer|2x2 Mono|Sensor Only" \
    --submenu-item "Photon Gain:0:+2 EV (4x)|+1 EV (2x)|+0 EV (1x)" \
    --submenu-item "Spatial Kernel:1:Binomial|Box Sum" \
    --submenu-item "ARW Output:0:16-bit Uncomp|14-bit cRAW" \
    --submenu-item "FD Conv Gain:0:Force HCG|Stock Auto|Force LCG" \
    --out "$OUT/SubmenuTest.mod" > /dev/null

ls -lh "$OUT"
