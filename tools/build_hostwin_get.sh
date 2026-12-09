#!/bin/bash
# Build the guest-side hostwin_get helper for the a7c emulator.
#
# The emulator maps a 16 MiB host file at PA 0x50000000 (machine option
# hostwin=FILE, set by run.sh from A7C_HOSTWIN).  The guest helper maps that
# window through /dev/mem and copies the payload out; moddev.py uses it to push
# the loader and the mods into the guest in a second instead of minutes over
# the serial console.
#
# The serial fallback floods the camera serial console for minutes and the
# camera app stops reacting to keys afterwards (measured 2026-12-09), so this
# helper is what makes "install, then press MENU" work at all.
#
# Usage:  bash build_hostwin_get.sh [EMULATOR_DIR]
#         EMULATOR_DIR defaults to /root/a7c-emulator (the WSL tree)
set -euo pipefail
EMU="${1:-/root/a7c-emulator}"
SRC="$EMU/tools/hostwin_get.c"
OUT="$EMU/tools/hostwin_get"

if [ ! -f "$SRC" ]; then
    echo "ERROR: $SRC not found (pass the emulator dir as $1)" >&2
    exit 1
fi

CC=arm-linux-gnueabi-gcc
command -v "$CC" >/dev/null || { echo "ERROR: $CC not found (apt install gcc-arm-linux-gnueabi)" >&2; exit 1; }

"$CC" -marm -march=armv5te -Os -static -nostdlib -ffreestanding \
    -fno-builtin -o "$OUT" "$SRC"

ls -l "$OUT"
echo "attributes (must NOT list Tag_ABI_VFP_args / NEON):"
arm-linux-gnueabi-readelf -A "$OUT" | sed -n "1,20p"
echo
echo "built: $OUT"
