#!/bin/bash
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
PRISM_ROOT="${PRISM_ROOT:?Set PRISM_ROOT to a checkout containing tools/research/pack_mod_v2.py}"
if [[ ! -f "$PRISM_ROOT/tools/research/pack_mod_v2.py" ]]; then
  echo "PRISM_ROOT does not contain the SMOD v2 packer" >&2
  exit 1
fi
OUT="${1:-$HERE/SoftSkinMenu.mod}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

clang --target=armv7a-linux-gnueabi -mthumb -mcpu=cortex-a5 -mfloat-abi=soft \
  -Os -ffreestanding -fno-builtin -nostdlib -fno-stack-protector \
  -fomit-frame-pointer -fvisibility=hidden -fpic -Wall -Wextra -Werror \
  -c "$HERE/soft_skin_menu.c" -o "$TMP/soft_skin_menu.o"
clang --target=armv7a-linux-gnueabi -fuse-ld=lld -nostdlib -static \
  -Wl,--build-id=none -Wl,-e,soft_skin_on \
  -Wl,-T,"$PRISM_ROOT/tools/native_camera/mlv2/mod_v2.ld" \
  "$TMP/soft_skin_menu.o" -o "$TMP/soft_skin_menu.elf"

cd "$PRISM_ROOT"
python3 -m tools.research.pack_mod_v2 --elf "$TMP/soft_skin_menu.elf" \
  --name 'Soft Skin Menu' --on soft_skin_on --off soft_skin_off \
  --reloc-layout "$HERE/reference_layout.txt" --out "$OUT"
