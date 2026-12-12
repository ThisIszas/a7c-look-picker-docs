# -*- coding: utf-8 -*-
# Write merged look package + patched LookPicker.mod to the SD card, then re-verify from card.
import os, glob, struct, zlib, hashlib, shutil, sys

def repo(name):
    for p in glob.glob(r'D:\\A7C*\\*'):
        if os.path.isdir(p) and os.path.basename(p) == name:
            return p
    raise SystemExit('not found: ' + name)

LAB = repo('a7c-emulator-lab')
UP = repo('sony-a7c-open-plugin')
OUT = os.path.join(LAB, 'release', 'look-merge-v1')
MERGED = os.path.join(OUT, 'a7c-look-merged-18.bin')
PATCHED_MOD = os.path.join(OUT, 'LookPicker.mod')

def fnv1a_32(d):
    h = 0x811c9dc5
    for b in d:
        h ^= b
        h = (h * 0x01000193) & 0xffffffff
    return h

def sha(p):
    return hashlib.sha256(open(p,'rb').read()).hexdigest()

def find_card():
    for d in ('F:/', 'E:/', 'G:/', 'H:/', 'I:/'):
        if os.path.isdir(os.path.join(d, 'ZVC')) and os.path.isdir(os.path.join(d, 'DCIM')):
            return d
    return None
card = find_card()
if card is None:
    print('NO_CARD: insert the SD card into the reader, then run this again')
    sys.exit(2)
print('card =', card)

zvc = os.path.join(card, 'ZVC')
os.makedirs(zvc, exist_ok=True)
dst_bin = os.path.join(zvc, 'a7c-look-merged-18.bin')
shutil.copyfile(MERGED, dst_bin)
print('wrote', dst_bin, os.path.getsize(dst_bin), sha(dst_bin)[:16])

mods = os.path.join(card, 'mods')
os.makedirs(mods, exist_ok=True)
dst_mod = os.path.join(mods, 'LookPicker.mod')
if os.path.exists(dst_mod):
    shutil.copyfile(dst_mod, dst_mod + '.upstream.bak')
    print('backup ->', dst_mod + '.upstream.bak')
shutil.copyfile(PATCHED_MOD, dst_mod)
print('wrote', dst_mod, os.path.getsize(dst_mod), sha(dst_mod)[:16])
print('=== re-verify from card ===')
b = bytearray(open(dst_bin,'rb').read())
assert b[:8] == b'ZVLOOK01'
ver, count, rec = struct.unpack_from('<III', b, 8)
fc = struct.unpack_from('<I', b, len(b)-4)[0]
print('merged pkg ver=%d count=%d rec=%d file crc %s' % (ver, count, rec, 'OK' if fc == zlib.crc32(bytes(b[:-4])) else 'BAD'))
for i in range(count):
    o = 20 + i*rec
    rid = b[o:o+32].split(b'\x00')[0].decode()
    nm = b[o+32:o+96].split(b'\x00')[0].decode()
    st = struct.unpack_from('<I', b, o+rec-4)[0]
    ok = st == zlib.crc32(bytes(b[o:o+rec-4]))
    print('  %02d %-18s %-18s crc %s' % (i+1, rid, nm, 'OK' if ok else 'BAD'))
    assert ok

m = bytearray(open(dst_mod,'rb').read())
cs, fv = struct.unpack_from('<2I', m, 44)
do = 68 + struct.unpack_from('<I', m, 64)[0]*40
assert m[:4] == b'SMOD'
assert fnv1a_32(bytes(m[do:do+cs])) == fv
print('patched mod: SMOD v2, code FNV MATCH, size', len(m))

print('=== ZVC ===')
for f in sorted(os.listdir(zvc)):
    print('  ', f, os.path.getsize(os.path.join(zvc, f)))
print('=== mods ===')
for f in sorted(os.listdir(mods)):
    print('  ', f, os.path.getsize(os.path.join(mods, f)))
print('WRITE_OK')
