#!/usr/bin/env python3
"""Offline verification & ARMv7 Unicorn regression tests for src/mlv2 (ILCE-7C FW 2.00)."""
from __future__ import annotations

import re
import struct
import sys
import unittest
from pathlib import Path

import unicorn as uc
from unicorn import arm_const as A

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "src" / "mlv2"))

import a7c_fw200_layout as layout  # noqa: E402
import verify_elf_abi as abi  # noqa: E402
from pack_smod import extract_elf_text, fnv1a_32  # noqa: E402

SRC_MLV2 = ROOT / "src" / "mlv2"
BUILD_DIR = ROOT / ".lab" / "builds" / "mlv2-a7c"
BINS_DIR = ROOT / ".lab" / "bins"
ZVC_KO = ROOT / "refs" / "a7c-look-picker" / "vendor" / "zvc_fl4.ko"

REF_VIEW_BASE = 0x155E6000
REF_TESTCMD_BASE = 0x05660000
REF_SHIM_ADDR = 0x05662800
REF_LIBOBJ_BASE = 0x05D18000

SET_TEXT_OFF = layout.PLT_CONSTANTS["SET_TEXT"]["thumb_plt"]  # 0x00181C84
SET_MODE_OFF = layout.PLT_CONSTANTS["SET_MODE"]["thumb_plt"]  # 0x00188B7C
HOOK_SET_ROOT_OFF = layout.HOOKS["set_root"]["offset"]  # 0x007FA2E0
HOOK_REFRESH_OFF = layout.HOOKS["refresh"]["offset"]  # 0x007FA718
HOOK_OPEN_ITEM_OFF = layout.HOOKS["open_item"]["offset"]  # 0x007FACDC
ANCHOR_OFF = 0x00D9E550

EV_NEW_OFF = layout.LIBOBJ_SYMBOLS["_Znwj"]["offset"]  # 0x001084D0
EV_CTOR_OFF = layout.LIBOBJ_SYMBOLS["_ZN5EventC1Emhh"]["offset"] & ~1  # 0x00898B10
EV_PUSH_OFF = layout.LIBOBJ_SYMBOLS["_ZN12EventManager4pushEP5Eventb"]["offset"] & ~1  # 0x0089A0BC
EVMGR_DIRECT_OFF = layout.LIBOBJ_SYMBOLS["g_pEvtMgr"]["offset"]  # 0x01488EA0
MTL_HOOK_OFF = 0x064B54B6 - REF_LIBOBJ_BASE

MENU = 0x30000000
NODES = 0x31000000
STUBS = 0x32000000
TARGETS = 0x33000000
MMAP0 = 0x40000000
STACK = 0x50000000
STOP = 0x5F000000
EVMGR_OBJ = 0x35000000
ORIG12 = bytes.fromhex("2de9f04788b04ff014080122")


def _extract_define(text: str, macro: str) -> str:
    m = re.search(rf"^\s*#define\s+{re.escape(macro)}\s+(.+?)(?:/\*.*)?$", text, re.M)
    if not m:
        raise AssertionError(f"Missing #define {macro}")
    return m.group(1).strip()


def _relocate_shim_from_req(req_bytes: bytes, view_bias: int, testcmd_bias: int) -> tuple[int, bytes, dict[str, int]]:
    magic, ver, shim_addr, shim_size, e_sr, e_rf, e_oi, shim_fnv, n_v1 = struct.unpack_from("<9I", req_bytes, 0)
    assert magic == 0x5132484D and ver == 2
    off = 36 + n_v1 * 12
    shim = bytearray(req_bytes[off : off + shim_size])
    assert fnv1a_32(bytes(shim)) == shim_fnv
    off += shim_size
    nrel = struct.unpack_from("<I", req_bytes, off)[0]
    off += 4
    rels = struct.unpack_from(f"<{nrel}I", req_bytes, off)
    for r in rels:
        roff = r & 0x3FFFFFFF
        kind = r >> 30
        w = struct.unpack_from("<I", shim, roff)[0]
        w = (w + (view_bias if kind else testcmd_bias)) & 0xFFFFFFFF
        struct.pack_into("<I", shim, roff, w)
    entries = {
        "ml_hook_set_root": (e_sr + testcmd_bias) & 0xFFFFFFFF,
        "ml_hook_refresh": (e_rf + testcmd_bias) & 0xFFFFFFFF,
        "ml_hook_open_item": (e_oi + testcmd_bias) & 0xFFFFFFFF,
    }
    return (shim_addr + testcmd_bias) & 0xFFFFFFFF, bytes(shim), entries


class A7CUnicornHarness:
    """Minimal ARMv7 Thumb harness modeling ILCE-7C FW 2.00 viewUnified2.so + libObj.so."""

    def __init__(
        self,
        shim_at: int,
        shim_code: bytes,
        shim_entries: dict[str, int],
        files: dict[str, bytes],
        *,
        view_bias: int = 0,
        libobj_bias: int = 0,
    ):
        self.shim_at = shim_at
        self.shim_entries = shim_entries
        self.files = dict(files)
        self.view_bias = view_bias
        self.libobj_bias = libobj_bias
        self.fds: dict[int, list] = {}
        self.next_fd = 3
        self.mm_next = MMAP0
        self.texts: list[tuple[int, str]] = []
        self.set_mode_calls: list[tuple[int, int]] = []
        self.events_pushed: list[tuple[int, int, int, int]] = []
        self.log: list[str] = []

        self.view_base = (REF_VIEW_BASE + view_bias) & 0xFFFFFFFF
        self.libobj_base = (REF_LIBOBJ_BASE + libobj_bias) & 0xFFFFFFFF
        maps_text = (
            f"{self.view_base:08x}-{(self.view_base + 0x01000000):08x} r-xp 00000000 00:00 0 /usr/lib/viewUnified2.so\n"
            f"{self.libobj_base:08x}-{(self.libobj_base + 0x01500000):08x} r-xp 00000000 00:00 0 /usr/lib/libObj.so\n"
        ).encode()
        self.files["/proc/self/maps"] = maps_text

        m = self.m = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_THUMB)
        m.mem_map(self.shim_at & ~0xFFF, 0x2000, uc.UC_PROT_READ | uc.UC_PROT_EXEC)
        m.mem_write(self.shim_at, shim_code)

        # Map viewUnified2 PLT pages (SET_TEXT, SET_MODE) and V1_ANCHOR page
        mapped_pages: set[int] = set()
        for addr in (
            self.view_base + SET_TEXT_OFF,
            self.view_base + SET_MODE_OFF,
            self.view_base + HOOK_SET_ROOT_OFF,
            self.view_base + HOOK_REFRESH_OFF,
            self.view_base + HOOK_OPEN_ITEM_OFF,
            self.view_base + ANCHOR_OFF,
            self.libobj_base + EV_NEW_OFF,
            self.libobj_base + EV_CTOR_OFF,
            self.libobj_base + EV_PUSH_OFF,
            self.libobj_base + EVMGR_DIRECT_OFF,
            self.libobj_base + MTL_HOOK_OFF,
        ):
            pg = addr & ~0xFFF
            if pg not in mapped_pages:
                m.mem_map(pg, 0x2000)
                mapped_pages.add(pg)

        # Put Thumb PLT stub `bx pc; nop` bytes at libObj _Znwj (+0x1084d0) so if caller drops bit 0 it's detectable
        m.mem_write(self.libobj_base + EV_NEW_OFF, bytes.fromhex("7847c046"))
        m.mem_write(self.libobj_base + EVMGR_DIRECT_OFF, struct.pack("<I", EVMGR_OBJ))

        for base, size in (
            (MENU, 0x20000),
            (NODES, 0x10000),
            (STUBS, 0x1000),
            (TARGETS, 0x1000),
            (EVMGR_OBJ, 0x1000),
            (STACK - 0x10000, 0x10000),
            (STOP, 0x1000),
        ):
            m.mem_map(base, size)

        m.mem_write(TARGETS + 0x100, ORIG12)

        # Firmware root node: 6 tabs; vtable entries are stubs returning 0; tab5 props answer 1.
        vt = NODES + 0x1000
        m.mem_write(vt, struct.pack("<72I", *[(STUBS + 4 * i) | 1 for i in range(72)]))
        kids = NODES + 0x2000
        tabs = [NODES + 0x3000 + 0x40 * i for i in range(6)]
        for t in tabs:
            m.mem_write(t, struct.pack("<10I", vt, 0, 0, 0, 0, 2, 1, 0, 0, 0))
        m.mem_write(kids, struct.pack("<6I", *tabs))
        self.root = NODES
        m.mem_write(NODES, struct.pack("<10I", vt, kids, 6, 0, 0, 1, 1, 0, 0, 0))
        m.mem_write(MENU + 0x1F0, struct.pack("<I", 7))
        m.mem_write(MENU + 0x1F4, struct.pack("<I", 1))

        m.hook_add(uc.UC_HOOK_INTR, self.syscall)
        m.hook_add(uc.UC_HOOK_CODE, self.code)

    def mmap(self, n: int) -> int:
        a = self.mm_next
        n = (n + 0xFFF) & ~0xFFF
        self.m.mem_map(a, n)
        self.mm_next += n + 0x1000
        return a

    def ret(self, val: int = 0) -> None:
        self.m.reg_write(A.UC_ARM_REG_R0, val & 0xFFFFFFFF)
        self.m.reg_write(A.UC_ARM_REG_PC, self.m.reg_read(A.UC_ARM_REG_LR))

    def code(self, m: uc.Uc, pc: int, _size: int, _user) -> None:
        r = [m.reg_read(x) for x in (A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R2, A.UC_ARM_REG_R3)]
        if pc == STOP:
            m.emu_stop()
        elif pc in (
            self.view_base + HOOK_SET_ROOT_OFF + 0x10,
            self.view_base + HOOK_SET_ROOT_OFF + 0x1C,
            self.view_base + HOOK_OPEN_ITEM_OFF + 0x08,
        ):
            self.ret(0)
        elif pc == self.view_base + HOOK_REFRESH_OFF + 0x0E:
            sp = m.reg_read(A.UC_ARM_REG_SP)
            lr_saved = struct.unpack("<I", bytes(m.mem_read(sp + 140, 4)))[0]
            m.reg_write(A.UC_ARM_REG_SP, sp + 144)
            m.reg_write(A.UC_ARM_REG_R0, 0)
            m.reg_write(A.UC_ARM_REG_PC, lr_saved)
        elif pc == self.view_base + SET_TEXT_OFF:
            cpsr = m.reg_read(A.UC_ARM_REG_CPSR)
            assert cpsr & 0x20, "SET_TEXT must be entered in Thumb state (T-bit=1)"
            s = bytes(m.mem_read(r[1], 48)).split(b"\0")[0].decode(errors="replace")
            self.texts.append((r[0] - MENU, s))
            self.ret()
        elif pc == self.view_base + SET_MODE_OFF:
            cpsr = m.reg_read(A.UC_ARM_REG_CPSR)
            assert cpsr & 0x20, "SET_MODE must be entered in Thumb state (T-bit=1)"
            self.set_mode_calls.append((r[0] - MENU, r[1]))
            self.ret()
        elif pc == self.libobj_base + EV_NEW_OFF:
            cpsr = m.reg_read(A.UC_ARM_REG_CPSR)
            assert cpsr & 0x20, "_Znwj Thumb PLT stub must be entered in Thumb state (T-bit=1)"
            self.ret(self.mmap(max(r[0], 64)))
        elif pc == self.libobj_base + EV_CTOR_OFF:
            cpsr = m.reg_read(A.UC_ARM_REG_CPSR)
            assert cpsr & 0x20, "Event::Event must be entered in Thumb state"
            m.mem_write(r[0], struct.pack("<IBB2x", r[1], r[2] & 0xFF, r[3] & 0xFF))
            self.ret(r[0])
        elif pc == self.libobj_base + EV_PUSH_OFF:
            cpsr = m.reg_read(A.UC_ARM_REG_CPSR)
            assert cpsr & 0x20, "EventManager::push must be entered in Thumb state"
            ev_id, ev_t, ev_f = struct.unpack("<IBB", bytes(m.mem_read(r[1], 6)))
            self.events_pushed.append((r[0], ev_id, ev_t, ev_f))
            self.ret(1)
        elif STUBS <= pc < STUBS + 0x1000:
            i = (pc - STUBS) // 4
            if i in (23, 32):
                m.mem_write(r[2], struct.pack("<I", 7))
                self.ret(1)
            else:
                self.ret(0)

    def syscall(self, m: uc.Uc, _intno: int, _user) -> None:
        n = m.reg_read(A.UC_ARM_REG_R7)
        a = [
            m.reg_read(x)
            for x in (
                A.UC_ARM_REG_R0,
                A.UC_ARM_REG_R1,
                A.UC_ARM_REG_R2,
                A.UC_ARM_REG_R3,
                A.UC_ARM_REG_R4,
                A.UC_ARM_REG_R5,
            )
        ]
        res = 0
        if n == 5:
            path = bytes(m.mem_read(a[0], 120)).split(b"\0")[0].decode()
            if path.endswith("mod_loader.log"):
                res = 99
            elif a[1] in (0x241, 0x441):
                if a[1] == 0x241 or path not in self.files:
                    self.files[path] = b""
                res = self.next_fd
                self.next_fd += 1
                self.fds[res] = ["wfile", path, 0]
            elif a[1] & 0o40000:
                entries = {}
                prefix = path + "/"
                for p in self.files:
                    if p.startswith(prefix):
                        rem = p[len(prefix) :]
                        if "/" in rem:
                            entries[rem.split("/", 1)[0]] = 4
                        else:
                            entries.setdefault(rem, 8)
                if entries or path == "/tmp_bt/mods":
                    res = self.next_fd
                    self.next_fd += 1
                    self.fds[res] = ["dir", sorted(entries.items()), False]
                else:
                    res = -2
            elif path in self.files:
                res = self.next_fd
                self.next_fd += 1
                self.fds[res] = ["file", self.files[path], 0]
            else:
                res = -2
        elif n == 3:
            f = self.fds[a[0]]
            data = f[1][f[2] : f[2] + a[2]]
            m.mem_write(a[1], data)
            f[2] += len(data)
            res = len(data)
        elif n == 19:
            self.fds[a[0]][2] = a[1]
            res = a[1]
        elif n == 6:
            self.fds.pop(a[0], None)
        elif n == 4:
            data = bytes(m.mem_read(a[1], a[2]))
            if a[0] == 99:
                self.log.append(data.decode().strip())
            elif self.fds.get(a[0], [None])[0] == "wfile":
                self.files[self.fds[a[0]][1]] += data
            res = a[2]
        elif n == 217:
            f = self.fds[a[0]]
            if f[2]:
                res = 0
            else:
                buf = b""
                for name, dtype in f[1]:
                    nm = name.encode() + b"\0"
                    rl = (19 + len(nm) + 7) & ~7
                    buf += struct.pack("<QqHB", 1, 0, rl, dtype) + nm.ljust(rl - 19, b"\0")
                m.mem_write(a[1], buf)
                f[2] = True
                res = len(buf)
        elif n == 10:
            path = bytes(m.mem_read(a[0], 120)).split(b"\0")[0].decode()
            res = 0 if self.files.pop(path, None) is not None else -2
        elif n == 192:
            res = self.mmap(a[1])
        elif n == 125:
            m.mem_protect(a[0], a[1], uc.UC_PROT_ALL)
            res = 0
        elif n == 242:
            m.mem_write(a[2], struct.pack("<I", 1))
        elif n in (241, 0x0F0002):
            res = 0
        else:
            raise AssertionError(f"unexpected syscall {n}")
        m.reg_write(A.UC_ARM_REG_R0, res & 0xFFFFFFFF)

    def call(self, sym: str, *args: int) -> int:
        m = self.m
        for reg, v in zip((A.UC_ARM_REG_R0, A.UC_ARM_REG_R1), args):
            m.reg_write(reg, v)
        m.reg_write(A.UC_ARM_REG_SP, STACK - 0x100)
        m.reg_write(A.UC_ARM_REG_LR, STOP | 1)
        m.emu_start(self.shim_entries[sym] | 1, STOP, count=5_000_000)
        return m.reg_read(A.UC_ARM_REG_R0)

    def u32(self, a: int) -> int:
        return struct.unpack("<I", self.m.mem_read(a, 4))[0]

    def open_menu(self) -> list[str]:
        self.texts.clear()
        self.set_mode_calls.clear()
        self.call("ml_hook_set_root", MENU, self.root)
        self.call("ml_hook_refresh", MENU)
        return [t for off, t in self.texts if off != 0x5470]

    def items(self, page_idx: int = 0) -> list[int]:
        kids = self.u32(self.root + 4)
        tab = self.u32(kids + 24)
        pages = self.u32(tab + 4)
        page = self.u32(pages + 4 * page_idx)
        items = self.u32(page + 4)
        return [self.u32(items + 4 * i) for i in range(self.u32(page + 8))]

    def press(self, index: int, page_idx: int = 0) -> int:
        return self.call("ml_hook_open_item", MENU, self.items(page_idx)[index])


class TestMlv2A7C(unittest.TestCase):
    def test_source_matches_authoritative_layout(self) -> None:
        mlv2_h = (SRC_MLV2 / "mlv2.h").read_text(encoding="utf-8")
        a7c_sec = mlv2_h.split("#elif defined(MLV2_TARGET_A7C)", 1)[1].split("#else", 1)[0]
        self.assertEqual(int(_extract_define(a7c_sec, "MLV2_SET_TEXT_OFF").rstrip("u"), 0), SET_TEXT_OFF)
        self.assertEqual(int(_extract_define(a7c_sec, "MLV2_SET_MODE_OFF").rstrip("u"), 0), SET_MODE_OFF)
        self.assertNotIn("0x181c44", a7c_sec)
        self.assertNotIn("0x188b3c", a7c_sec)

        guard_c = (SRC_MLV2 / "mlv2_guard.c").read_text(encoding="utf-8")
        guard_sec = guard_c.split("#elif defined(MLV2_TARGET_A7C)", 1)[1].split("#else", 1)[0]
        self.assertIn("0x7fa2e0u", guard_sec)
        self.assertIn("0x7fa718u", guard_sec)
        self.assertIn("0x7facdcu", guard_sec)
        self.assertIn("0x9ff308u", guard_sec)
        self.assertIn("0x9ff388u", guard_sec)

        tramp_s = (SRC_MLV2 / "mlv2_trampoline.S").read_text(encoding="utf-8")
        tramp_sec = tramp_s.split("#elif defined(MLV2_TARGET_A7C)", 1)[1].split("#else", 1)[0]
        self.assertIn("0x7fa2e0", tramp_sec)
        self.assertIn("0x7fa718", tramp_sec)
        self.assertIn("0x7facdc", tramp_sec)

        core_c = (SRC_MLV2 / "core.c").read_text(encoding="utf-8")
        # The flat Mods page added a second A7C branch, so take the LAST one
        # (the libObj reference offsets) instead of the first.
        core_sec = core_c.split("#elif defined(MLV2_TARGET_A7C)")[-1].split("#else", 1)[0]
        self.assertIn("0x1488ea0u", core_sec)
        self.assertIn("0x001084d1u", core_sec)  # Thumb PLT stub bit 0 = 1!
        self.assertIn("0x00898b11u", core_sec)
        self.assertIn("0x0089a0bdu", core_sec)

        if BINS_DIR.is_dir():
            res = layout.verify_all_bins(BINS_DIR)
            self.assertTrue(res["libtestcmd_cave_zero"])

    def test_abi_gates(self) -> None:
        self.assertTrue(BUILD_DIR.is_dir(), f"Missing build directory {BUILD_DIR}")
        checks = [
            (BUILD_DIR / "core.o", "reloc", (2, 4, 0)),
            (BUILD_DIR / "test_mod.o", "reloc", (2, 4, 0)),
            (BUILD_DIR / "mlv2_guard_arm", "exec", (2, 4, 0)),
            (ZVC_KO, "kmod", (2, 4, 0)),
        ]
        compact = BUILD_DIR / "mlv2_guard_compact.elf"
        if compact.is_file():
            self.assertLess(compact.stat().st_size, 32768)
            checks.append((compact, "exec", (2, 4, 0)))
        for path, mode, max_glibc in checks:
            errs, _warns, _info = abi.inspect_elf(path.read_bytes(), mode, max_glibc)
            self.assertEqual(errs, [], f"ABI failure on {path}: {errs}")

    def _run_mlv2_scenarios(self, *, view_bias: int, testcmd_bias: int, libobj_bias: int) -> None:
        req = (BUILD_DIR / "mlv2.req").read_bytes()
        shim_at, shim_code, shim_entries = _relocate_shim_from_req(req, view_bias, testcmd_bias)
        core_bin = (BUILD_DIR / "core.bin").read_bytes()
        testmod = (BUILD_DIR / "TestMod.mod").read_bytes()
        actionmod = (BUILD_DIR / "ActionTest.mod").read_bytes()
        submod = (BUILD_DIR / "SubmenuTest.mod").read_bytes()

        cam = A7CUnicornHarness(
            shim_at,
            shim_code,
            shim_entries,
            {
                "/tmp_bt/mlv2/core.bin": core_bin,
                "/tmp_bt/mods/TestMod.mod": testmod,
                "/tmp_bt/mods/ActionTest.mod": actionmod,
                "/tmp_bt/mods/SubmenuTest.mod": submod,
            },
            view_bias=view_bias,
            libobj_bias=libobj_bias,
        )

        texts = cam.open_menu()
        self.assertEqual(cam.u32(cam.root + 8), 7)
        self.assertIn((0x97C, 3), cam.set_mode_calls)
        self.assertIn("Mods", [t for off, t in cam.texts if off == 0x5470])
        self.assertEqual(
            texts,
            [
                "Submenu Test",
                "OFF >",
                "Test Mod",
                "OFF",
                "USB Streaming Test",
                "",
            ],
        )
        anchor = (REF_VIEW_BASE + view_bias + ANCHOR_OFF) & 0xFFFFFFFF
        self.assertEqual(cam.u32(anchor), 0x444F4D53)

        # Toggle TestMod.mod (index 1) ON -> verify hook & t_counter == 1 -> OFF -> verify restore
        _, _tcode, tsyms = extract_elf_text((BUILD_DIR / "test_mod.elf").read_bytes(), expected_code_addr=0)
        cam.press(1)
        hook = bytes(cam.m.mem_read(TARGETS + 0x100, 12))
        entry = struct.unpack("<I", hook[8:12])[0]
        base = entry - tsyms["t_hook"]
        self.assertEqual(hook[:8], bytes.fromhex("dff804f000bf00bf"))
        self.assertEqual(cam.u32(base + tsyms["t_counter"]), 1)
        cam.press(1)
        self.assertEqual(bytes(cam.m.mem_read(TARGETS + 0x100, 12)), ORIG12)
        self.assertEqual(cam.u32(base + tsyms["t_counter"]), 0x101)

        # Trigger ActionTest.mod (index 2): invokes post_menu_key() -> Thumb _Znwj -> EventManager::push
        cam.events_pushed.clear()
        cam.press(2)
        self.assertEqual(len(cam.events_pushed), 1)
        mgr, ev_id, ev_t, ev_f = cam.events_pushed[0]
        self.assertEqual((mgr, ev_id, ev_t, ev_f), (EVMGR_OBJ, 0x150100F2, 4, 1))
        self.assertTrue(any(line.startswith("action_close ") for line in cam.log))

        # Open SubmenuTest.mod (index 0) -> toggle Mod Status (idx 1) ON -> edit item (idx 2) -> Back (idx 0)
        cam.texts.clear()
        cam.press(0)
        sub_texts = [t for off, t in cam.texts if off != 0x5470]
        self.assertEqual(sub_texts[:4], ["< Back", "", "Mod Status", "OFF"])
        cam.press(1)  # toggle ON
        cam.press(2)  # live edit option -> calls t_cfg(2), adds 0x1000 to t_counter
        self.assertTrue(any(line.startswith("mod_cfg ") for line in cam.log))
        cam.press(1)  # toggle OFF cleanly
        cam.press(0)  # < Back

    def test_unicorn_a7c_reference_layout(self) -> None:
        self._run_mlv2_scenarios(view_bias=0, testcmd_bias=0, libobj_bias=0)

    def test_unicorn_a7c_relocated_layout(self) -> None:
        self._run_mlv2_scenarios(
            view_bias=(-0x014FA000) & 0xFFFFFFFF,
            testcmd_bias=0x00081000,
            libobj_bias=0x00200000,
        )


if __name__ == "__main__":
    unittest.main()
