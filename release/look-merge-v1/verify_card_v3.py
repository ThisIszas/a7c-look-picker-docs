# independent card verification (does not use the writer script)
import os, struct, zlib, hashlib
CARD = "F:/"
LAB = "D:/A7C项目开发/a7c-emulator-lab"
UP  = "D:/A7C项目开发/sony-a7c-open-plugin"
V3  = "D:/A7C项目开发/a7c-emulator-lab"
RECB = 0x656C
STRD = 2048
NAMEB = 0x6100
def rb(p):
    return open(p, "rb").read()
def sh(b):
    return hashlib.sha256(b).hexdigest()
def fnv(d):
    h = 0x811c9dc5
    for x in d:
        h ^= x
        h = (h * 0x01000193) & 0xffffffff
    return h
fail = []
def chk(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + detail) if detail else ""))
    if not cond:
        fail.append(name)
cm = rb(CARD + "mods/LookPicker.mod")
cb = rb(CARD + "mods/LookPicker.mod.upstream.bak")
cp = rb(CARD + "ZVC/a7c-look-merged-18.bin")
lm = rb(V3 + "/release/look-merge-v1/LookPicker.mod")
lb = rb(V3 + "/release/look-merge-v1/a7c-look-merged-18.bin")
um = rb(UP + "/release/v0.3-sd-boot/sd_card_files/mods/LookPicker.mod")
chk("card mod == v3 artifact", cm == lm, sh(cm)[:16])
chk("card .upstream.bak == upstream original", cb == um, sh(cb)[:16])
chk("card package == v3 artifact", cp == lb, sh(cp)[:16])
cs, fv = struct.unpack_from("<2I", cm, 44)
do = 68 + struct.unpack_from("<I", cm, 64)[0] * 40
chk("card mod SMOD magic", cm[:4] == b"SMOD")
chk("card mod code FNV recompute", fnv(cm[do:do+cs]) == fv, "%08x" % fv)
ver, cnt, rec = struct.unpack_from("<III", cp, 8)
body = 20 + cnt * rec
chk("package file CRC", struct.unpack_from("<I", cp, body)[0] == zlib.crc32(cp[:body]))
rc_ok = True
for i in range(cnt):
    o = 20 + i * rec
    r = cp[o:o+rec]
    if struct.unpack_from("<I", r, rec-4)[0] != zlib.crc32(r[:rec-4]):
        rc_ok = False
chk("package 18 record CRC", rc_ok)
pay_ok = True
name_ok = True
for i in range(18):
    base = RECB + i * STRD
    if cm[base+8:base+STRD] != cp[20+i*rec+112:20+i*rec+2152]:
        pay_ok = False
    nm_mod = cm[NAMEB+i*24:NAMEB+(i+1)*24].split(b"\x00")[0].decode("utf-8")
    nm_pkg = cp[20+i*rec+32:20+i*rec+96].split(b"\x00")[0].decode("utf-8")
    if nm_mod != nm_pkg or not nm_mod:
        name_ok = False
chk("card builtin 18 payload == card package payload", pay_ok)
chk("card builtin 18 names == card package names", name_ok)
diff = [i for i in range(len(um)) if um[i] != cm[i]]
allowed = set(range(NAMEB, NAMEB+18*24)) | set(range(RECB+8, RECB+17*STRD+STRD))
bad = [d for d in diff if d not in allowed and not (48 <= d < 52)]
chk("card mod vs upstream: only name table + 18 records + FNV", len(bad) == 0, "diff=%d bad=%d" % (len(diff), len(bad)))
others = [
 (CARD + "mods/MenuTouchFull.mod", UP + "/release/v0.3-sd-boot/sd_card_files/mods/MenuTouchFull.mod"),
 (CARD + "mods/AspectCrop.mod", UP + "/release/v0.3-sd-boot/sd_card_files/mods/AspectCrop.mod"),
 (CARD + "mods/ScreenCal.mod", UP + "/release/v0.3-sd-boot/sd_card_files/mods/ScreenCal.mod"),
 (CARD + "mods/ShutterSound.mod", UP + "/release/v0.3-sd-boot/sd_card_files/mods/ShutterSound.mod"),
 (CARD + "ZVC/a7c_extra_11.bin", UP + "/release/v0.3-sd-boot/sd_card_files/ZVC/a7c_extra_11.bin"),
]
for cp_, up_ in others:
    if os.path.exists(cp_) and os.path.exists(up_):
        chk("unchanged: " + cp_.split("/")[-1], rb(cp_) == rb(up_), sh(rb(cp_))[:16])
fbc = CARD + "mods/FocusBracket.mod"
if os.path.exists(fbc):
    chk("FocusBracket.mod sha (ours, expect 85bd3001)", sh(rb(fbc))[:8] == "85bd3001", sh(rb(fbc))[:16])
r6 = "D:/A7C项目开发/a7c-look-v3/packages/tuned/r6-final.bin"
if os.path.exists(CARD + "ZVC/r6-final.bin") and os.path.exists(r6):
    chk("card ZVC/r6-final.bin == repo r6-final", rb(CARD + "ZVC/r6-final.bin") == rb(r6))
print()
print("CARD CHECK " + ("ALL PASS" if not fail else "FAIL: " + ", ".join(fail)))
