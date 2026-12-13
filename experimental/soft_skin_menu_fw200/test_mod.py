"""Offline execution check for SoftSkinMenu.mod (requires Unicorn)."""

from pathlib import Path
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_SP


HERE = Path(__file__).resolve().parent
REF_BASE = 0x155E6000
CODE_BASE = 0x30000000
STOP = 0x60000000
ROOT_OFF = 0xD13740
CHILD_OFF = 0xB9523C
INST_OFF = 0x2F180C


def fnv1a(data):
    value = 0x811C9DC5
    for byte in data:
        value = ((value ^ byte) * 0x01000193) & 0xFFFFFFFF
    return value


def load_mod():
    blob = (HERE / "SoftSkinMenu.mod").read_bytes()
    magic, version, flags, _, size, checksum, bss, on, off, hooks = struct.unpack_from(
        "<III32s6I", blob
    )
    assert (magic, version, flags, bss, hooks) == (0x444F4D53, 2, 4, 0, 0)
    code = bytearray(blob[68:68 + size])
    assert fnv1a(code) == checksum
    at = 68 + size
    reloc_magic, lib_count, word_count = struct.unpack_from("<IHH", blob, at)
    assert (reloc_magic, lib_count, word_count) == (0x31434C52, 1, 1)
    lo, hi, libname = struct.unpack_from("<II24s", blob, at + 8)
    assert (lo, hi, libname.rstrip(b"\0")) == (
        REF_BASE, 0x16385000, b"viewUnified2.so"
    )
    (word_off,) = struct.unpack_from("<I", blob, at + 40)
    assert len(blob) == at + 48
    assert fnv1a(blob[at:-4]) == struct.unpack_from("<I", blob, len(blob) - 4)[0]
    assert word_off == 0x28
    assert struct.unpack_from("<I", code, word_off)[0] == REF_BASE
    assert (on, off) == (1, 139)
    return code, on, off, word_off


def run_entry(base, entry, wrong_instruction=False, wrong_children=False, start_count=3):
    code, on, off, word_off = load_mod()
    struct.pack_into("<I", code, word_off, base)
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(CODE_BASE, 0x1000)
    uc.mem_write(CODE_BASE, bytes(code))
    uc.mem_map(0x50000000, 0x2000)
    uc.mem_map(STOP, 0x1000)
    for lib_off in (ROOT_OFF, CHILD_OFF, INST_OFF):
        uc.mem_map((base + lib_off) & ~0xFFF, 0x1000)
    uc.mem_write(base + INST_OFF, b"\x04\x22" if wrong_instruction else b"\x03\x22")
    uc.mem_write(base + CHILD_OFF, struct.pack("<4I", *(0x70000000 + 4 * i for i in range(4))))
    children = base + CHILD_OFF + (4 if wrong_children else 0)
    uc.mem_write(base + ROOT_OFF, struct.pack("<3I", 0x70001000, children, start_count))
    uc.reg_write(UC_ARM_REG_SP, 0x50002000)
    uc.reg_write(UC_ARM_REG_LR, STOP | 1)
    uc.emu_start(CODE_BASE + (on if entry == "on" else off), STOP, count=300)
    return struct.unpack("<I", uc.mem_read(base + ROOT_OFF + 8, 4))[0]


def run_case(base, wrong_instruction=False, wrong_children=False, start_count=3):
    args = dict(wrong_instruction=wrong_instruction, wrong_children=wrong_children)
    after_on = run_entry(base, "on", start_count=start_count, **args)
    after_off = run_entry(base, "off", start_count=after_on, **args)
    return after_on, after_off


def main():
    for base in (0x40000000, 0x42000000):
        assert run_case(base) == (4, 3)
        assert run_entry(base, "on", start_count=4) == 4
        assert run_entry(base, "off", start_count=3) == 3
        assert run_case(base, wrong_instruction=True) == (3, 3)
        assert run_case(base, wrong_children=True) == (3, 3)
        assert run_case(base, start_count=5) == (5, 5)
    print("PASS: relocations, ON/OFF, repeat calls, and three mismatch guards at two load bases")


if __name__ == "__main__":
    main()
