#!/usr/bin/env python
"""End-to-end test of the ILCE-7C Mods tab artwork hook.

The core installs a jump over the first twelve bytes of the alcor index lookup in
libObj.so (ELF offset 0x7f0656) and answers with its own artwork record for three
resource indices. This test runs the real core_init() of the built core inside
Unicorn on a synthetic image container, then calls the hooked lookup and checks

  * that the original lookup still resolves the stock tab artwork,
  * that a foreign image block does not kill the discovery (it must retry),
  * that the three Mods tab indices are served by the hook,
  * that a slot taken by somebody else is stepped aside,
  * that the served record has the container layout, and
  * that the pixels are byte for byte the upstream ModsTabLook artwork.

Usage:  python tools/test_mtl_hook.py [BUILD_DIR]
        BUILD_DIR defaults to .lab/builds/mlv2-a7c and must hold core.bin.

Needs the unicorn package (the repo venv has it).
"""
from __future__ import annotations

import pathlib
import struct
import sys

from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_INTR, UC_PROT_ALL,
                    UC_HOOK_MEM_UNMAPPED)
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R7, UC_ARM_REG_SP, UC_ARM_REG_LR,
                               UC_ARM_REG_PC)

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIBOBJ = ROOT / ".lab" / "bins" / "libObj.so"
UPSTREAM_RAW = (ROOT / "refs" / "bionz-x-research" / "mods" / "mods_tab_look" /
                "mods_tab_icon.rgba4444")

CORE_BASE = 0x10000000
LIBOBJ_BASE = 0x20000000
ALCOR_OFF = 0x7f0656          # the hooked index lookup inside libObj.so
ALCOR_LO = 0x7F0500           # first byte of the region we load
ALCOR_HI = 0x7F0700
ANCHOR = 0x16384000
CONTAINER = 0x30000000
CONTAINER2 = 0x31000000
CONTAINER3 = 0x32000000    # a second container of the very same image block
STACK = 0x40000000
HEAP = 0x50000000
RET = 0x60000000

DB = CONTAINER
COUNT = 0x200
DOFF = 0x400
TABLE = DB + 8 + DOFF
KNOWN = {0x117: 0x00, 0x12F: 0x14, 0x100: 0x28}   # index -> byte offset of its record
OURS = [0x012, 0x019, 0x01A]                      # the Mods tab artwork indices

FAKE_MAPS = (b"%08x-%08x r-xp 00000000 fc:0f 48583      /usr/lib/libObj.so\n"
             % (LIBOBJ_BASE, LIBOBJ_BASE + 0x100000))

fails: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("PASS  " if cond else "FAIL  ") + name + (("  " + detail) if detail else ""))
    if not cond:
        fails.append(name)


def build_container(block: int) -> bytes:
    """A synthetic image container: header, u16 index table, record table."""
    c = bytearray(0x10000)
    c[0] = 0x08                                    # header size 8, encoding 0
    c[2:4] = struct.pack("<H", block)              # block id
    c[4:8] = struct.pack("<I", COUNT | (DOFF << 11))
    for k in range(COUNT):
        struct.pack_into("<H", c, 8 + 2 * k, 0xFFFF)
    for k, off in KNOWN.items():
        struct.pack_into("<H", c, 8 + 2 * k, off // 4)
        struct.pack_into("<IIHHII", c, TABLE - DB + off,
                         0x1A0CC000 | k, 0xE0000000, 91, 66, 4096, 0)
    return bytes(c)


def main(argv: list[str]) -> int:
    build = pathlib.Path(argv[1]) if len(argv) > 1 else ROOT / ".lab" / "builds" / "mlv2-a7c"
    core_bin = build / "core.bin"
    if not core_bin.is_file():
        print("core.bin not found in %s (build first)" % build)
        return 2
    core = core_bin.read_bytes()
    if core[:4] != b"MLCR":
        print("core.bin is not an MLCR image")
        return 2

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((CORE_BASE, 0x10000), (LIBOBJ_BASE + ALCOR_LO - 0x500, 0x2000),
                       (ANCHOR, 0x1000), (CONTAINER, 0x10000), (CONTAINER2, 0x10000),
                       (CONTAINER3, 0x10000),
                       (STACK, 0x10000), (HEAP, 0x200000), (RET, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(CORE_BASE, core[20:])
    with LIBOBJ.open("rb") as f:
        f.seek(ALCOR_LO)
        uc.mem_write(LIBOBJ_BASE + ALCOR_LO, f.read(ALCOR_HI - ALCOR_LO))

    uc.mem_write(DB, build_container(0x66))
    uc.mem_write(CONTAINER2, build_container(0x67))   # a foreign image block
    uc.mem_write(CONTAINER3, build_container(0x66))   # a second container of our block

    heap_next = [HEAP]
    maps_off = [0]
    log_buf = [b""]

    def intr(uc_, intno, user):
        r7 = uc_.reg_read(UC_ARM_REG_R7)
        r0 = uc_.reg_read(UC_ARM_REG_R0)
        r1 = uc_.reg_read(UC_ARM_REG_R1)
        r2 = uc_.reg_read(UC_ARM_REG_R2)
        if r7 == 192:                                # mmap2
            size = (r1 + 0xFFF) & ~0xFFF
            addr = heap_next[0]
            heap_next[0] += size
            uc_.reg_write(UC_ARM_REG_R0, addr)
        elif r7 == 5:                                # open
            try:
                path = bytes(uc_.mem_read(r0, 128)).split(b"\x00")[0]
            except Exception:
                path = b""
            if path == b"/proc/self/maps":
                maps_off[0] = 0
                uc_.reg_write(UC_ARM_REG_R0, 7)
            elif path == b"/tmp_bt/mods/mod_loader.log":
                uc_.reg_write(UC_ARM_REG_R0, 8)
            else:
                uc_.reg_write(UC_ARM_REG_R0, 0xFFFFFFFE)      # -ENOENT
        elif r7 == 3:                                # read
            if r0 == 7:
                data = FAKE_MAPS[maps_off[0]:]
                uc_.mem_write(r1, data)
                maps_off[0] += len(data)
                uc_.reg_write(UC_ARM_REG_R0, len(data))
            else:
                uc_.reg_write(UC_ARM_REG_R0, 0)
        elif r7 == 4:                                # write
            if r0 == 8:
                log_buf[0] += bytes(uc_.mem_read(r1, r2))
            uc_.reg_write(UC_ARM_REG_R0, r2)
        else:
            uc_.reg_write(UC_ARM_REG_R0, 0)

    def badmem(uc_, access, address, size, value, user):
        print("UNMAPPED access=%d addr=0x%08x size=%d pc=0x%08x"
              % (access, address, size, uc_.reg_read(UC_ARM_REG_PC)))
        uc_.emu_stop()

    uc.hook_add(UC_HOOK_INTR, intr)
    uc.hook_add(UC_HOOK_MEM_UNMAPPED, badmem)

    def call(addr, a0, a1):
        uc.reg_write(UC_ARM_REG_R0, a0)
        uc.reg_write(UC_ARM_REG_R1, a1)
        uc.reg_write(UC_ARM_REG_SP, STACK + 0x8000)
        uc.reg_write(UC_ARM_REG_LR, RET)
        uc.emu_start(addr | 1, RET, count=200000000)
        pc = uc.reg_read(UC_ARM_REG_PC)
        if pc != RET:
            raise RuntimeError("emulation did not return (pc=0x%08x)" % pc)
        return uc.reg_read(UC_ARM_REG_R0)

    orig = {}
    for k in list(KNOWN) + OURS + [0x13, 0x200]:
        orig[k] = call(LIBOBJ_BASE + ALCOR_OFF, DB, k)
    check("original lookup returns -1 for an empty slot", orig[0x012] == 0xFFFFFFFF,
          "0x%08x" % orig[0x012])
    check("original lookup returns the record offset of a used slot",
          orig[0x117] == KNOWN[0x117] and orig[0x12F] == KNOWN[0x12F]
          and orig[0x100] == KNOWN[0x100],
          " ".join("0x%08x" % orig[k] for k in KNOWN))

    shim = bytearray(0x100)
    struct.pack_into("<IIII", shim, 0, 0x4853324D, 0, 0, 0)      # shim magic
    struct.pack_into("<IIII", shim, 36, 0x3159414C, 0, 0, 0)     # layout magic, biases
    uc.mem_write(STACK, bytes(shim))
    rc = call(CORE_BASE, STACK, 0)
    check("core_init returns 0", rc == 0, "rc=0x%08x" % rc)
    print("--- core log ---")
    print(log_buf[0].decode("ascii", "replace").strip())
    print("-----------------")

    patch = bytes(uc.mem_read(LIBOBJ_BASE + ALCOR_OFF, 12))
    check("the lookup entry carries our jump",
          patch != bytes.fromhex("f8b500af0d460446fff7e2ff"), patch.hex())

    # A foreign image block must not kill the discovery.
    foreign = call(LIBOBJ_BASE + ALCOR_OFF, CONTAINER2, 0x012)
    check("a foreign image block is left to the original code",
          foreign == 0xFFFFFFFF, "0x%08x" % foreign)

    after = {}
    for k in list(KNOWN) + OURS + [0x13, 0x200]:
        after[k] = call(LIBOBJ_BASE + ALCOR_OFF, DB, k)
    for k in KNOWN:
        check("stock index 0x%03x still resolves to the original record" % k,
              after[k] == orig[k], "0x%08x vs 0x%08x" % (after[k], orig[k]))
    check("index past the table still resolves to -1", after[0x200] == 0xFFFFFFFF)
    check("an occupied foreign slot is not hijacked", after[0x13] == orig[0x13])

    # A second container of the very same image block belongs to another view (the
    # playback screen draws its own icons out of its own container). The offset we
    # answer with only fits the record table of our own container: serving the
    # second one would make the caller read a record from a wild address, which
    # is what froze the camera when the playback screen was opened.
    same_block = call(LIBOBJ_BASE + ALCOR_OFF, CONTAINER3, 0x012)
    check("a second container of the same block is left to the original code",
          same_block == 0xFFFFFFFF, "0x%08x" % same_block)

    served = {}
    for st, k in enumerate(OURS):
        v = after[k]
        ok = v != 0xFFFFFFFF and v != 0
        check("our index 0x%03x is served by the hook" % k, ok, "0x%08x" % v)
        if not ok:
            continue
        served[k] = v
        rec = TABLE + (v & 0xFFFFFFFF)
        rid, fmt, w, h, size, off = struct.unpack("<IIHHII", bytes(uc.mem_read(rec, 20)))
        check("record 0x%03x has the container layout" % k,
              rid == 0x1A0CC000 | k and fmt == 0x80000000 and w == 96 and h == 66
              and size == 96 * 66 * 2 and off == 28,
              "rid=0x%08x fmt=0x%08x %dx%d size=%d off=%d" % (rid, fmt, w, h, size, off))
        px = bytes(uc.mem_read(rec + 4 + off, 96 * 66 * 2))
        if st == 0:
            check("the pixels of state 0 match the upstream image",
                  px == UPSTREAM_RAW.read_bytes(), "%d bytes" % len(px))

    # If the firmware ever claims one of our slots, we have to step aside.
    struct.pack_into("<H", bytearray(2), 0, 0x40)
    uc.mem_write(DB + 8 + 2 * 0x012, struct.pack("<H", 0x40))
    taken = call(LIBOBJ_BASE + ALCOR_OFF, DB, 0x012)
    check("a slot that got taken is stepped aside", taken == 0x40 * 4,
          "0x%08x" % taken)

    print()
    print("FAILURES:", fails if fails else "none")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
