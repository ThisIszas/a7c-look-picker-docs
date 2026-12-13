# -*- coding: utf-8 -*-
"""Re-pin the deploy tool payload hashes from the files on disk.

The deploy tool pins the size and the SHA-256 of every payload it may write,
so that a payload changed after the review is caught instead of silently
shipped. Keeping those pins in sync by hand is a footgun - it bit this
project three times - so this script rewrites them and prints what changed.

Usage: python3 tools/a7c_sync_payload_hashes.py [--apply]
Without --apply it only reports the differences.
"""
import hashlib
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REL = REPO / "release" / "beta-stage1-ram"
TOOL = REL / "deploy_a7c_beta.py"
MANIFEST = REL / "MANIFEST.sha256"

# rel_src -> (camera_dest, mode)
PAYLOADS = {
    "payloads/01_loader/mlv2_guard_compact.elf": ("/tmp_bt/mlv2_guard", "700"),
    "payloads/01_loader/mlv2.req": ("/tmp_bt/mlv2.req", "644"),
    "payloads/01_loader/core.bin": ("/tmp_bt/mlv2/core.bin", "644"),
    "payloads/01_loader/a7c_soundhook_compact.elf": ("/tmp_bt/a7c_soundhook", "700"),
    "payloads/02_mods/MenuTouchFull.mod": ("/tmp_bt/mods/MenuTouchFull.mod", "644"),
    "payloads/02_mods/AspectCrop.mod": ("/tmp_bt/mods/AspectCrop.mod", "644"),
    "payloads/02_mods/ShutterSound.mod": ("/tmp_bt/mods/ShutterSound.mod", "644"),
    "payloads/02_mods/FocusBracket.mod": ("/tmp_bt/mods/FocusBracket.mod", "644"),
    "payloads/02_mods/ScreenCal.mod": ("/tmp_bt/mods/ScreenCal.mod", "644"),
    "payloads/02_mods/LookPicker.mod": ("/tmp_bt/mods/LookPicker.mod", "644"),
    "payloads/03_lut_kernel/zvc_fl4.ko": ("/tmp_bt/zvc_fl4.ko", "644"),
    "payloads/03_lut_kernel/zvc_ctl.elf": ("/tmp_bt/zvc_ctl", "700"),
    "payloads/01_loader/a7c-v50.tar": ("/tmp_bt/a7c-v50.tar", "644"),
    "payloads/01_loader/a7c-v50-start.sh": ("/tmp_bt/a7c-v50-start.sh", "644"),
    "payloads/01_loader/autoexec.v50.sh": ("/tmp_bt/autoexec.v50.sh", "644"),
}

FLASH_CONSTS = {
    "FLASH_V50_TAR_SHA256": "payloads/01_loader/a7c-v50.tar",
    "FLASH_V50_START_SHA256": "payloads/01_loader/a7c-v50-start.sh",
    "FLASH_AUTOEXEC_V50_SHA256": "payloads/01_loader/autoexec.v50.sh",
}

MANIFEST_EXTRA = "payloads/03_lut_kernel/NOTICE_MIT.txt"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_manifest() -> str:
    # The manifest covers the whole shipped tree, not just the payload files:
    # keep every path the current manifest lists (and that still exists on
    # disk), then add the payload paths and the notice. Only the hashes are
    # rewritten, the file list is preserved.
    paths = set(PAYLOADS)
    if MANIFEST.is_file():
        for line in MANIFEST.read_text(encoding="utf-8").splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2:
                paths.add(parts[1].strip())
    extra = REL / MANIFEST_EXTRA
    if extra.is_file():
        paths.add(MANIFEST_EXTRA)
    lines = []
    for rel in sorted(paths):
        fp = REL / rel
        if not fp.is_file():
            print("MANIFEST PATH GONE %s" % rel)
            continue
        lines.append("%s  %s" % (sha256(fp), rel))
    return chr(10).join(lines) + chr(10)


def main() -> int:
    apply = "--apply" in sys.argv
    tool = TOOL.read_text(encoding="utf-8")
    changed = []

    for rel, (dest, mode) in PAYLOADS.items():
        p = REL / rel
        if not p.is_file():
            print("MISSING %s" % rel)
            return 1
        size = p.stat().st_size
        digest = sha256(p)
        pat = re.compile(
            r'(rel_src="%s",\n        camera_dest="%s",\n        mode="%s",\n        )'
            r'expected_bytes=\d+,\n        expected_sha256="[0-9a-f]+"'
            % (re.escape(rel), re.escape(dest), re.escape(mode)),
        )
        m = pat.search(tool)
        if not m:
            print("NO PIN BLOCK for %s" % rel)
            return 1
        new = m.group(1) + 'expected_bytes=%d,\n        expected_sha256="%s"' % (size, digest)
        if m.group(0) != new:
            changed.append(rel)
            tool = tool[:m.start()] + new + tool[m.end():]

    for const, rel in FLASH_CONSTS.items():
        digest = sha256(REL / rel)
        pat = re.compile(r'(%s = )"[0-9a-f]+"' % re.escape(const))
        m = pat.search(tool)
        if not m:
            print("NO CONST %s" % const)
            return 1
        new = m.group(1) + '"%s"' % digest
        if m.group(0) != new:
            changed.append(const)
            tool = tool[:m.start()] + new + tool[m.end():]

    # The boot entry hash list has to learn the new autoexec image, otherwise
    # the tool refuses to overwrite an entry it has written before.
    auto_sha = sha256(REL / "payloads/01_loader/autoexec.v50.sh")
    # The check has to look at the whitelist block only: the same digest also
    # shows up in the FLASH_AUTOEXEC_V50_SHA256 constant, and matching that
    # one would silently skip the whitelist entry.
    list_start = tool.index("FLASH_AUTOEXEC_KNOWN_SHA256 = (")
    list_end = tool.index(")", list_start)
    known_block = tool[list_start:list_end]
    if auto_sha not in known_block:
        anchor = "FLASH_AUTOEXEC_KNOWN_SHA256 = (\n"
        if anchor not in tool:
            print("NO KNOWN SHA LIST")
            return 1
        tool = tool.replace(
            anchor,
            anchor + '    "%s",  # V5.0 entry (re-pinned by a7c_sync_payload_hashes.py)\n' % auto_sha,
        )
        changed.append("FLASH_AUTOEXEC_KNOWN_SHA256")

    manifest = build_manifest()

    old_manifest = MANIFEST.read_text(encoding="utf-8")
    if old_manifest != manifest:
        changed.append("MANIFEST.sha256")

    if not changed:
        print("All pins already match the files on disk.")
        return 0
    print("changed: %s" % ", ".join(changed))
    if not apply:
        print("(dry run, pass --apply to write)")
        return 0
    TOOL.write_text(tool, encoding="utf-8", newline=chr(10))
    # The manifest lists the deploy tool itself, so it has to be hashed after
    # the tool was rewritten.
    MANIFEST.write_text(build_manifest(), encoding="utf-8", newline=chr(10))
    print("pins rewritten")
    return 0


if __name__ == "__main__":
    sys.exit(main())
