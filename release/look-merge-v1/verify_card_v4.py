# independent card verification for v4 (builtin slots = kernel packets)
import os, struct, zlib, hashlib, glob

LAB = glob.glob("D:/A7C*/a7c-emulator-lab")[0]
UP = glob.glob("D:/A7C*/sony-a7c-open-plugin")[0]
RECB = 0x656C
STRD = 2048
NAMEB = 0x6100
COUNT = 18
NUL = bytes([0])

def find_card():
    for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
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

CARD = find_card()
if CARD is None:
    print("NO_CARD: SD card not mounted")
    raise SystemExit(2)
print("card =", CARD)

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
def packet(slot, rec):
    pkt = bytearray(STRD)
    struct.pack_into("<II", pkt, 0, slot, struct.unpack_from("<I", rec, 100)[0] & 1)
    pkt[8:26] = rec[112:130]
    pkt[26:42] = rec[132:148]
    pkt[44:428] = rec[148:532]
    pkt[428:2048] = rec[532:2152]
    return bytes(pkt)

cm = rb(CARD + "mods/LookPicker.mod")
cb = rb(CARD + "mods/LookPicker.mod.upstream.bak")
cp = rb(CARD + "ZVC/a7c-look-merged-18.bin")
lm = rb(LAB + "/release/look-merge-v1/LookPicker.mod")
lb = rb(LAB + "/release/look-merge-v1/a7c-look-merged-18.bin")
um = rb(UP + "/release/v0.3-sd-boot/sd_card_files/mods/LookPicker.mod")
chk("card mod == v4 artifact", cm == lm, sh(cm)[:16])
chk("card upstream backup intact", cb == um, sh(cb)[:16])
chk("card package == local artifact", cp == lb, sh(cp)[:16])
cs, fv = struct.unpack_from("<2I", cm, 44)
do = 68 + struct.unpack_from("<I", cm, 64)[0] * 40
chk("card mod SMOD magic", cm[:4] == b"SMOD")
chk("card mod FNV recompute", fnv(cm[do:do+cs]) == fv, "%08x" % fv)
ver, cnt, rec = struct.unpack_from("<III", cp, 8)
body = 20 + cnt * rec
chk("package file CRC32", struct.unpack_from("<I", cp, body)[0] == zlib.crc32(cp[:body]))
rc_ok = True
for i in range(cnt):
    r = cp[20 + i * rec:20 + (i + 1) * rec]
    if struct.unpack_from("<I", r, rec - 4)[0] != zlib.crc32(r[:rec - 4]):
        rc_ok = False
chk("package 18 record CRC32", rc_ok)
slot_ok = True
pad_ok = True
coef_ok = True
gamma_ok = True
name_ok = True
for i in range(COUNT):
    base = RECB + i * STRD
    r = cp[20 + i * rec:20 + (i + 1) * rec]
    if cm[base:base + STRD] != packet(i, r):
        slot_ok = False
    if cm[base + 42:base + 44] != NUL * 2:
        pad_ok = False
    c = struct.unpack("<8h", cm[base + 26:base + 42])
    if not (all(-256 <= v <= 255 for v in c[:4]) and all(0 <= v <= 255 for v in c[4:])):
        coef_ok = False
    g = struct.unpack("<96I", cm[base + 44:base + 428])
    if not (all(v <= 1023 for v in g) and all(g[k] >= g[k - 1] for k in range(1, 96))):
        gamma_ok = False
    nm_mod = cm[NAMEB + i * 24:NAMEB + (i + 1) * 24].split(NUL)[0].decode("utf-8")
    nm_pkg = r[32:96].split(NUL)[0].decode("utf-8")
    if nm_mod != nm_pkg or not nm_mod:
        name_ok = False
chk("builtin 18 slots equal kernel packets", slot_ok)
chk("builtin 18 pad bytes zero", pad_ok)
chk("builtin 18 coef range ok", coef_ok)
chk("builtin 18 gamma range and monotonic", gamma_ok)
chk("builtin 18 names equal package names", name_ok)
diff = [i for i in range(len(um)) if um[i] != cm[i]]
allowed = set(range(NAMEB, NAMEB + COUNT * 24)) | set(range(RECB, RECB + COUNT * STRD))
bad = [d for d in diff if d not in allowed and not (48 <= d < 52)]
chk("card mod vs upstream: name table + 18 slots + FNV only", len(bad) == 0, "diff=%d bad=%d" % (len(diff), len(bad)))
for rel in ["mods/MenuTouchFull.mod", "mods/AspectCrop.mod", "mods/ScreenCal.mod", "mods/ShutterSound.mod", "ZVC/a7c_extra_11.bin"]:
    p = CARD + rel
    u = UP + "/release/v0.3-sd-boot/sd_card_files/" + rel
    if os.path.exists(p) and os.path.exists(u):
        chk("unchanged " + rel.split("/")[-1], rb(p) == rb(u), sh(rb(p))[:16])
fb = CARD + "mods/FocusBracket.mod"
if os.path.exists(fb):
    chk("FocusBracket.mod sha 85bd3001", sh(rb(fb))[:8] == "85bd3001", sh(rb(fb))[:16])
r6 = glob.glob("D:/A7C*/a7c-look-v3/packages/tuned/r6-final.bin")
if r6:
    b6 = rb(r6[0])
    v6, c6, r6s = struct.unpack_from("<III", b6, 8)
    same = 0
    for i in range(min(c6, cnt)):
        a = b6[20 + i * r6s:20 + i * r6s + r6s]
        b = cp[20 + i * rec:20 + i * rec + rec]
        if a[112:2152] == b[112:2152]:
            same += 1
    chk("package payload matches r6-final on 16 of 18 slots", same >= 16, "same=%d/18" % same)
print("FAILURES:", len(fail), fail)
