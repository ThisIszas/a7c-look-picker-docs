# -*- coding: utf-8 -*-
# Write v3 merged look package + v3 LookPicker.mod to the SD card, then re-verify from card.
import os, struct, zlib, hashlib, shutil, sys, string
LAB = r"D:\A7C项目开发\a7c-emulator-lab"
UP  = r"D:\A7C项目开发\sony-a7c-open-plugin"
OUT = os.path.join(LAB, "release", "look-merge-v1")
MERGED = os.path.join(OUT, "a7c-look-merged-18.bin")
PATCHED_MOD = os.path.join(OUT, "LookPicker.mod")
UPSTREAM_MOD = os.path.join(UP, "release", "v0.3-sd-boot", "sd_card_files", "mods", "LookPicker.mod")
REC_BASE = 0x656C
STRIDE = 2048
NAME_BASE = 0x6100
def fnv1a_32(d):
    h = 0x811c9dc5
    for b in d:
        h ^= b
        h = (h * 0x01000193) & 0xffffffff
    return h
def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()
def sha_file(p):
    return sha_bytes(open(p, "rb").read())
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
def card_files(d):
    out = []
    for root in (d + "ZVC", d + "mods"):
        if os.path.isdir(root):
            for f in sorted(os.listdir(root)):
                out.append((root + "/" + f, os.path.getsize(root + "/" + f)))
    return out
card = find_card()
if card is None:
    print("NO_CARD: SD card not mounted")
    sys.exit(2)
print("card =", card)
up_mod_sha = sha_file(UPSTREAM_MOD)
zvc = card + "ZVC"
if not os.path.isdir(zvc):
    os.makedirs(zvc)
dst_bin = zvc + "/a7c-look-merged-18.bin"
shutil.copyfile(MERGED, dst_bin)
print("wrote", dst_bin, os.path.getsize(dst_bin), sha_file(dst_bin)[:16])
mods = card + "mods"
if not os.path.isdir(mods):
    os.makedirs(mods)
dst_mod = mods + "/LookPicker.mod"
bak = dst_mod + ".upstream.bak"
if not os.path.exists(bak):
    shutil.copyfile(dst_mod, bak)
    print("backup ->", bak, sha_file(bak)[:16])
else:
    print("backup kept ->", bak, sha_file(bak)[:16], "(upstream match)" if sha_file(bak)==up_mod_sha else "(NOT upstream!)")
shutil.copyfile(PATCHED_MOD, dst_mod)
print("wrote", dst_mod, os.path.getsize(dst_mod), sha_file(dst_mod)[:16])
print("=== re-verify from card ===")
local_bin = open(MERGED, "rb").read()
card_bin = open(dst_bin, "rb").read()
assert card_bin == local_bin, "package mismatch"
ver, count, rec = struct.unpack_from("<III", card_bin, 8)
body_len = 20 + count * rec
fc = struct.unpack_from("<I", card_bin, body_len)[0]
assert fc == zlib.crc32(card_bin[:body_len]), "file crc"
print("package: bytes identical, count=%d, file CRC OK" % count)
for i in range(count):
    o = 20 + i * rec
    r = card_bin[o:o+rec]
    st = struct.unpack_from("<I", r, rec-4)[0]
    assert st == zlib.crc32(r[:rec-4]), "record crc %d" % i
    rid = r[0:32].split(b"\x00")[0].decode("utf-8")
    nm = r[32:96].split(b"\x00")[0].decode("utf-8")
    print("  %02d %-22s %-16s crc OK" % (i+1, rid, nm))
local_mod = open(PATCHED_MOD, "rb").read()
card_mod = open(dst_mod, "rb").read()
assert card_mod == local_mod, "mod mismatch"
up = open(UPSTREAM_MOD, "rb").read()
cs, fv = struct.unpack_from("<2I", card_mod, 44)
do = 68 + struct.unpack_from("<I", card_mod, 64)[0] * 40
assert card_mod[:4] == b"SMOD"
assert fnv1a_32(card_mod[do:do+cs]) == fv, "fnv"
print("mod: bytes identical, SMOD v2, code FNV MATCH, size", len(card_mod))
for i in range(18):
    base = REC_BASE + i * STRIDE
    payload_card = card_mod[base+8:base+STRIDE]
    payload_pkg = card_bin[20+i*rec+112 : 20+i*rec+2152]
    assert len(payload_card) == 2040 and payload_card == payload_pkg, "rec %d" % i
    nm = card_mod[NAME_BASE+i*24:NAME_BASE+(i+1)*24].split(b"\x00")[0].decode("utf-8")
    print("  builtin %02d %s" % (i+1, nm))
diff = [i for i in range(len(up)) if up[i] != card_mod[i]]
allowed = set(range(NAME_BASE, NAME_BASE+18*24)) | set(range(REC_BASE+8, REC_BASE+17*STRIDE+STRIDE))
bad = [d for d in diff if d not in allowed and not (48 <= d < 52)]
print("diff vs upstream: %d bytes, unexpected %d" % (len(diff), len(bad)))
assert not bad
print("=== card ZVC / mods ===")
for p, s in card_files(card):
    print("  %s  %d" % (p[len(card):], s))
print("WRITE_OK")
