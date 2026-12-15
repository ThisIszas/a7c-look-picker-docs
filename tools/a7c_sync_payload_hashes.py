# -*- coding: utf-8 -*-
"""Re-pin the deploy tool payload hashes from the files on disk.

The deploy tool pins the size and the SHA-256 of every payload it may write,
so that a payload changed after the review is caught instead of silently
shipped. Keeping those pins in sync by hand is a footgun - it bit this
project twice - so this script rewrites them and prints what changed.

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
    if ''"%s"'' % auto_sha not in tool:
        anchor = "FLASH_AUTOEXEC_KNOWN_SHA256 = (\n"
        if anchor not in tool:
            print("NO KNOWN SHA LIST")
            return 1
        tool = tool.replace(
            anchor,
            anchor + '    "%s",  # V5.0 entry (re-pinned by a7c_sync_payload_hashes.py)\n' % auto_sha,
        )
        changed.append("FLASH_AUTOEXEC_KNOWN_SHA256")

    lines = []
    for rel in sorted(PAYLOADS):
        lines.append("%s  %s" % (sha256(REL / rel), rel))
    extra = REL / MANIFEST_EXTRA
    if extra.is_file():
        lines.append("%s  %s" % (sha256(extra), MANIFEST_EXTRA))
    manifest = "\n".join(sorted(lines)) + "\n"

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
    TOOL.write_text(tool, encoding="utf-8", newline="\n")
    MANIFEST.write_text(manifest, encoding="utf-8", newline="\n")
    print("pins rewritten")
    return 0


if __name__ == "__main__":
    sys.exit(main())
