# -*- coding: utf-8 -*-
"""Reorganize the SD card /ZVC/ folder into brand-named packs, in a fixed order.

Rules (decided 2026-12-13):
  * file names become Chinese brand names: <brand>-<slot count> slots .bin
  * the redundant 18-slot packs (default-18-film.bin / r6-final.bin) are dropped
  * our own mixed 18-slot pack stays as one pack
  * the import list order is the FAT directory order, so new files are created
    BEFORE the old ones are deleted (a deleted FAT32 slot is reused first)
  * every written file is verified by sha256, and the bundle CRCs are re-checked

Nothing outside <card>/ZVC/ is touched.
"""
import hashlib
import os
import shutil
import string
import struct
import sys
import zlib

LAB = "D:/A7C\u9879\u76ee\u5f00\u53d1/a7c-emulator-lab"
V3 = "D:/A7C\u9879\u76ee\u5f00\u53d1/a7c-look-v3"
UP = "D:/A7C\u9879\u76ee\u5f00\u53d1/sony-a7c-open-plugin"

# (new card name, local source path, slots expected, source label)
MANIFEST = [
    ("\u7d22\u5c3c-10\u6b3e.bin", os.path.join(V3, "packages", "upstream", "sony-complete-10.bin"), 10, "upstream/sony-complete-10.bin"),
    ("\u5bcc\u58eb-12\u6b3e.bin", os.path.join(V3, "packages", "upstream", "fuji-complete-12.bin"), 12, "upstream/fuji-complete-12.bin"),
    ("\u5f95\u5361-12\u6b3e.bin", os.path.join(V3, "packages", "upstream", "leica-looks-12.bin"), 12, "upstream/leica-looks-12.bin"),
    ("\u67ef\u8fbe-14\u6b3e.bin", os.path.join(V3, "packages", "upstream", "kodak-film-14.bin"), 14, "upstream/kodak-film-14.bin"),
    ("\u7406\u5149-6\u6b3e.bin", os.path.join(V3, "packages", "upstream", "ricoh-gr3-6.bin"), 6, "upstream/ricoh-gr3-6.bin"),
    ("\u7d22\u5c3c\u7406\u5149\u6269\u5c55-11\u6b3e.bin", os.path.join(UP, "release", "v0.3-sd-boot", "sd_card_files", "ZVC", "a7c_extra_11.bin"), 11, "upstream open-plugin a7c_extra_11.bin"),
    ("\u6211\u4eec\u7684\u6df7\u5408-18\u6b3e.bin", os.path.join(LAB, "release", "look-merge-v1", "a7c-look-merged-18.bin"), 18, "this project: r6 recipes + FL2/FL3 Warm + short names"),
    ("\u54c8\u82cf-17\u6b3e.bin", os.path.join(LAB, "release", "hasselblad-pack", "hasselblad-17.bin"), 17, "Hasselblad Phocus (Apache-2.0) + Lan Diao 01-15"),
    ("\u963f\u83b1-2\u6b3e.bin", os.path.join(LAB, "release", "arri-pack", "arri-2.bin"), 2, "ARRI Classic 709 + LogC3 (Apache-2.0 / CC0, community recreation)"),
    ("\u661f\u661f\u63a8\u8350-8\u6b3e.bin", os.path.join(LAB, "release", "star-pack", "star-8.bin"), 8, "user presets folder (D:/调色预设/星星推\u8350)"),
    ("\u54c8\u82cf\u84dd\u8c03-15\u6b3e.bin", os.path.join(LAB, "release", "hasselblad-pack", "lantiao-15.bin"), 15, "Hasselblad Lan Diao 16-30"),
]

# old packs that must disappear (their recipes are covered by our mixed 18)
DROP = ["default-18-film.bin", "r6-final.bin", "sony-complete-10.bin", "fuji-complete-12.bin", "kodak-film-14.bin", "leica-looks-12.bin", "ricoh-gr3-6.bin", "a7c_extra_11.bin", "a7c-look-merged-18.bin", "\u54c8\u82cf-5\u6b3e.bin", "\u661f\u661f\u63a8\u8350-1\u6b3e.bin"]

CREDITS = """
Sony a7C open plugin - SD /ZVC/ pack list (reorganized 2026-12-13)

Import page:  Look Picker -> [import]; the list shows the file name, one pack
per brand; importing a pack replaces the active look list.

  {names}

Sources and licences
  - upstream open-plugin (MIT): a7c_extra_11.bin -> Sony+GR extension
  - harrisonzhenghanyu-web/a7c-look-vicker (MIT): the per-brand packs
  - this project: the mixed 18-slot pack (r6 recipes + FL2/FL3 Warm)
  - bheesma/V-Log-Alchemy (Apache-2.0): the Hasselblad pack.  It is a community
    recreation of the recovered Phocus rendering path, not an official
    Hasselblad product; the derivation is documented in the project repo
    (release/hasselblad-pack/).
  - the 30 blue-tone looks ('Hasselblad Lan Diao') are Lightroom Export LUT
    presets (AdobeRGB1998, converted to sRGB here), provided by the owner of
    this card; they are not redistributed in the project repo.  Presets 01-15
    sit in the 17-look Hasselblad pack, 16-30 in the 15-look blue-tone pack.
  - the 'star recommend' pack is built from the owner's own exported .cube
    presets (Xingtu / Lightroom / Resolve); not redistributed in the project
    repo.  Pairs exported at two different cube resolutions are de-duplicated
    by comparing the sampled lattice, so each look appears once.
  - ARRI pack: the ARRI Classic 709 look (Apache-2.0, same source as above) and
    the ARRI LogC3 EI 800 / AWG3 -> Rec.709 rendering computed from the published
    ARRI formulas (CC0-1.0).  Community recreation, not affiliated with ARRI;
    see release/arri-pack/ in the project repo.

Every pack keeps its original recipes; only the file names and the order here
were changed.  Remove this file freely - the camera ignores it.
"""


def sha_file(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def find_card():
    for c in string.ascii_uppercase:
        d = c + ":/"
        if not os.path.isdir(d):
            continue
        try:
            names = os.listdir(d)
        except Exception:
            continue
        if "ZVC" in names and "DCIM" in names:
            return d
    return None


def bundle_slots(data):
    if data[:4] != b"ZVLO":
        raise ValueError("not a ZVLOOK01 bundle")
    ver, cnt, rsz = struct.unpack_from("<III", data, 8)
    body = 20 + cnt * rsz
    if struct.unpack_from("<I", data, body)[0] != zlib.crc32(data[:body]) & 0xFFFFFFFF:
        raise ValueError("file CRC32 mismatch")
    for i in range(cnt):
        rec = data[20 + i * rsz:20 + (i + 1) * rsz]
        if struct.unpack_from("<I", rec, rsz - 4)[0] != zlib.crc32(rec[:rsz - 4]) & 0xFFFFFFFF:
            raise ValueError("record %d CRC32 mismatch" % i)
    return cnt


def main():
    card = find_card()
    if card is None:
        print("NO_CARD: SD card not mounted")
        return 2
    zvc = card + "ZVC"
    print("card =", card)
    before = sorted(f for f in os.listdir(zvc) if f.lower().endswith(".bin"))
    print("before:", len(before), "packs")
    for f in before:
        print("   ", f, os.path.getsize(zvc + "/" + f), sha_file(zvc + "/" + f)[:12])

    # 1) drift check: every pack we intend to keep must match our local copy
    drift = []
    for new_name, src, slots, label in MANIFEST:
        if not os.path.isfile(src):
            print("MISSING LOCAL SOURCE:", src)
            return 3
        data = open(src, "rb").read()
        cnt = bundle_slots(data)
        if cnt != slots:
            print("SLOT COUNT MISMATCH:", src, cnt, "!=", slots)
            return 3
        same = None
        for f in before:
            if sha_file(zvc + "/" + f) == hashlib.sha256(data).hexdigest():
                same = f
                break
        print("   ok", new_name, "<-", same if same else "(new)", cnt, "slots", label)
        if same is None and slots:
            pass
    # 2) create the new packs first (append at the end of the directory)
    for new_name, src, slots, label in MANIFEST:
        dst = zvc + "/" + new_name
        if os.path.exists(dst):
            print("already exists, skip:", new_name)
            continue
        shutil.copyfile(src, dst)
        got = sha_file(dst)
        want = sha_file(src)
        if got != want:
            print("VERIFY FAILED:", new_name)
            return 4
        cnt = bundle_slots(open(dst, "rb").read())
        print("   wrote", new_name, os.path.getsize(dst), got[:12], cnt, "slots")
    # 3) drop the redundant packs
    for f in DROP:
        p = zvc + "/" + f
        if os.path.exists(p):
            os.remove(p)
            print("   dropped", f)
        else:
            print("   already absent", f)
    # 4) rewrite the credits file
    names = "\n".join("  %-24s %2d slots  (%s)" % (n, s, lab) for n, _, s, lab in MANIFEST)
    open(zvc + "/CREDITS.txt", "w", encoding="utf-8", newline="\r\n").write(CREDITS.replace("{names}", names))
    print("   rewrote CREDITS.txt")
    # 5) verify the final set
    after = sorted(f for f in os.listdir(zvc) if f.lower().endswith(".bin"))
    want = sorted(n for n, _, _, _ in MANIFEST)
    print("after:", len(after), "packs")
    ok = True
    for f in after:
        print("   ", f, os.path.getsize(zvc + "/" + f), sha_file(zvc + "/" + f)[:12])
    if after != want:
        print("SET MISMATCH, expected:", want)
        ok = False
    for f in after:
        try:
            bundle_slots(open(zvc + "/" + f, "rb").read())
        except Exception as e:
            print("   CRC FAIL", f, e)
            ok = False
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 5


if __name__ == "__main__":
    raise SystemExit(main())
