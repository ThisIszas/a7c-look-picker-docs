# -*- coding: utf-8 -*-
"""Build v4 LookPicker.mod: builtin 18 slots in kernel packet layout.

v3 copied the ZVLOOK01 record body (matrix, pad, coef, gamma, grid) into
the mod builtin slot.  The kernel packet layout is:

    [0:4]      slot index
    [4:8]      flags, bit0 = grid enabled
    [8:26]     colour matrix, int16 x 9
    [26:42]    coef, int16 x 8
    [42:44]    pad, must be 0
    [44:428]   gamma96, u32 x 96
    [428:2048] grid1620, u32 x 405

The 2 byte pad and the 16 byte coef block were swapped, so the kernel
rejected every builtin slot with EINVAL, the catalog stayed empty and no
look ever reached the viewfinder.  v4 fills every field by name.
"""
import struct
import zlib
import hashlib
import sys

NUL = bytes([0])
REC_BASE = 0x656C
STRIDE = 2048
NAME_BASE = 0x6100
NAME_STRIDE = 24
REC_SIZE = 2156
COUNT = 18


def fnv1a_32(data):
    h = 0x811C9DC5
    for b in data:
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def sha(data):
    return hashlib.sha256(data).hexdigest()


def packet(slot, rec):
    """One 2156 byte ZVLOOK01 record -> one 2048 byte kernel packet."""
    matrix = rec[112:130]
    coef = rec[132:148]
    gamma = rec[148:532]
    grid = rec[532:2152]
    flags = struct.unpack_from("<I", rec, 100)[0] & 1
    m = struct.unpack("<9h", matrix)
    c = struct.unpack("<8h", coef)
    g = struct.unpack("<96I", gamma)
    assert all(-4096 <= v <= 4096 for v in m), (slot, "matrix", m)
    assert all(-256 <= v <= 255 for v in c[:4]), (slot, "coef_lo", c)
    assert all(0 <= v <= 255 for v in c[4:]), (slot, "coef_hi", c)
    assert all(v <= 1023 for v in g), (slot, "gamma_range")
    assert all(g[i] >= g[i - 1] for i in range(1, 96)), (slot, "gamma_mono")
    pkt = bytearray(STRIDE)
    struct.pack_into("<II", pkt, 0, slot, flags)
    pkt[8:26] = matrix
    pkt[26:42] = coef
    pkt[44:428] = gamma
    pkt[428:2048] = grid
    assert pkt[42:44] == NUL + NUL
    return bytes(pkt)


def main():
    up_path, pkg_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
    up = open(up_path, "rb").read()
    pkg = open(pkg_path, "rb").read()
    ver, cnt, rsz = struct.unpack_from("<III", pkg, 8)
    assert (ver, cnt, rsz) == (1, COUNT, REC_SIZE), (ver, cnt, rsz)
    body = 20 + cnt * rsz
    assert struct.unpack_from("<I", pkg, body)[0] == zlib.crc32(pkg[:body]) & 0xFFFFFFFF, "pkg_file_crc"
    out = bytearray(up)
    names = []
    for i in range(cnt):
        rec = pkg[20 + i * rsz: 20 + (i + 1) * rsz]
        assert struct.unpack_from("<I", rec, 2152)[0] == zlib.crc32(rec[:2152]) & 0xFFFFFFFF, ("rec_crc", i)
        base = REC_BASE + i * STRIDE
        out[base:base + STRIDE] = packet(i, rec)
        nm = rec[32:96].split(NUL)[0].decode("utf-8")
        nb = nm.encode("utf-8")
        assert 0 < len(nb) <= NAME_STRIDE - 1, (nm, len(nb))
        off = NAME_BASE + i * NAME_STRIDE
        out[off:off + NAME_STRIDE] = nb + NUL * (NAME_STRIDE - len(nb))
        names.append(nm)
    code_size = struct.unpack_from("<I", up, 44)[0]
    data_off = 68 + struct.unpack_from("<I", up, 64)[0] * 40
    f = fnv1a_32(bytes(out[data_off:data_off + code_size]))
    struct.pack_into("<I", out, 48, f)
    blob = bytes(out)
    open(out_path, "wb").write(blob)
    print("WROTE", out_path, len(blob), sha(blob), "fnv %08x" % f)
    for i in range(cnt):
        base = REC_BASE + i * STRIDE
        pkt = blob[base:base + STRIDE]
        c = struct.unpack_from("<8h", pkt, 26)
        ok = (all(-256 <= v <= 255 for v in c[:4])
              and all(0 <= v <= 255 for v in c[4:])
              and pkt[42:44] == NUL + NUL)
        print("  %02d %-24s flags=%d coef_ok=%s pad42=%s" % (
            i, names[i], struct.unpack_from("<I", pkt, 4)[0], ok, pkt[42:44].hex()))
    diff = [i for i in range(len(up)) if up[i] != out[i]]
    allowed = (set(range(NAME_BASE, NAME_BASE + COUNT * NAME_STRIDE))
               | set(range(REC_BASE, REC_BASE + COUNT * STRIDE))
               | set(range(48, 52)))
    bad = [d for d in diff if d not in allowed]
    print("diff vs upstream: %d bytes, outside allowed %d" % (len(diff), len(bad)))
    assert not bad, bad[:24]


main()
