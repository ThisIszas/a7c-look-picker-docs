#!/usr/bin/env python
"""End-to-end test of the V5.0 Mods page framework (module groups + planned modules).

It runs the real core_init() of the built core inside Unicorn, then calls the
real rebuild_view() and refresh_rows() and checks

  * that the top level of the Mods page lists the groups of the V5.0 plan,
  * that a group page lists the planned modules that are not installed,
  * that the rendered rows carry the Chinese group labels, the "< Back" row,
    the "未安装" state and the "on/total" counter of every group.

The firmware's set_text() is replaced by a stub that records the text, so the
test sees exactly what the camera would draw.  The text is copied out of the
guest memory *inside* the hook: the counter of a group row is built in a
buffer that the next row reuses, so it must not be read after refresh_rows()
returned.

Usage:  python tools/test_mods_page.py [BUILD_DIR]
        BUILD_DIR defaults to .lab/builds/mlv2-a7c and must hold core.bin and core.elf.

Needs the unicorn package (the repo venv has it).
"""
from __future__ import annotations

import pathlib
import struct
import sys

from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_INTR, UC_HOOK_CODE,
                    UC_PROT_ALL, UC_HOOK_MEM_UNMAPPED)
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R7, UC_ARM_REG_SP, UC_ARM_REG_LR,
                               UC_ARM_REG_PC)

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIBOBJ = ROOT / ".lab" / "bins" / "libObj.so"

CORE_BASE = 0x10000000
LIBOBJ_BASE = 0x20000000
ALCOR_OFF = 0x7f0656
ALCOR_LO = 0x7F0500
ALCOR_HI = 0x7F0700
ANCHOR = 0x16384000
CONTAINER = 0x30000000
STACK = 0x40000000
HEAP = 0x50000000
RET = 0x60000000
MENU = 0x70000000
VIEW_BASE = 0x155e6000            # MLV2_REF_VIEW_BASE (the test uses view_bias = 0)
SET_TEXT = VIEW_BASE + 0x181c84  # MLV2_SET_TEXT_OFF for the ILCE-7C

DB = CONTAINER
COUNT = 0x200
DOFF = 0x400
TABLE = DB + 8 + DOFF
KNOWN = {0x117: 0x00, 0x12F: 0x14, 0x100: 0x28}

FAKE_MAPS = (b"%08x-%08x r-xp 00000000 fc:0f 48583      /usr/lib/libObj.so\n"
             % (LIBOBJ_BASE, LIBOBJ_BASE + 0x100000))

fails: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("PASS  " if cond else "FAIL  ") + name + (("  " + detail) if detail else ""))
    if not cond:
        fails.append(name)


def elf_symbols(path: pathlib.Path) -> dict:
    """The symbol table of a 32 bit little endian ELF."""
    data = path.read_bytes()
    assert data[:4] == b"\x7fELF", "not an ELF"
    e_shoff, = struct.unpack_from("<I", data, 0x20)
    e_shentsize, = struct.unpack_from("<H", data, 0x2E)
    e_shnum, = struct.unpack_from("<H", data, 0x30)
    sections = []
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        fields = struct.unpack_from("<10I", data, off)
        sections.append({"typ": fields[1], "offset": fields[4], "size": fields[5],
                         "link": fields[6], "entsize": fields[9]})
    out: dict = {}
    for s in sections:
        if s["typ"] != 2:
            continue
        strtab = sections[s["link"]]
        for i in range(s["size"] // 16):        # ELF32 symbol entries are 16 bytes
            off = s["offset"] + i * 16
            st_name, st_value = struct.unpack_from("<II", data, off)
            start = strtab["offset"] + st_name
            end = data.index(b"\x00", start)
            name = data[start:end].decode()
            if name:
                out[name] = st_value
    return out


def main(argv: list[str]) -> int:
    build = pathlib.Path(argv[1]) if len(argv) > 1 else ROOT / ".lab" / "builds" / "mlv2-a7c"
    core_bin = build / "core.bin"
    core_elf = build / "core.elf"
    if not core_bin.is_file() or not core_elf.is_file():
        print("core.bin / core.elf not found in %s (build first)" % build)
        return 2
    core = core_bin.read_bytes()
    if core[:4] != b"MLCR":
        print("core.bin is not an MLCR image")
        return 2
    syms = elf_symbols(core_elf)
    for need in ("core_init", "rebuild_view", "refresh_rows"):
        if need not in syms:
            print("symbol %s missing from core.elf" % need)
            return 2

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((CORE_BASE, 0x10000), (LIBOBJ_BASE + ALCOR_LO - 0x500, 0x2000),
                       (ANCHOR, 0x1000), (CONTAINER, 0x10000), (STACK, 0x10000),
                       (HEAP, 0x200000), (RET, 0x1000), (MENU, 0x1000),
                       (SET_TEXT & ~0xFFF, 0x2000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(CORE_BASE, core[20:])
    with LIBOBJ.open("rb") as f:
        f.seek(ALCOR_LO)
        uc.mem_write(LIBOBJ_BASE + ALCOR_LO, f.read(ALCOR_HI - ALCOR_LO))

    # a synthetic image container so that core_init() can install the icon hook
    c = bytearray(0x10000)
    c[0] = 0x08
    c[2:4] = struct.pack("<H", 0x66)
    c[4:8] = struct.pack("<I", COUNT | (DOFF << 11))
    for k in range(COUNT):
        struct.pack_into("<H", c, 8 + 2 * k, 0xFFFF)
    for k, off in KNOWN.items():
        struct.pack_into("<H", c, 8 + 2 * k, off // 4)
        struct.pack_into("<IIHHII", c, TABLE - DB + off, 0x1A0CC000 | k, 0xE0000000, 91, 66, 4096, 0)
    uc.mem_write(DB, bytes(c))

    # the firmware's set_text() becomes a recording stub
    uc.mem_write(SET_TEXT, b"\x70\x47")            # bx lr
    drawn: list[str] = []

    heap_next = [HEAP]
    maps_off = [0]
    log_buf = [b""]
    mmap_log: list = []

    def intr(uc_, intno, user):
        r7 = uc_.reg_read(UC_ARM_REG_R7)
        r0 = uc_.reg_read(UC_ARM_REG_R0)
        r1 = uc_.reg_read(UC_ARM_REG_R1)
        r2 = uc_.reg_read(UC_ARM_REG_R2)
        if r7 == 192:                                # mmap2
            size = (r1 + 0xFFF) & ~0xFFF
            addr = heap_next[0]
            heap_next[0] += size
            mmap_log.append((addr, size))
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
                uc_.reg_write(UC_ARM_REG_R0, 0xFFFFFFFE)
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

    def on_code(uc_, address, size, user):
        if address != SET_TEXT:
            return
        # Copy the text out right here: the value of a group row lives in a
        # buffer that the next row overwrites, so reading it after
        # refresh_rows() returned would show the wrong row.
        tp = uc_.reg_read(UC_ARM_REG_R1)
        raw = bytes(uc_.mem_read(tp, 64)).split(b"\x00")[0]
        drawn.append(raw.decode("utf-8", "replace"))

    uc.hook_add(UC_HOOK_INTR, intr)
    uc.hook_add(UC_HOOK_MEM_UNMAPPED, badmem)
    uc.hook_add(UC_HOOK_CODE, on_code)

    def call(addr, a0=0, a1=0, a2=0):
        uc.reg_write(UC_ARM_REG_R0, a0)
        uc.reg_write(UC_ARM_REG_R1, a1)
        uc.reg_write(UC_ARM_REG_R2, a2)
        uc.reg_write(UC_ARM_REG_SP, STACK + 0x8000)
        uc.reg_write(UC_ARM_REG_LR, RET)
        uc.emu_start(addr | 1, RET, count=200000000)
        pc = uc.reg_read(UC_ARM_REG_PC)
        if pc != RET:
            raise RuntimeError("emulation did not return (pc=0x%08x)" % pc)
        return uc.reg_read(UC_ARM_REG_R0)

    if "MLV2_REGISTRY" in syms:
        reg = syms["MLV2_REGISTRY"]
        blob = bytes(uc.mem_read(CORE_BASE + reg, 5 * 56))
        print("registry @0x%x:" % reg)
        for i in range(5):
            e = blob[i * 56:(i + 1) * 56]
            print("   name=%r label=%r group=%r" % (e[0:24].split(b"\x00")[0],
                                                    e[24:48].split(b"\x00")[0],
                                                    e[48:56].split(b"\x00")[0]))
    else:
        print("MLV2_REGISTRY symbol not found")

    shim = bytearray(0x100)
    struct.pack_into("<IIII", shim, 0, 0x4853324D, 0, 0, 0)
    struct.pack_into("<IIII", shim, 36, 0x3159414C, 0, 0, 0)
    uc.mem_write(STACK, bytes(shim))
    ctx = heap_next[0]
    rc = call(CORE_BASE + syms["core_init"], STACK, 0)
    check("core_init returns 0", rc == 0, "rc=0x%08x" % rc)

    call(CORE_BASE + syms["rebuild_view"], ctx, 0)

    # The group block of the context: folder_count, view_count, the eight
    # folder names and the view map.
    ctx_mem = bytes(uc.mem_read(ctx, 0x20000))   # the context is ~80 KiB
    pattern = (b"\x03\x00\x00\x00\x03\x00\x00\x00" + b"image" + b"\x00" * 19 +
               b"sound" + b"\x00" * 19 + b"input" + b"\x00" * 19 + b"\x00" * 120 +
               b"\xfe\xff\xfd\xff\xfc\xff")
    at = ctx_mem.find(pattern)
    check("the Mods page lists the three V5.0 groups in a fixed order", at >= 0,
          "" if at >= 0 else "no group block found")
    if at < 0:
        print("mmap log:", [(hex(a), s) for a, s in mmap_log])
        hit = ctx_mem.find(b"image")
        print("ctx=0x%08x  'image' at %s" % (ctx, hit))
        if hit >= 0:
            blob = ctx_mem[hit - 16:hit + 320]
            print("dump:", blob.hex())
        print("FAILURES:", fails)
        return 1
    view_map = ctx + at + 8 + 192
    in_folder = view_map + 32
    check("the top level holds three group entries",
          struct.unpack_from("<3h", ctx_mem, at + 8 + 192) == (-2, -3, -4),
          str(struct.unpack_from("<3h", ctx_mem, at + 8 + 192)))

    # enter the first group (the image group)
    uc.mem_write(in_folder, b"\x01")
    call(CORE_BASE + syms["rebuild_view"], ctx, 0)
    vm = bytes(uc.mem_read(view_map, 8))
    check("the image group lists < Back and the three planned modules",
          struct.unpack("<4h", vm) == (-1, -1000, -1001, -1002), vm.hex())

    # no module of the plan is installed yet
    if "registry_installed" in syms:
        installed = [call(CORE_BASE + syms["registry_installed"], ctx, k) for k in range(5)]
        check("no planned module is installed", not any(installed), str(installed))

    def render():
        drawn.clear()
        call(CORE_BASE + syms["refresh_rows"], ctx, MENU, 0)
        return list(drawn)

    uc.mem_write(MENU + 0x1F0, struct.pack("<I", 7))
    uc.mem_write(MENU + 0x1F4, struct.pack("<I", 1))
    uc.mem_write(in_folder, b"\x00")
    call(CORE_BASE + syms["rebuild_view"], ctx, 0)
    rows = render()
    print("--- top level rows ---")
    for row in rows:
        print("    " + row)
    check("the top level is titled Mods", bool(rows) and rows[0] == "Mods", str(rows[:1]))
    check("the group rows carry the Chinese labels",
          "画面" in rows and "声音" in rows and "操控" in rows, str(rows))
    check("the image group counts its three planned modules", "0/3 >" in rows, str(rows))
    check("the sound and input groups count their one planned module",
          rows.count("0/1 >") == 2, str(rows))
    check("every group row shows its own counter",
          rows[1:8] == ["画面", "0/3 >", "声音", "0/1 >", "操控", "0/1 >"], str(rows[1:8]))

    uc.mem_write(in_folder, b"\x01")
    call(CORE_BASE + syms["rebuild_view"], ctx, 0)
    rows = render()
    print("--- image group rows ---")
    for row in rows:
        print("    " + row)
    check("the group page is titled 画面", bool(rows) and rows[0] == "画面", str(rows[:1]))
    check("the group page has a < Back row", "< Back" in rows, str(rows))
    check("the planned modules are shown as 未安装",
          rows.count("未安装") == 3, str(rows))
    check("the planned modules carry their Chinese labels",
          "滤镜与外观" in rows and "对焦包围" in rows and "屏幕校色" in rows, str(rows))

    print()
    print("FAILURES:", fails if fails else "none")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
