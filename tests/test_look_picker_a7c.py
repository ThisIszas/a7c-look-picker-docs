"""Offline verification & Unicorn Thumb/ARM tests for ILCE-7C FW 2.00 LookPicker.mod & zvc_ctl.elf."""

import hashlib
import json
import struct
import subprocess
import sys
import unittest
from pathlib import Path

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as A

ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = ROOT / ".lab" / "builds" / "look-a7c"
BINS_DIR = ROOT / ".lab" / "bins"
VENDOR_DIR = ROOT / "refs" / "a7c-look-picker" / "vendor"
FIXTURE_DIR = ROOT / "tests" / "fixtures"

def _default18_path() -> Path:
    """18-look ZVLOOK01 v1 pack used as the simulated SD-card file.

    Repo-local fixture (tests/fixtures/default-18.bin, see its README for
    provenance) is authoritative; the legacy third-party clone is a fallback.
    """
    local = FIXTURE_DIR / "default-18.bin"
    if local.is_file():
        return local
    return ROOT / "refs" / "ZV-E10-Custom-LUT" / "looks" / "bundles" / "default-18.bin"


D18_PATH = _default18_path()
MOD_PATH = BUILD_DIR / "LookPicker.mod"
CTL_PATH = BUILD_DIR / "zvc_ctl.elf"
SYM_PATH = BUILD_DIR / "lp.sym"

SMOD_MAGIC = 0x444F4D53
RELOC_MAGIC = 0x31434C52
SMOD_V2_FLAG_RELOC = 4
SMOD_V2_FLAG_ACTION = 16
LP_MAGIC = 0x4C504B32  # "LPK2"
BSS_BYTES = 49152

REF_LIBOBJ_LO, REF_LIBOBJ_HI = 0x05D00000, 0x07190000
HOOK_EVENT_PUSH_OFF = 0x0089A0BC
ORIG_EVENT_PUSH = bytes.fromhex("2de9f04184b0044602af0846")

ZVC_FD_SEL = 0x7E57
ZVC_FD_STAT = 0x7E59
ZVC_FD_LOAD = 0x7E5C
ZVC_FD_APPLY = 0x7E5D
ZVC_FD_CATALOG = 0x7E5E
ZVC_CATALOG_DIGEST = 0x5C6715FF
ZVC_CATALOG_COMMIT = 0x100
ZVC_CATALOG_VERIFY = 0x102
ZVC_CATALOG_ABORT = 0x261
ZVC_NEUTRAL_WORD = 9 | (9 << 5) | (9 << 10) | (9 << 15) | (0 << 20) | (10 << 24)

sys.path.insert(0, str(ROOT / "tools"))
import a7c_pack_lut_bundle as lut_packer  # noqa: E402

KEY_ENTER_PRESS = 0x15010042
KEY_ENTER_REL = 0x15010041
KEY_UP_PRESS = 0x15010052
KEY_DOWN_PRESS = 0x15010062
KEY_RIGHT_PRESS = 0x15010072
KEY_LEFT_PRESS = 0x15010082
KEY_WHEEL_CW = 0x15010092
KEY_WHEEL_CCW = 0x150100A2
KEY_MENU_PRESS = 0x150100F2
KEY_MENU_REL = 0x150100F1
KEY_MENU_EVENT = 0x15010102


def pack_adjust(con=0, sat=0, hi=0, shd=0, fad=0, st=10):
    return (
        ((con + 9) & 0x1F)
        | (((sat + 9) & 0x1F) << 5)
        | (((hi + 9) & 0x1F) << 10)
        | (((shd + 9) & 0x1F) << 15)
        | ((fad & 0xF) << 20)
        | ((st & 0xF) << 24)
    )


def _fat32_lfn_entries(name: str, short83: bytes, clu: int, size: int, is_dir: bool) -> bytes:
    # Build FAT32 LFN (UCS-2) + 8.3 entry
    chk = 0
    for b in short83:
        chk = (((chk & 1) << 7) | (chk >> 1)) + b
        chk &= 0xFF
    u16 = [ord(c) for c in name] + [0]
    while len(u16) % 13 != 0:
        u16.append(0xFFFF)
    n_lfn = len(u16) // 13
    out = bytearray()
    offs = (1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30)
    for seq in range(n_lfn, 0, -1):
        ent = bytearray(32)
        ent[0] = seq | (0x40 if seq == n_lfn else 0)
        ent[11] = 0x0F
        ent[13] = chk
        chunk = u16[(seq - 1) * 13 : seq * 13]
        for idx, off in enumerate(offs):
            struct.pack_into("<H", ent, off, chunk[idx])
        out.extend(ent)
    s = bytearray(32)
    s[0:11] = short83
    s[11] = 0x10 if is_dir else 0x20
    struct.pack_into("<H", s, 20, (clu >> 16) & 0xFFFF)
    struct.pack_into("<H", s, 26, clu & 0xFFFF)
    struct.pack_into("<I", s, 28, 0 if is_dir else size)
    out.extend(s)
    return bytes(out)


def build_sparse_fat32_mbr_image(bundle_name: str, bundle_bytes: bytes) -> dict[int, bytes]:
    """Build a minimal MBR + FAT32 sparse sector map with /ZVC/<bundle_name> chained across 2 clusters."""
    sectors: dict[int, bytes] = {}
    part_lba = 2048
    rsvd = 32
    nfats = 2
    fatsz = 128
    spc = 8  # 4 KiB clusters
    data_lba = rsvd + nfats * fatsz
    tot_sec = 65536

    mbr = bytearray(512)
    struct.pack_into("<B3xB3xII", mbr, 446, 0x00, 0x0C, part_lba, tot_sec)
    struct.pack_into("<H", mbr, 510, 0xAA55)
    sectors[0] = bytes(mbr)

    vbr = bytearray(512)
    vbr[3:11] = b"MSDOS5.0"
    struct.pack_into("<HBHBHHBHHHII", vbr, 11, 512, spc, rsvd, nfats, 0, 0, 0xF8, 0, 63, 255, part_lba, tot_sec)
    struct.pack_into("<IIH", vbr, 36, fatsz, 0, 0)
    struct.pack_into("<I", vbr, 44, 2)  # root_cluster = 2
    struct.pack_into("<H", vbr, 510, 0xAA55)
    sectors[part_lba] = bytes(vbr)

    # FAT sector 0 (clusters 0..127)
    fat = bytearray(512)
    struct.pack_into("<IIII", fat, 0, 0x0FFFFFF8, 0x0FFFFFFF, 0x0FFFFFFF, 0x0FFFFFFF)
    # File chained non-contiguously: cluster 4 -> cluster 7 -> EOC, plus extra clusters if > 8 KiB
    csize = spc * 512
    n_clu = (len(bundle_bytes) + csize - 1) // csize
    chain = [4, 7] + list(range(8, 8 + max(0, n_clu - 2)))
    for i, c in enumerate(chain):
        nxt = chain[i + 1] if i + 1 < len(chain) else 0x0FFFFFFF
        struct.pack_into("<I", fat, c * 4, nxt)
    sectors[part_lba + rsvd] = bytes(fat)

    def write_cluster_data(clu: int, data: bytes):
        lba0 = part_lba + data_lba + (clu - 2) * spc
        padded = data.ljust(((len(data) + 511) // 512) * 512, b"\0")
        for s_off in range(0, len(padded), 512):
            sectors[lba0 + (s_off // 512)] = padded[s_off : s_off + 512]

    # Root cluster 2: ZVC directory at cluster 3
    root_dir = _fat32_lfn_entries("ZVC", b"ZVC        ", 3, 0, True)
    write_cluster_data(2, root_dir)

    # ZVC cluster 3: bundle file at chain[0]
    zvc_dir = _fat32_lfn_entries(bundle_name, b"PACK01  BIN", chain[0], len(bundle_bytes), False)
    write_cluster_data(3, zvc_dir)

    for i, c in enumerate(chain):
        write_cluster_data(c, bundle_bytes[i * csize : (i + 1) * csize])
    return sectors


def _exfat_entries(name: str, first_clu: int, size: int, is_dir: bool, no_chain: bool) -> bytes:
    n_name = (len(name) + 14) // 15
    out = bytearray()
    e85 = bytearray(32)
    e85[0] = 0x85
    e85[1] = 1 + n_name
    struct.pack_into("<H", e85, 4, 0x10 if is_dir else 0x20)
    out.extend(e85)

    ec0 = bytearray(32)
    ec0[0] = 0xC0
    ec0[1] = 0x02 if no_chain else 0x00
    ec0[3] = len(name)
    struct.pack_into("<Q", ec0, 8, size)
    struct.pack_into("<I", ec0, 20, first_clu)
    struct.pack_into("<Q", ec0, 24, size)
    out.extend(ec0)

    for idx in range(n_name):
        ec1 = bytearray(32)
        ec1[0] = 0xC1
        seg = name[idx * 15 : (idx + 1) * 15]
        for j, ch in enumerate(seg):
            struct.pack_into("<H", ec1, 2 + j * 2, ord(ch))
        out.extend(ec1)
    return bytes(out)


def build_sparse_exfat_64bit_image(bundle_name: str, bundle_bytes: bytes) -> dict[int, bytes]:
    """Build a >4 GiB sparse exFAT MBR image verifying 64-bit _llseek sector addressing."""
    sectors: dict[int, bytes] = {}
    part_lba = 2048
    fat_off = 24
    fat_len = 8192
    heap_off = 10240
    spc_shift = 6  # 64 sectors = 32 KiB clusters
    spc = 1 << spc_shift
    clu_cnt = 160000
    vol_len = heap_off + clu_cnt * spc + 1024

    mbr = bytearray(512)
    struct.pack_into("<B3xB3xII", mbr, 446, 0x00, 0x07, part_lba, 0xFFFFFFFF)
    struct.pack_into("<H", mbr, 510, 0xAA55)
    sectors[0] = bytes(mbr)

    vbr = bytearray(512)
    vbr[3:11] = b"EXFAT   "
    struct.pack_into("<QIIIII", vbr, 72, vol_len, fat_off, fat_len, heap_off, clu_cnt, 2)
    vbr[108] = 9  # 512 B sectors
    vbr[109] = spc_shift
    vbr[110] = 1
    struct.pack_into("<H", vbr, 510, 0xAA55)
    sectors[part_lba] = bytes(vbr)

    def write_cluster_data(clu: int, data: bytes):
        lba0 = part_lba + heap_off + (clu - 2) * spc
        padded = data.ljust(((len(data) + 511) // 512) * 512, b"\0")
        for s_off in range(0, len(padded), 512):
            sectors[lba0 + (s_off // 512)] = padded[s_off : s_off + 512]

    # Put /ZVC dir at cluster 131072 and bundle at cluster 131073 -> byte offset > 4.3 GiB!
    zvc_clu = 131072
    file_clu = 131073
    assert (part_lba + heap_off + (zvc_clu - 2) * spc) * 512 > 0x100000000

    root_dir = _exfat_entries("ZVC", zvc_clu, spc * 512, True, True)
    write_cluster_data(2, root_dir)

    zvc_dir = _exfat_entries(bundle_name, file_clu, len(bundle_bytes), False, True)
    write_cluster_data(zvc_clu, zvc_dir)
    write_cluster_data(file_clu, bundle_bytes)
    return sectors

LIBOBJ_SYMS = {
    "_ZN2ux6wgtsys6WidgetC1Ev": 0x006192ED,
    "_ZN9GEN_PanelC1Ev": 0x00435FF9,
    "_ZN9GEN_LabelC1Ev": 0x003E8AA9,
    "_ZN2ux6wgtsys6Widget10setLayerIDERKNS_4core2IDE": 0x0061924D,
    "_ZN2ux6wgtsys6Widget11setLocalPosERKNS_4core7Vector2E": 0x0061919D,
    "_ZN2ux6wgtsys6Widget14setFilterColorERKN6stella6CColorE": 0x006191D5,
    "_ZN2ux6wgtsys6Widget13setLocalScaleERKNS_4core7Vector2E": 0x006191F1,
    "_ZN9GEN_Panel7setSizeEff": 0x0043643B,
    "_ZN9GEN_Panel11setEdgeSizeEff": 0x0043641F,
    "_ZN9GEN_Panel18setEdgeColorDirectERKN6stella6CColorE": 0x00435EFB,
    "_ZN9GEN_Label7setSizeEff": 0x003E90E9,
    "_ZN9GEN_Label13setTextDirectEPKc": 0x003E8637,
    "_ZN9GEN_Label18setHorizontalAlignEj": 0x003E86A5,
    "_ZN9GEN_Label16setVerticalAlignE17WGT_VerticalAlign": 0x003E87F3,
    "_ZN9GEN_Label7setFontEj": 0x003E8717,
    "_ZN9GEN_Panel14setColorDirectERKN6stella6CColorE": 0x00435F31,
    "_ZN2ux6wgtsys5Layer9setActiveEb": 0x0061AE6F,
    "_ZN2ux6wgtsys5Layer8setClearEb": 0x0061AE99,
    "_ZN2ux6wgtsys10WidgetBase10setAnimateEb": 0x00632691,
    "_ZN2ux6wgtsys10WidgetBase9onAnimateEv": 0x00632333,
    "_ZN2ux6wgtsys9LayerBase8moveLastEv": 0x0062D071,
    "_ZN2ux4core2ID5genIDEPKc": 0x0066D49D,
    "_ZN2ux6wgtsys12WidgetSystem15sys_getInstanceEv": 0x0061CA71,
    "_ZN2ux6wgtsys12WidgetSystem11createLayerERKNS_4core2IDE": 0x0061CC89,
    "_ZNK2ux6wgtsys12WidgetSystem8getLayerERKNS_4core2IDE": 0x0061E791,
    "_ZN9GEN_LabelD1Ev": 0x003E94D9,
    "_ZN9GEN_PanelD1Ev": 0x00435F69,
    "_ZN2ux6wgtsys6WidgetD2Ev": 0x006192A9,
    "_ZNK2ux6wgtsys12WidgetSystem24getMousePosInFramebufferEhRsS2_": 0x0061CD59,
    "_ZNK2ux6wgtsys12WidgetSystem13getMouseStateEhh": 0x0061CD85,
    "_ZN10InfraInput11GetInstanceEv": 0x008B8AFD,
    "_ZN10InfraInput14GetEventStatusEiiP16_InfraInputEvent": 0x008B925D,
}


def fnv1a_32(data: bytes, init: int = 0x811C9DC5) -> int:
    h = init
    for b in data:
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def parse_smod_v2(blob: bytes):
    magic, ver, flags, name, code_size, fnv, bss, on_off, off_off, hook_count = struct.unpack_from(
        "<III32s6I", blob
    )
    hooks = []
    pos = 68
    for _ in range(hook_count):
        target, size, fix = struct.unpack_from("<IBB", blob, pos)
        orig = blob[pos + 8 : pos + 8 + size]
        tmpl = blob[pos + 24 : pos + 24 + size]
        hooks.append((target, orig, tmpl, fix))
        pos += 40
    code = blob[pos : pos + code_size]
    tail = blob[pos + code_size :]
    return {
        "magic": magic,
        "version": ver,
        "flags": flags,
        "name": name.rstrip(b"\0").decode("ascii"),
        "code_size": code_size,
        "fnv": fnv,
        "bss": bss,
        "on_off": on_off,
        "off_off": off_off,
        "hooks": hooks,
        "code": code,
        "tail": tail,
    }


def parse_rlc1(tail: bytes):
    magic, nlib, nrel = struct.unpack_from("<IHH", tail, 0)
    assert magic == RELOC_MAGIC
    pos = 8
    libs = []
    for _ in range(nlib):
        lo, hi, name_raw = struct.unpack_from("<II24s", tail, pos)
        libs.append((lo, hi, name_raw.split(b"\0", 1)[0].decode("ascii")))
        pos += 32
    rels = list(struct.unpack_from(f"<{nrel}I", tail, pos))
    pos += 4 * nrel
    crc, = struct.unpack_from("<I", tail, pos)
    assert crc == fnv1a_32(tail[:pos])
    return libs, rels


def parse_syms():
    syms = {}
    for line in SYM_PATH.read_text().splitlines():
        parts = line.split()
        if len(parts) == 3:
            syms[parts[2]] = int(parts[0], 16)
    return syms


def enable_vfp(emu: uc.Uc):
    cpacr = emu.reg_read(A.UC_ARM_REG_C1_C0_2)
    emu.reg_write(A.UC_ARM_REG_C1_C0_2, cpacr | (0xF << 20))
    emu.reg_write(A.UC_ARM_REG_FPEXC, 0x40000000)


class TestLookPickerA7C(unittest.TestCase):
    def test_smod_v2_and_abi_gates(self):
        self.assertTrue(MOD_PATH.is_file(), f"Missing {MOD_PATH}")
        self.assertTrue(CTL_PATH.is_file(), f"Missing {CTL_PATH}")
        blob = MOD_PATH.read_bytes()
        mod = parse_smod_v2(blob)
        self.assertEqual(mod["magic"], SMOD_MAGIC)
        self.assertEqual(mod["version"], 2)
        self.assertEqual(mod["flags"], SMOD_V2_FLAG_RELOC | SMOD_V2_FLAG_ACTION)
        self.assertEqual(mod["off_off"], 0)
        self.assertEqual(mod["name"], "Look Picker")
        self.assertEqual(mod["bss"], BSS_BYTES)
        self.assertEqual(fnv1a_32(mod["code"]), mod["fnv"])
        self.assertEqual(len(mod["hooks"]), 1)
        t0, o0, tmpl0, fix0 = mod["hooks"][0]
        self.assertEqual(t0, REF_LIBOBJ_LO + HOOK_EVENT_PUSH_OFF)
        self.assertEqual(o0, ORIG_EVENT_PUSH)
        self.assertEqual(len(tmpl0), 12)
        self.assertEqual(fix0, 8)

        libs, rels = parse_rlc1(mod["tail"])
        self.assertEqual(libs, [(REF_LIBOBJ_LO, REF_LIBOBJ_HI, "libObj.so")])
        self.assertGreaterEqual(len(rels), 23)
        dis = (BUILD_DIR / "lp.dis").read_text(encoding="utf-8", errors="replace")
        self.assertNotIn("movt", dis)

        pack = json.loads((BUILD_DIR / "pack.json").read_text())
        self.assertEqual(pack["name"], "Look Picker")

        for args in (
            ["--mode", "reloc", str(BUILD_DIR / "lp.o")],
            ["--mode", "reloc", str(BUILD_DIR / "lp_tramp.o")],
            ["--mode", "exec", str(CTL_PATH)],
            ["--mode", "kmod", str(VENDOR_DIR / "zvc_fl4.ko")],
        ):
            r = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "verify_elf_abi.py"), *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            self.assertEqual(
                r.returncode, 0, (r.stdout or "") + (r.stderr or "")
            )

    def test_stock_binary_locks_and_symbols(self):
        libobj_path = BINS_DIR / "libObj.so"
        self.assertEqual(
            hashlib.sha256(libobj_path.read_bytes()).hexdigest(),
            "ac07a5dfb140381bf95813a76794d83437726231a740928e590be8d4ea5dfdbd",
        )
        self.assertEqual(
            hashlib.sha256((VENDOR_DIR / "zvc_fl4.ko").read_bytes()).hexdigest(),
            "cc8bc5de7c0db6a613d11c8b2556f6ad621f3a865814607bc5153db853649963",
        )
        self.assertEqual(
            hashlib.sha256((VENDOR_DIR / "zvc_all_sel1.elf").read_bytes()).hexdigest(),
            "44cf951401996c313be43f75b3a5bf2eab92df3d52857ad8b0bcbfe3bb09ca74",
        )

        with open(libobj_path, "rb") as fh:
            ef = ELFFile(fh)
            dynsym = {
                s.name: s["st_value"]
                for s in ef.get_section_by_name(".dynsym").iter_symbols()
                if s["st_shndx"] != "SHN_UNDEF"
            }
        for name, expected_val in LIBOBJ_SYMS.items():
            self.assertEqual(dynsym.get(name), expected_val, f"Symbol mismatch for {name}")

        raw_libobj = libobj_path.read_bytes()
        self.assertEqual(
            raw_libobj[HOOK_EVENT_PUSH_OFF : HOOK_EVENT_PUSH_OFF + 12],
            ORIG_EVENT_PUSH,
        )
        self.assertEqual(
            raw_libobj[0x0061E7AE:0x0061E7B6],
            bytes.fromhex("b0b500affff7c5ff"),
        )

    def test_unicorn_zvc_ctl_syscalls(self):
        sel_packets = (VENDOR_DIR / "zvc_all_sel1.elf").read_bytes()[0x1000:0xA000]

        def run_cli(argv):
            emu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_ARM)
            enable_vfp(emu)
            with open(CTL_PATH, "rb") as fh:
                ef = ELFFile(fh)
                entry = ef.header["e_entry"]
                for seg in ef.iter_segments():
                    if seg["p_type"] != "PT_LOAD":
                        continue
                    vaddr = seg["p_vaddr"] & ~0xFFF
                    end = (seg["p_vaddr"] + seg["p_memsz"] + 0xFFF) & ~0xFFF
                    emu.mem_map(vaddr, end - vaddr)
                    emu.mem_write(seg["p_vaddr"], seg.data())

            sp = 0x20000000
            emu.mem_map(sp - 0x4000, 0x8000)
            arg_str_addr = sp + 0x100
            ptrs = []
            for a in argv:
                b = a.encode("ascii") + b"\0"
                emu.mem_write(arg_str_addr, b)
                ptrs.append(arg_str_addr)
                arg_str_addr += len(b)
            sp_top = sp - (len(ptrs) + 2) * 4
            emu.mem_write(sp_top, struct.pack(f"<I{len(ptrs)}II", len(ptrs), *ptrs, 0))
            emu.reg_write(A.UC_ARM_REG_SP, sp_top)

            calls = []
            stdout = bytearray()

            def on_intr(u, intno, _):
                if intno != 2:
                    return
                r7 = u.reg_read(A.UC_ARM_REG_R7)
                r0 = u.reg_read(A.UC_ARM_REG_R0)
                r1 = u.reg_read(A.UC_ARM_REG_R1)
                r2 = u.reg_read(A.UC_ARM_REG_R2)
                if r7 == 1:
                    calls.append(("exit", r0))
                    u.emu_stop()
                    return
                if r7 == 4:
                    if r0 in (1, 2):
                        stdout.extend(bytes(u.mem_read(r1, r2)))
                        u.reg_write(A.UC_ARM_REG_R0, r2)
                    elif r0 == ZVC_FD_LOAD:
                        pkt = bytes(u.mem_read(r1, r2))
                        calls.append(("FD_LOAD", r2, pkt))
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                    else:
                        calls.append((r0, r1, r2))
                        u.reg_write(A.UC_ARM_REG_R0, 0)

            emu.hook_add(uc.UC_HOOK_INTR, on_intr)
            emu.emu_start(entry, 0, count=200000)
            return calls, stdout.decode("ascii", "replace")

        calls_load, out_load = run_cli(["zvc_ctl", "load"])
        loads = [c for c in calls_load if c[0] == "FD_LOAD"]
        self.assertEqual(len(loads), 18)
        for idx, (_, size, pkt) in enumerate(loads):
            self.assertEqual(size, 2048)
            self.assertEqual(pkt, sel_packets[idx * 2048 : (idx + 1) * 2048])
        self.assertEqual(calls_load[0], (ZVC_FD_CATALOG, 0, 18))
        self.assertIn((ZVC_FD_CATALOG, ZVC_CATALOG_DIGEST, ZVC_CATALOG_COMMIT), calls_load)
        self.assertIn((ZVC_FD_APPLY, ZVC_NEUTRAL_WORD, 0), calls_load)
        self.assertIn(("exit", 0), calls_load)
        self.assertIn("ZVC_LOAD_OK count=18 apply0_rc=0", out_load)

        calls_apply, out_apply = run_cli(["zvc_ctl", "apply", "13"])
        self.assertIn((ZVC_FD_APPLY, ZVC_NEUTRAL_WORD, 13), calls_apply)
        self.assertIn(("exit", 0), calls_apply)
        self.assertIn("ZVC_APPLY slot=13 rc=0", out_apply)

    def test_unicorn_look_picker_relocated_ui_dpad_and_touch(self):
        blob = MOD_PATH.read_bytes()
        mod = parse_smod_v2(blob)
        libs, rels = parse_rlc1(mod["tail"])
        syms = parse_syms()

        libobj_base = 0x06031000  # non-zero shifted base (+0x331000, same as qemu-a7c)
        bias = libobj_base - REF_LIBOBJ_LO
        mod_base = 0x04A00000

        code = bytearray(mod["code"])
        for word_ref in rels:
            off = word_ref & 0x00FFFFFF
            val = struct.unpack_from("<I", code, off)[0] + bias
            struct.pack_into("<I", code, off, val)

        emu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_ARM)
        enable_vfp(emu)

        # Map mod + BSS, libObj stub page(s), and runtime objects/stack
        emu.mem_map(mod_base, 0x20000)
        emu.mem_write(mod_base, bytes(code))
        bss_base = mod_base + len(code)

        # Map relocated libObj spans used by hooks and stubs
        emu.mem_map(libobj_base + 0x003E0000, 0x00060000)  # GEN_Label / GEN_Panel
        emu.mem_map(libobj_base + 0x00610000, 0x00070000)  # wgtsys / ID
        emu.mem_map(libobj_base + 0x00890000, 0x00030000)  # EventManager / InfraInput

        # Patch EventManager::push hook template from SMOD v2
        hk_target, hk_orig, hk_tmpl, hk_fix = mod["hooks"][0]
        hk_addr = hk_target + bias
        emu.mem_write(hk_addr, hk_orig)
        tmpl = bytearray(hk_tmpl)
        fn_off = struct.unpack_from("<I", tmpl, hk_fix)[0]
        struct.pack_into("<I", tmpl, hk_fix, mod_base + fn_off)
        emu.mem_write(hk_addr, bytes(tmpl))

        # Build mock WidgetBase vtable (orig - 2 .. orig + 40), slot 32 == onAnimate
        DATA_BASE = 0x18000000
        emu.mem_map(DATA_BASE, 0x10000)
        WIDGET_VT_MEM = DATA_BASE + 0x100
        on_anim_rel = libobj_base + LIBOBJ_SYMS["_ZN2ux6wgtsys10WidgetBase9onAnimateEv"]
        struct.pack_into("<I", (buf := bytearray(44 * 4)), (2 + 32) * 4, on_anim_rel)
        emu.mem_write(WIDGET_VT_MEM, bytes(buf))
        WIDGET_VPTR = WIDGET_VT_MEM + 8

        SYS_OBJ = DATA_BASE + 0x1000
        KEYS_OBJ = DATA_BASE + 0x1100
        LAYER_UI = DATA_BASE + 0x1200
        LAYER_TICK = DATA_BASE + 0x1300
        EV_OBJ = DATA_BASE + 0x2000
        MGR_OBJ = DATA_BASE + 0x2100
        SP_TOP = 0x20010000
        SENTINEL = 0x30000000
        emu.mem_map(0x20000000, 0x20000)
        emu.mem_map(SENTINEL, 0x1000)
        emu.mem_write(SENTINEL, b"\xfe\xe7" * 8)

        # Write bx lr at every stub entry so Unicorn intercepts via UC_HOOK_CODE
        stub_addrs = {name: libobj_base + (off & ~1) for name, off in LIBOBJ_SYMS.items()}
        destroy_layer_addr = libobj_base + 0x0061E7AE
        orig_cont_addr = libobj_base + HOOK_EVENT_PUSH_OFF + 12  # 0x89a0c8
        for addr in list(stub_addrs.values()) + [destroy_layer_addr, orig_cont_addr]:
            emu.mem_write(addr, b"\x70\x47")  # Thumb bx lr

        state = {
            "staging_count": 0,
            "staging_slots": 0,
            "hot_staging": False,
            "hot_banks": 0,
            "hot_apply_pending": False,
            "catalog_count": 0,
            "catalog_digest": 0,
            "loaded_pkts": [],
            "applied": [],
            "layers_created": [],
            "layers_by_id": {},
            "layer_active": {},
            "dtor_calls": 0,
            "move_last_calls": 0,
            "animate_calls": [],
            "fonts": [],
            "texts": {},
            "colors": {},
            "orig_events": [],
            "mouse_state": 6,
            "mouse_x": 0,
            "mouse_y": 0,
            "menu_key_down": 0,
            "poll_keys": {},
            "vfs_dirs": {},   # path -> {filename: bytes}
            "blk_devs": {},   # path -> {lba: 512B}
            "open_fds": {},
            "next_fd": 10,
            "mmap_next": 0x10000000,
            "mmap_allocs": {},
            "sd_writes_seen": [],
            "opened_paths": [],
        }

        def read_cstr(u, p):
            raw = bytes(u.mem_read(p, 128))
            return raw.split(b"\0", 1)[0].decode("utf-8", "replace")

        cur_tid = [777]
        ui_stub_set = set(stub_addrs.values()) | {destroy_layer_addr}

        def on_code(u, address, _size, _ud):
            if address in ui_stub_set and cur_tid[0] != 777:
                raise RuntimeError(f"Off-thread ux::wgtsys call at {address:#x} from tid={cur_tid[0]}")
            if address == stub_addrs["_ZN2ux6wgtsys12WidgetSystem15sys_getInstanceEv"]:
                u.reg_write(A.UC_ARM_REG_R0, SYS_OBJ)
            elif address == stub_addrs["_ZN10InfraInput11GetInstanceEv"]:
                u.reg_write(A.UC_ARM_REG_R0, KEYS_OBJ)
            elif address == stub_addrs["_ZN2ux4core2ID5genIDEPKc"]:
                name = read_cstr(u, u.reg_read(A.UC_ARM_REG_R0))
                u.reg_write(A.UC_ARM_REG_R0, fnv1a_32(name.encode("utf-8")))
            elif address == stub_addrs["_ZN2ux6wgtsys12WidgetSystem11createLayerERKNS_4core2IDE"]:
                lid = struct.unpack("<I", bytes(u.mem_read(u.reg_read(A.UC_ARM_REG_R1), 4)))[0]
                if lid in state["layers_by_id"]:
                    raise RuntimeError(f"Duplicate Layer ID {lid:#x}")
                handle = LAYER_UI if not state["layers_created"] or len(state["layers_by_id"]) == 0 else LAYER_TICK
                state["layers_created"].append(lid)
                state["layers_by_id"][lid] = handle
                u.reg_write(A.UC_ARM_REG_R0, handle)
            elif address == stub_addrs["_ZNK2ux6wgtsys12WidgetSystem8getLayerERKNS_4core2IDE"]:
                lid = struct.unpack("<I", bytes(u.mem_read(u.reg_read(A.UC_ARM_REG_R1), 4)))[0]
                u.reg_write(A.UC_ARM_REG_R0, state["layers_by_id"].get(lid, 0))
            elif address == destroy_layer_addr:
                lid = struct.unpack("<I", bytes(u.mem_read(u.reg_read(A.UC_ARM_REG_R1), 4)))[0]
                state["layers_by_id"].pop(lid, None)
            elif address in (
                stub_addrs["_ZN9GEN_LabelD1Ev"],
                stub_addrs["_ZN9GEN_PanelD1Ev"],
                stub_addrs["_ZN2ux6wgtsys6WidgetD2Ev"],
            ):
                state["dtor_calls"] += 1
            elif address == stub_addrs["_ZN2ux6wgtsys5Layer9setActiveEb"]:
                state["layer_active"][u.reg_read(A.UC_ARM_REG_R0)] = u.reg_read(A.UC_ARM_REG_R1)
            elif address == stub_addrs["_ZN2ux6wgtsys9LayerBase8moveLastEv"]:
                state["move_last_calls"] += 1
            elif address == stub_addrs["_ZN2ux6wgtsys10WidgetBase10setAnimateEb"]:
                state["animate_calls"].append(u.reg_read(A.UC_ARM_REG_R1))
            elif address == stub_addrs["_ZN2ux6wgtsys6WidgetC1Ev"]:
                obj = u.reg_read(A.UC_ARM_REG_R0)
                u.mem_write(obj, struct.pack("<I", WIDGET_VPTR))
            elif address == stub_addrs["_ZN9GEN_Label7setFontEj"]:
                obj = u.reg_read(A.UC_ARM_REG_R0)
                state["fonts"].append(u.reg_read(A.UC_ARM_REG_R1))
                u.mem_write(obj + 0x1F4, struct.pack("<I", 0x12345678))
            elif address == stub_addrs["_ZN9GEN_Label13setTextDirectEPKc"]:
                obj = u.reg_read(A.UC_ARM_REG_R0)
                state["texts"][obj] = read_cstr(u, u.reg_read(A.UC_ARM_REG_R1))
            elif address == stub_addrs["_ZN9GEN_Panel14setColorDirectERKN6stella6CColorE"]:
                obj = u.reg_read(A.UC_ARM_REG_R0)
                state["colors"][obj] = tuple(bytes(u.mem_read(u.reg_read(A.UC_ARM_REG_R1), 4)))
            elif address == stub_addrs["_ZNK2ux6wgtsys12WidgetSystem24getMousePosInFramebufferEhRsS2_"]:
                u.mem_write(u.reg_read(A.UC_ARM_REG_R2), struct.pack("<h", state["mouse_x"]))
                u.mem_write(u.reg_read(A.UC_ARM_REG_R3), struct.pack("<h", state["mouse_y"]))
            elif address == stub_addrs["_ZNK2ux6wgtsys12WidgetSystem13getMouseStateEhh"]:
                u.reg_write(A.UC_ARM_REG_R0, state["mouse_state"])
            elif address == stub_addrs["_ZN10InfraInput14GetEventStatusEiiP16_InfraInputEvent"]:
                key_id = u.reg_read(A.UC_ARM_REG_R2)
                if key_id == 0x150100F0:
                    u.reg_write(A.UC_ARM_REG_R0, state["menu_key_down"])
                else:
                    u.reg_write(A.UC_ARM_REG_R0, state["poll_keys"].get(key_id, 0))
            elif address == orig_cont_addr:
                # Reached from lp_orig_event_push: r0 == ev, r4 == mgr, sp+0x10+4 == lr
                ev = u.reg_read(A.UC_ARM_REG_R0)
                ev_id = struct.unpack("<I", bytes(u.mem_read(ev + 4, 4)))[0]
                state["orig_events"].append(ev_id)
                sp_cur = u.reg_read(A.UC_ARM_REG_SP)
                u.reg_write(A.UC_ARM_REG_SP, sp_cur + 0x10)
                regs = struct.unpack("<6I", bytes(u.mem_read(sp_cur + 0x10, 24)))
                u.reg_write(A.UC_ARM_REG_SP, sp_cur + 0x28)
                u.reg_write(A.UC_ARM_REG_R4, regs[0])
                u.reg_write(A.UC_ARM_REG_R5, regs[1])
                u.reg_write(A.UC_ARM_REG_R6, regs[2])
                u.reg_write(A.UC_ARM_REG_R7, regs[3])
                u.reg_write(A.UC_ARM_REG_R8, regs[4])
                u.reg_write(A.UC_ARM_REG_LR, regs[5])
                u.reg_write(A.UC_ARM_REG_R0, 1)

        tick_ms = [100]

        def validate_word(w, slot):
            con = (w & 0x1F) - 9
            sat = ((w >> 5) & 0x1F) - 9
            hi = ((w >> 10) & 0x1F) - 9
            shd = ((w >> 15) & 0x1F) - 9
            fad = (w >> 20) & 0xF
            st = (w >> 24) & 0xF
            return (
                (w >> 28) == 0
                and -9 <= con <= 9
                and -9 <= sat <= 9
                and -9 <= hi <= 9
                and -9 <= shd <= 9
                and 0 <= fad <= 9
                and 1 <= st <= 10
                and slot <= state["catalog_count"]
            )

        def on_intr(u, intno, _):
            if intno != 2:
                return
            r7 = u.reg_read(A.UC_ARM_REG_R7)
            r0 = u.reg_read(A.UC_ARM_REG_R0)
            r1 = u.reg_read(A.UC_ARM_REG_R1)
            r2 = u.reg_read(A.UC_ARM_REG_R2)
            r3 = u.reg_read(A.UC_ARM_REG_R3)
            r4 = u.reg_read(A.UC_ARM_REG_R4)
            if r7 == 224:  # gettid
                u.reg_write(A.UC_ARM_REG_R0, cur_tid[0])
            elif r7 == 263:  # clock_gettime
                tick_ms[0] += 25
                u.mem_write(r1, struct.pack("<II", tick_ms[0] // 1000, (tick_ms[0] % 1000) * 1000000))
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif r7 == 5:  # open
                path = read_cstr(u, r0)
                if path == "/tmp_bt/mods/look_picker.log":
                    u.reg_write(A.UC_ARM_REG_R0, (-2) & 0xFFFFFFFF)
                    return
                state["opened_paths"].append(path)
                if (r1 & 3) != 0:
                    state["sd_writes_seen"].append((path, r1))
                    u.reg_write(A.UC_ARM_REG_R0, (-30) & 0xFFFFFFFF)
                    return
                if path in state["vfs_dirs"]:
                    fd = state["next_fd"]
                    state["next_fd"] += 1
                    state["open_fds"][fd] = {"kind": "dir", "path": path, "dents_done": False}
                    u.reg_write(A.UC_ARM_REG_R0, fd)
                    return
                if "/" in path:
                    dpath, fname = path.rsplit("/", 1)
                    if dpath in state["vfs_dirs"] and fname in state["vfs_dirs"][dpath]:
                        fd = state["next_fd"]
                        state["next_fd"] += 1
                        state["open_fds"][fd] = {"kind": "file", "data": state["vfs_dirs"][dpath][fname], "pos": 0}
                        u.reg_write(A.UC_ARM_REG_R0, fd)
                        return
                if path in state["blk_devs"]:
                    if (r1 & 0x20000) == 0:
                        u.reg_write(A.UC_ARM_REG_R0, (-75) & 0xFFFFFFFF)  # -EOVERFLOW without ARM O_LARGEFILE
                        return
                    fd = state["next_fd"]
                    state["next_fd"] += 1
                    state["open_fds"][fd] = {"kind": "blk", "sectors": state["blk_devs"][path], "pos": 0}
                    u.reg_write(A.UC_ARM_REG_R0, fd)
                    return
                u.reg_write(A.UC_ARM_REG_R0, (-2) & 0xFFFFFFFF)
            elif r7 == 6:  # close
                state["open_fds"].pop(r0, None)
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif r7 == 3:  # read
                f = state["open_fds"].get(r0)
                if not f:
                    u.reg_write(A.UC_ARM_REG_R0, (-9) & 0xFFFFFFFF)
                    return
                if f["kind"] == "file":
                    chunk = f["data"][f["pos"] : f["pos"] + r2]
                    f["pos"] += len(chunk)
                    u.mem_write(r1, chunk)
                    u.reg_write(A.UC_ARM_REG_R0, len(chunk))
                elif f["kind"] == "blk":
                    out = bytearray(r2)
                    p = f["pos"]
                    for off in range(0, r2, 512):
                        lba = (p + off) // 512
                        sec = f["sectors"].get(lba, b"\0" * 512)
                        take = min(512, r2 - off)
                        out[off : off + take] = sec[:take]
                    f["pos"] += r2
                    u.mem_write(r1, bytes(out))
                    u.reg_write(A.UC_ARM_REG_R0, r2)
                else:
                    u.reg_write(A.UC_ARM_REG_R0, (-21) & 0xFFFFFFFF)
            elif r7 == 140:  # _llseek(fd, hi, lo, result_ptr, whence)
                f = state["open_fds"].get(r0)
                if not f or r4 != 0:
                    u.reg_write(A.UC_ARM_REG_R0, (-22) & 0xFFFFFFFF)
                    return
                off64 = ((r1 & 0xFFFFFFFF) << 32) | (r2 & 0xFFFFFFFF)
                f["pos"] = off64
                u.mem_write(r3, struct.pack("<Q", off64))
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif r7 == 217:  # getdents64(fd, dirp, count)
                f = state["open_fds"].get(r0)
                if not f or f["kind"] != "dir":
                    u.reg_write(A.UC_ARM_REG_R0, (-22) & 0xFFFFFFFF)
                    return
                if f["dents_done"]:
                    u.reg_write(A.UC_ARM_REG_R0, 0)
                    return
                buf = bytearray()
                for ino, name in enumerate(sorted(state["vfs_dirs"][f["path"]].keys()), 1):
                    nb = name.encode("utf-8") + b"\0"
                    reclen = (19 + len(nb) + 7) & ~7
                    ent = bytearray(reclen)
                    struct.pack_into("<QqHB", ent, 0, ino, ino, reclen, 8)
                    ent[19 : 19 + len(nb)] = nb
                    if len(buf) + len(ent) <= r2:
                        buf.extend(ent)
                f["dents_done"] = True
                u.mem_write(r1, bytes(buf))
                u.reg_write(A.UC_ARM_REG_R0, len(buf))
            elif r7 == 192:  # mmap2
                sz = (r1 + 0xFFF) & ~0xFFF
                addr = state["mmap_next"]
                state["mmap_next"] += sz
                u.mem_map(addr, sz)
                state["mmap_allocs"][addr] = sz
                u.reg_write(A.UC_ARM_REG_R0, addr)
            elif r7 == 91:  # munmap
                if r0 in state["mmap_allocs"]:
                    sz = state["mmap_allocs"].pop(r0)
                    u.mem_unmap(r0, sz)
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif r7 == 4:  # write
                if r0 == ZVC_FD_LOAD:
                    if state["staging_count"] == 0:
                        u.reg_write(A.UC_ARM_REG_R0, (-22) & 0xFFFFFFFF)
                    else:
                        pkt = bytes(u.mem_read(r1, r2))
                        slot_idx = struct.unpack_from("<I", pkt, 0)[0]
                        state["staging_slots"] |= (1 << slot_idx)
                        state["loaded_pkts"].append(pkt)
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                elif r0 == ZVC_FD_CATALOG:
                    if state["hot_staging"]:
                        if r2 == ZVC_CATALOG_ABORT:
                            state["hot_staging"] = False
                            state["staging_count"] = 0
                            state["staging_slots"] = 0
                            state["hot_apply_pending"] = False
                            u.reg_write(A.UC_ARM_REG_R0, 0)
                        elif 0x240 <= r2 <= 0x240 + state["staging_count"] and state["staging_slots"] == (1 << state["staging_count"]) - 1 and validate_word(r1, r2 - 0x240):
                            state["hot_apply_pending"] = (r1, r2 - 0x240)
                            u.reg_write(A.UC_ARM_REG_R0, 0)
                        elif r2 == 0x260 and state["hot_apply_pending"]:
                            state["catalog_count"] = state["staging_count"]
                            state["catalog_digest"] = r1
                            state["hot_banks"] += 1
                            state["applied"].append(state["hot_apply_pending"])
                            state["hot_staging"] = False
                            state["staging_count"] = 0
                            state["staging_slots"] = 0
                            state["hot_apply_pending"] = False
                            u.reg_write(A.UC_ARM_REG_R0, 0)
                        else:
                            u.reg_write(A.UC_ARM_REG_R0, (-22) & 0xFFFFFFFF)
                    elif r2 == ZVC_CATALOG_VERIFY:
                        ok = (state["catalog_count"] > 0 and r1 == state["catalog_digest"])
                        u.reg_write(A.UC_ARM_REG_R0, 0 if ok else (-22) & 0xFFFFFFFF)
                    elif 0x201 <= r2 <= 0x212:
                        if state["catalog_count"] > 0 and r1 == state["catalog_digest"]:
                            if state["hot_banks"] >= 8:
                                u.reg_write(A.UC_ARM_REG_R0, (-12) & 0xFFFFFFFF)
                            else:
                                state["hot_staging"] = True
                                state["staging_count"] = r2 - 0x200
                                state["staging_slots"] = 0
                                state["hot_apply_pending"] = False
                                u.reg_write(A.UC_ARM_REG_R0, 0)
                        else:
                            u.reg_write(A.UC_ARM_REG_R0, (-22) & 0xFFFFFFFF)
                    elif state["catalog_count"] == 0 and state["staging_count"] == 0 and 1 <= r2 <= 24:
                        state["staging_count"] = r2
                        state["staging_slots"] = 0
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                    elif r2 == ZVC_CATALOG_COMMIT and state["staging_count"] > 0 and state["staging_slots"] == (1 << state["staging_count"]) - 1:
                        state["catalog_count"] = state["staging_count"]
                        state["catalog_digest"] = r1
                        state["staging_count"] = 0
                        state["staging_slots"] = 0
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                    else:
                        u.reg_write(A.UC_ARM_REG_R0, (-22) & 0xFFFFFFFF)
                elif r0 == ZVC_FD_APPLY:
                    if not validate_word(r1, r2):
                        u.reg_write(A.UC_ARM_REG_R0, (-22) & 0xFFFFFFFF)
                    else:
                        state["applied"].append((r1, r2))
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                else:
                    u.reg_write(A.UC_ARM_REG_R0, r2)

        emu.hook_add(uc.UC_HOOK_CODE, on_code)
        emu.hook_add(uc.UC_HOOK_INTR, on_intr)

        def call(addr, r0=0, r1=0, r2=0):
            emu.reg_write(A.UC_ARM_REG_SP, SP_TOP)
            emu.reg_write(A.UC_ARM_REG_R0, r0)
            emu.reg_write(A.UC_ARM_REG_R1, r1)
            emu.reg_write(A.UC_ARM_REG_R2, r2)
            emu.reg_write(A.UC_ARM_REG_LR, SENTINEL | 1)
            emu.emu_start(addr | 1, SENTINEL, count=500000)
            return emu.reg_read(A.UC_ARM_REG_R0)

        # 1. Enable LookPicker via lp_life(1) -> auto-catalog 18 packets + open UI (Chinese CJK font 0x02076000)
        rc = call(mod_base + (mod["on_off"] & ~1), 1)
        self.assertEqual(rc, 0)
        self.assertEqual(state["catalog_count"], 18)
        self.assertEqual(len(state["loaded_pkts"]), 18)
        self.assertEqual(state["applied"][-1], (ZVC_NEUTRAL_WORD, 0))
        self.assertEqual(len(state["layers_created"]), 2)
        self.assertEqual(state["layer_active"][LAYER_UI], 1)
        self.assertEqual(state["layer_active"][LAYER_TICK], 1)
        self.assertEqual(state["animate_calls"][-1], 1)
        self.assertTrue(all(f == 0x02076000 for f in state["fonts"]))

        st_magic = struct.unpack_from("<I", bytes(emu.mem_read(bss_base, 4)))[0]
        st_text = bytes(emu.mem_read(bss_base + 4, 16)).split(b"\x00", 1)[0]
        self.assertEqual(st_magic, 0x46534C31)
        self.assertEqual(st_text.decode("utf-8"), "关闭")
        magic, attached, visible, cursor, scroll_top, sel, last_sel, strength10 = struct.unpack_from(
            "<I7i", bytes(emu.mem_read(bss_base + 20, 32))
        )
        self.assertEqual(
            (magic, attached, visible, cursor, scroll_top, sel, last_sel, strength10),
            (LP_MAGIC, 1, 1, 0, 0, 0, 1, 10),
        )
        self.assertTrue(any("原厂 | 关闭" in t for t in state["texts"].values()))
        self.assertTrue(any("01  Sony ST" in t for t in state["texts"].values()))

        # 2. Simulate mlv2 post_menu_key() first KEY_MENU_EVENT on Input thread (888) -> forwarded
        def send_event(ev_id):
            emu.mem_write(EV_OBJ, struct.pack("<II", 0, ev_id))
            cur_tid[0] = 888
            try:
                return call(hk_addr, MGR_OBJ, EV_OBJ, 0)
            finally:
                cur_tid[0] = 777

        send_event(KEY_MENU_EVENT)
        self.assertEqual(state["orig_events"], [KEY_MENU_EVENT])

        # Read vtable[34] inside ticker_buf to call lp_tick via actual hooked vtable!
        bss_bytes = bytes(emu.mem_read(bss_base, BSS_BYTES))
        vt_ptr = None
        for off in range(0, BSS_BYTES - 4, 4):
            val = struct.unpack_from("<I", bss_bytes, off)[0]
            if bss_base < val < bss_base + BSS_BYTES:
                fn_cand = struct.unpack_from("<I", bss_bytes, (val - bss_base) + 32 * 4)[0]
                if mod_base < fn_cand < mod_base + len(code):
                    vt_ptr = (bss_base + off, fn_cand)
                    break
        self.assertIsNotNone(vt_ptr, "Widget vtable override not found in __smod_bss")
        ticker_obj, tick_fn = vt_ptr

        prev_moves = state["move_last_calls"]
        call(tick_fn, ticker_obj)
        self.assertGreater(state["move_last_calls"], prev_moves)

        # 3. Live Preview on Scroll (Input thread 888 queues 13 DOWN presses, UI thread 777 drains in 1 frame!)
        for _ in range(13):
            self.assertEqual(send_event(KEY_DOWN_PRESS), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(state["applied"][-1], (ZVC_NEUTRAL_WORD, 13))
        self.assertTrue(any("FILM | 鲜艳 Velvia 100%" in t for t in state["texts"].values()))
        self.assertTrue(any("13/18" in t for t in state["texts"].values()))

        # 3b. Live Strength adjust: LEFT x2 -> 80% (strength10=8), RIGHT x1 -> 90% (strength10=9)
        self.assertEqual(send_event(KEY_LEFT_PRESS), 0)
        self.assertEqual(send_event(KEY_LEFT_PRESS), 0)
        call(tick_fn, ticker_obj)
        word_80 = (ZVC_NEUTRAL_WORD & ~(0xF << 24)) | (8 << 24)
        self.assertEqual(state["applied"][-1], (word_80, 13))
        self.assertTrue(any("强度  80%" in t for t in state["texts"].values()))
        self.assertEqual(send_event(KEY_RIGHT_PRESS), 0)
        call(tick_fn, ticker_obj)
        word_90 = (ZVC_NEUTRAL_WORD & ~(0xF << 24)) | (9 << 24)
        self.assertEqual(state["applied"][-1], (word_90, 13))

        # 4. Touch interactions: [分组] cycles FILM(13)->GR(17)->ZV(1)->FILM(9), [原片] A/B compare
        def tap_xy(x, y):
            state["mouse_x"], state["mouse_y"], state["mouse_state"] = x, y, 5
            call(tick_fn, ticker_obj)
            state["mouse_state"] = 6
            call(tick_fn, ticker_obj)

        tap_xy(440, 420)  # [分组] from slot 13 -> slot 17 (理光正片)
        self.assertEqual(state["applied"][-1], (ZVC_NEUTRAL_WORD, 17))
        self.assertTrue(any("GR | 理光正片 100%" in t for t in state["texts"].values()))
        tap_xy(420, 370)  # [-] -> 理光正片 90%
        self.assertEqual(state["applied"][-1], (word_90, 17))
        self.assertTrue(any("GR | 理光正片 90%" in t for t in state["texts"].values()))

        tap_xy(512, 420)  # [原片] A/B compare -> Stock (slot 0) with neutral word
        self.assertEqual(state["applied"][-1], (ZVC_NEUTRAL_WORD, 0))
        self.assertTrue(any("原片 | A/B 对比" in t for t in state["texts"].values()))
        tap_xy(512, 420)  # toggle back -> 理光正片 (slot 17)
        self.assertEqual(state["applied"][-1], (word_90, 17))

        # 4a. Stage 2.1 + Chinese: Enter 6-axis Tune mode via top [微调] tab (x=512, y=70)
        tap_xy(512, 70)
        self.assertTrue(any("理光正片" in t for t in state["texts"].values()))
        self.assertTrue(any("1/6" in t for t in state["texts"].values()))
        self.assertTrue(any("对比度" in t for t in state["texts"].values()))
        self.assertTrue(any("饱和度" in t for t in state["texts"].values()))

        # Contrast (+): tap [+] x2 -> +2, then track right edge -> +9, then [+] clamps at +9
        tap_xy(600, 370)
        tap_xy(600, 370)
        self.assertEqual(state["applied"][-1], (pack_adjust(con=2, st=9), 17))
        tap_xy(575, 370)
        self.assertEqual(state["applied"][-1], (pack_adjust(con=9, st=9), 17))
        tap_xy(600, 370)
        self.assertEqual(state["applied"][-1], (pack_adjust(con=9, st=9), 17))

        # Highlight (高光): DOWN -> LEFT x3 => -3
        self.assertEqual(send_event(KEY_DOWN_PRESS), 0)
        call(tick_fn, ticker_obj)
        for _ in range(3):
            self.assertEqual(send_event(KEY_LEFT_PRESS), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(state["applied"][-1], (pack_adjust(con=9, hi=-3, st=9), 17))

        # Shadow (阴影): DOWN -> WHEEL_CW x4 => +4
        self.assertEqual(send_event(KEY_DOWN_PRESS), 0)
        call(tick_fn, ticker_obj)
        for _ in range(4):
            self.assertEqual(send_event(KEY_WHEEL_CW), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(state["applied"][-1], (pack_adjust(con=9, hi=-3, shd=4, st=9), 17))

        # Fade (褪色): DOWN -> RIGHT x12 (clamps at 9), track x=448 (0), [+] x2 => 2
        self.assertEqual(send_event(KEY_DOWN_PRESS), 0)
        call(tick_fn, ticker_obj)
        for _ in range(12):
            self.assertEqual(send_event(KEY_RIGHT_PRESS), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(state["applied"][-1], (pack_adjust(con=9, hi=-3, shd=4, fad=9, st=9), 17))
        tap_xy(448, 370)
        self.assertEqual(state["applied"][-1], (pack_adjust(con=9, hi=-3, shd=4, fad=0, st=9), 17))
        tap_xy(600, 370)
        tap_xy(600, 370)
        self.assertEqual(state["applied"][-1], (pack_adjust(con=9, hi=-3, shd=4, fad=2, st=9), 17))

        # Saturation (饱和度): DOWN -> LEFT x11 + tick (clamps at -9), RIGHT x7 + tick => -2
        self.assertEqual(send_event(KEY_DOWN_PRESS), 0)
        call(tick_fn, ticker_obj)
        for _ in range(11):
            self.assertEqual(send_event(KEY_LEFT_PRESS), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(state["applied"][-1], (pack_adjust(con=9, sat=-9, hi=-3, shd=4, fad=2, st=9), 17))
        for _ in range(7):
            self.assertEqual(send_event(KEY_RIGHT_PRESS), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(state["applied"][-1], (pack_adjust(con=9, sat=-2, hi=-3, shd=4, fad=2, st=9), 17))

        # Strength (强度): DOWN (6/6) -> LEFT => 8 (80%)
        self.assertEqual(send_event(KEY_DOWN_PRESS), 0)
        call(tick_fn, ticker_obj)
        self.assertTrue(any("6/6" in t for t in state["texts"].values()))
        self.assertEqual(send_event(KEY_LEFT_PRESS), 0)
        call(tick_fn, ticker_obj)
        gr_tuned = pack_adjust(con=9, sat=-2, hi=-3, shd=4, fad=2, st=8)
        self.assertEqual(state["applied"][-1], (gr_tuned, 17))
        self.assertTrue(any("GR | 理光正片 80% *" in t for t in state["texts"].values()))

        # A/B compare while tuned must pass ZVC_NEUTRAL_WORD on slot 0, then restore tuned word
        tap_xy(512, 420)
        self.assertEqual(state["applied"][-1], (ZVC_NEUTRAL_WORD, 0))
        tap_xy(512, 420)
        self.assertEqual(state["applied"][-1], (gr_tuned, 17))

        # MENU inside MODE_TUNE returns to MODE_LOOKS (keeps overlay visible!)
        self.assertEqual(send_event(KEY_MENU_PRESS), 0)
        self.assertEqual(send_event(KEY_MENU_REL), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(state["layer_active"][LAYER_UI], 1)
        self.assertTrue(any("创意滤镜" in t for t in state["texts"].values()))

        # Per-slot independent memory: [分组] cycles 17->1 (ZV), [分组] -> 9 (FILM), + 4x DOWN => 鲜艳 Velvia (90%)
        tap_xy(440, 420)
        self.assertEqual(state["applied"][-1], (ZVC_NEUTRAL_WORD, 1))
        tap_xy(440, 420)
        self.assertEqual(state["applied"][-1], (ZVC_NEUTRAL_WORD, 9))
        for _ in range(4):
            self.assertEqual(send_event(KEY_DOWN_PRESS), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(state["applied"][-1], (word_90, 13))

        # Enter MODE_TUNE via physical OK on 鲜艳 Velvia, set Contrast = -1
        self.assertEqual(send_event(KEY_ENTER_PRESS), 0)
        self.assertEqual(send_event(KEY_ENTER_REL), 0)
        call(tick_fn, ticker_obj)
        self.assertTrue(any("鲜艳 Velvia" in t for t in state["texts"].values()))
        self.assertEqual(send_event(KEY_DOWN_PRESS), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(send_event(KEY_LEFT_PRESS), 0)
        call(tick_fn, ticker_obj)
        velvia_tuned = pack_adjust(con=-1, st=9)
        self.assertEqual(state["applied"][-1], (velvia_tuned, 13))

        # Switch to [滤镜] (440, 70), jump to GR via [分组] x2 -> slot 17 restores gr_tuned!
        tap_xy(440, 70)
        tap_xy(440, 420)  # 13 -> 17
        self.assertEqual(state["applied"][-1], (gr_tuned, 17))

        # Enter [微调] (512, 70) and tap [重置] (440, 420) -> slot 17 resets to neutral, Velvia untouched
        tap_xy(512, 70)
        tap_xy(440, 420)
        self.assertEqual(state["applied"][-1], (ZVC_NEUTRAL_WORD, 17))
        tap_xy(440, 70)  # [滤镜]
        tap_xy(440, 420)  # 17 -> 1
        tap_xy(440, 420)  # 1 -> 9
        for _ in range(4):
            self.assertEqual(send_event(KEY_DOWN_PRESS), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(state["applied"][-1], (velvia_tuned, 13))

        # 4b. GetEventStatus returning 0x7ffffffe (key absent) must NOT trigger MENU hold
        state["menu_key_down"] = 0x7FFFFFFE
        for _ in range(100):
            call(tick_fn, ticker_obj)
        self.assertEqual(state["layer_active"][LAYER_UI], 1)
        state["menu_key_down"] = 0

        # 5. Physical KEY_MENU_PRESS (0x150100f2) in MODE_LOOKS queues close on Input thread
        self.assertEqual(send_event(KEY_MENU_PRESS), 0)
        self.assertEqual(send_event(KEY_MENU_REL), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(state["layer_active"][LAYER_UI], 0)
        st_text_bytes = bytes(emu.mem_read(bss_base + 4, 16)).split(b"\x00", 1)[0]
        # Verify valid UTF-8 (no mid-rune split!) and ends with "90%*"
        st_text = st_text_bytes.decode("utf-8")
        self.assertTrue(st_text.endswith("90%*"), f"Unexpected FSL1 text: {st_text!r}")
        send_event(KEY_UP_PRESS)
        self.assertEqual(state["orig_events"], [KEY_MENU_EVENT, KEY_UP_PRESS])

        # 5b. Fast 1-click reopen via lp_life(1) preserves slot 13 + Contrast -1 + 90% with ZERO createLayer churn!
        prev_layers_created = len(state["layers_created"])
        self.assertEqual(call(mod_base + (mod["on_off"] & ~1), 1), 0)
        self.assertEqual(len(state["layers_created"]), prev_layers_created)
        self.assertEqual(state["layer_active"][LAYER_UI], 1)
        self.assertEqual(state["applied"][-1], (velvia_tuned, 13))
        self.assertTrue(any("FILM | 鲜艳 Velvia 90% *" in t for t in state["texts"].values()))

        # 5c. Stage 2.2: Mounted /tmp_bt/ZVC hot-import (corrupt CRC rejected, valid 3-LUT Chinese pack hot-swapped, then restore builtin)
        d18_path = D18_PATH
        r1 = dict(lut_packer.load_input_spec(f"{d18_path}#13"), name="自定义一")
        r2 = dict(lut_packer.load_input_spec(f"{d18_path}#17"), name="自定义二")
        r3 = dict(lut_packer.load_input_spec(f"{d18_path}#9"), name="自定义三")
        good_3 = lut_packer.pack_bundle([r1, r2, r3])
        bad_3 = bytearray(good_3)
        bad_3[150] ^= 0xAA  # corrupt record CRC32

        state["vfs_dirs"]["/tmp_bt/ZVC"] = {
            "a_bad.bin": bytes(bad_3),
            "b_mix3.bin": good_3,
        }
        state["mouse_state"] = 6
        call(tick_fn, ticker_obj)  # arm touch_ready after reopen
        tap_xy(580, 70)  # [导入] tab -> scans /tmp_bt/ZVC
        self.assertTrue(any("SD /ZVC/ 导入" in t for t in state["texts"].values()))
        self.assertTrue(any("b_mix3.bin" in t for t in state["texts"].values()))

        # Select row 1 (a_bad.bin) and press OK -> CRC error, catalog untouched (stays 18)!
        self.assertEqual(send_event(KEY_DOWN_PRESS), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(send_event(KEY_ENTER_PRESS), 0)
        self.assertEqual(send_event(KEY_ENTER_REL), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(state["catalog_count"], 18)
        self.assertTrue(any("校验失败: CRC" in t for t in state["texts"].values()))

        # Select row 2 (b_mix3.bin) and press OK -> 4-step hot swap to 3 LUTs!
        self.assertEqual(send_event(KEY_DOWN_PRESS), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(send_event(KEY_ENTER_PRESS), 0)
        self.assertEqual(send_event(KEY_ENTER_REL), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(state["catalog_count"], 3)
        self.assertEqual(state["applied"][-1], (ZVC_NEUTRAL_WORD, 0))
        self.assertTrue(any("01  自定义一" in t for t in state["texts"].values()))
        self.assertTrue(any("03  自定义三" in t for t in state["texts"].values()))

        # Scroll 3 slots (wraps 0..3 -> 3 -> 0 -> 1)
        for _ in range(3):
            self.assertEqual(send_event(KEY_DOWN_PRESS), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(state["applied"][-1], (ZVC_NEUTRAL_WORD, 3))
        self.assertTrue(any("其他 | 自定义三 100%" in t for t in state["texts"].values()))

        # v2.2.3 physical-button navigation: [滤镜](sel=3) -> OK -> [微调] -> OK confirms & closes (NO SD scan!)
        self.assertEqual(send_event(KEY_ENTER_PRESS), 0)
        self.assertEqual(send_event(KEY_ENTER_REL), 0)
        call(tick_fn, ticker_obj)
        self.assertTrue(any("/6" in t for t in state["texts"].values()))
        self.assertEqual(state["layer_active"][LAYER_UI], 1)

        opens_before_tune_ok = len(state["opened_paths"])
        self.assertEqual(send_event(KEY_ENTER_PRESS), 0)
        self.assertEqual(send_event(KEY_ENTER_REL), 0)
        call(tick_fn, ticker_obj)
        self.assertEqual(state["layer_active"][LAYER_UI], 0)
        self.assertEqual(state["opened_paths"][opens_before_tune_ok:], [])

        # Reopen via 1-click lp_life(1), verify custom pack preserved, then arm touch and enter [导入]
        self.assertEqual(call(mod_base + (mod["on_off"] & ~1), 1), 0)
        self.assertEqual(state["layer_active"][LAYER_UI], 1)
        self.assertTrue(any("SD 滤镜包" in t for t in state["texts"].values()))
        state["mouse_state"] = 6
        call(tick_fn, ticker_obj)

        # Restore built-in 18 default pack via [导入] -> row 0 (00 内置 18款默认包) -> [载入]
        tap_xy(580, 70)
        tap_xy(512, 120)  # row 0 focus
        tap_xy(512, 420)  # [载入]
        self.assertEqual(state["catalog_count"], 18)
        self.assertEqual(state["catalog_digest"], ZVC_CATALOG_DIGEST)
        self.assertTrue(any("13/18" in t or "关闭 (原厂)" in t for t in state["texts"].values()))
        self.assertEqual(state["sd_writes_seen"], [])

        # v2.2.1 direct physical-button entry from sel == 0 (关闭 原厂): OK -> [导入] -> LEFT -> [滤镜]
        self.assertEqual(send_event(KEY_ENTER_PRESS), 0)
        self.assertEqual(send_event(KEY_ENTER_REL), 0)
        call(tick_fn, ticker_obj)
        self.assertTrue(any("SD /ZVC/ 导入" in t for t in state["texts"].values()))
        self.assertEqual(send_event(KEY_LEFT_PRESS), 0)
        call(tick_fn, ticker_obj)
        self.assertTrue(any("创意滤镜" in t for t in state["texts"].values()))

        # Tap unobstructed liveview (x=120, y=240) closes cleanly
        state["mouse_state"] = 6
        call(tick_fn, ticker_obj)
        tap_xy(120, 240)
        self.assertEqual(state["layer_active"][LAYER_UI], 0)

        # 6. Direct lp_life(0) teardown -> resets slot 0 (stock) and tears down all 44 widgets + 2 layers
        self.assertEqual(call(mod_base + (mod["on_off"] & ~1), 0), 0)
        self.assertEqual(state["applied"][-1], (ZVC_NEUTRAL_WORD, 0))
        self.assertEqual(state["animate_calls"][-1], 0)
        self.assertEqual(state["dtor_calls"], 44)
        self.assertEqual(state["layers_by_id"], {})

        # 7. Full cold re-enable after teardown via lp_life(1) recreates both layers cleanly
        self.assertEqual(call(mod_base + (mod["on_off"] & ~1), 1), 0)
        self.assertEqual(len(state["layers_by_id"]), 2)

    def test_unicorn_sd_fat32_and_exfat_64bit_hot_import(self):
        """Verify raw block-device read-only MBR+FAT32 (Chinese LFN) and >4 GiB 64-bit exFAT hot import."""
        d18_path = D18_PATH
        r1 = dict(lut_packer.load_input_spec(f"{d18_path}#10"), name="经典负片")
        r2 = dict(lut_packer.load_input_spec(f"{d18_path}#11"), name="怀旧负片")
        bundle_2 = lut_packer.pack_bundle([r1, r2])

        for fs_kind in ("fat32", "exfat64"):
            with self.subTest(fs=fs_kind):
                blob = MOD_PATH.read_bytes()
                mod = parse_smod_v2(blob)
                _, rels = parse_rlc1(mod["tail"])
                libobj_base = 0x06031000
                bias = libobj_base - REF_LIBOBJ_LO
                mod_base = 0x04A00000
                code = bytearray(mod["code"])
                for word_ref in rels:
                    off = word_ref & 0x00FFFFFF
                    struct.pack_into("<I", code, off, struct.unpack_from("<I", code, off)[0] + bias)

                emu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_ARM)
                enable_vfp(emu)
                emu.mem_map(mod_base, 0x20000)
                emu.mem_write(mod_base, bytes(code))
                bss_base = mod_base + len(code)
                emu.mem_map(libobj_base + 0x003E0000, 0x00060000)
                emu.mem_map(libobj_base + 0x00610000, 0x00070000)
                emu.mem_map(libobj_base + 0x00890000, 0x00030000)

                DATA_BASE = 0x18000000
                emu.mem_map(DATA_BASE, 0x10000)
                WIDGET_VT_MEM = DATA_BASE + 0x100
                on_anim_rel = libobj_base + LIBOBJ_SYMS["_ZN2ux6wgtsys10WidgetBase9onAnimateEv"]
                struct.pack_into("<I", (buf := bytearray(44 * 4)), (2 + 32) * 4, on_anim_rel)
                emu.mem_write(WIDGET_VT_MEM, bytes(buf))
                WIDGET_VPTR = WIDGET_VT_MEM + 8

                SYS_OBJ = DATA_BASE + 0x1000
                KEYS_OBJ = DATA_BASE + 0x1100
                LAYER_UI = DATA_BASE + 0x1200
                LAYER_TICK = DATA_BASE + 0x1300
                SP_TOP = 0x20010000
                SENTINEL = 0x30000000
                emu.mem_map(0x20000000, 0x20000)
                emu.mem_map(SENTINEL, 0x1000)
                emu.mem_write(SENTINEL, b"\xfe\xe7" * 8)

                stub_addrs = {name: libobj_base + (off & ~1) for name, off in LIBOBJ_SYMS.items()}
                destroy_layer_addr = libobj_base + 0x0061E7AE
                for addr in list(stub_addrs.values()) + [destroy_layer_addr]:
                    emu.mem_write(addr, b"\x70\x47")

                sectors = (
                    build_sparse_fat32_mbr_image("富士精选.bin", bundle_2)
                    if fs_kind == "fat32"
                    else build_sparse_exfat_64bit_image("富士64G包.bin", bundle_2)
                )
                state = {
                    "staging_count": 0, "staging_slots": 0, "hot_staging": False,
                    "hot_banks": 0, "hot_apply_pending": False, "catalog_count": 0,
                    "catalog_digest": 0, "layers_by_id": {}, "texts": {},
                    "mouse_state": 6, "mouse_x": 0, "mouse_y": 0,
                    "blk_devs": {"/dev/mmca1": sectors}, "open_fds": {}, "next_fd": 10,
                    "mmap_next": 0x10000000, "mmap_allocs": {}, "sd_writes_seen": [],
                    "llseek_hi_seen": [], "tick_ms": 1000,
                }

                def read_cstr(u, p):
                    return bytes(u.mem_read(p, 128)).split(b"\0", 1)[0].decode("utf-8", "replace")

                def on_code(u, address, _size, _ud):
                    if address == stub_addrs["_ZN2ux6wgtsys12WidgetSystem15sys_getInstanceEv"]:
                        u.reg_write(A.UC_ARM_REG_R0, SYS_OBJ)
                    elif address == stub_addrs["_ZN10InfraInput11GetInstanceEv"]:
                        u.reg_write(A.UC_ARM_REG_R0, KEYS_OBJ)
                    elif address == stub_addrs["_ZN2ux4core2ID5genIDEPKc"]:
                        u.reg_write(A.UC_ARM_REG_R0, fnv1a_32(read_cstr(u, u.reg_read(A.UC_ARM_REG_R0)).encode("utf-8")))
                    elif address == stub_addrs["_ZN2ux6wgtsys12WidgetSystem11createLayerERKNS_4core2IDE"]:
                        lid = struct.unpack("<I", bytes(u.mem_read(u.reg_read(A.UC_ARM_REG_R1), 4)))[0]
                        h = LAYER_UI if not state["layers_by_id"] else LAYER_TICK
                        state["layers_by_id"][lid] = h
                        u.reg_write(A.UC_ARM_REG_R0, h)
                    elif address == stub_addrs["_ZNK2ux6wgtsys12WidgetSystem8getLayerERKNS_4core2IDE"]:
                        lid = struct.unpack("<I", bytes(u.mem_read(u.reg_read(A.UC_ARM_REG_R1), 4)))[0]
                        u.reg_write(A.UC_ARM_REG_R0, state["layers_by_id"].get(lid, 0))
                    elif address == stub_addrs["_ZN2ux6wgtsys6WidgetC1Ev"]:
                        u.mem_write(u.reg_read(A.UC_ARM_REG_R0), struct.pack("<I", WIDGET_VPTR))
                    elif address == stub_addrs["_ZN9GEN_Label7setFontEj"]:
                        u.mem_write(u.reg_read(A.UC_ARM_REG_R0) + 0x1F4, struct.pack("<I", 0x12345678))
                    elif address == stub_addrs["_ZN9GEN_Label13setTextDirectEPKc"]:
                        state["texts"][u.reg_read(A.UC_ARM_REG_R0)] = read_cstr(u, u.reg_read(A.UC_ARM_REG_R1))
                    elif address == stub_addrs["_ZNK2ux6wgtsys12WidgetSystem24getMousePosInFramebufferEhRsS2_"]:
                        u.mem_write(u.reg_read(A.UC_ARM_REG_R2), struct.pack("<h", state["mouse_x"]))
                        u.mem_write(u.reg_read(A.UC_ARM_REG_R3), struct.pack("<h", state["mouse_y"]))
                    elif address == stub_addrs["_ZNK2ux6wgtsys12WidgetSystem13getMouseStateEhh"]:
                        u.reg_write(A.UC_ARM_REG_R0, state["mouse_state"])
                    elif address == stub_addrs["_ZN10InfraInput14GetEventStatusEiiP16_InfraInputEvent"]:
                        u.reg_write(A.UC_ARM_REG_R0, 0)

                def on_intr(u, intno, _):
                    if intno != 2:
                        return
                    r7 = u.reg_read(A.UC_ARM_REG_R7)
                    r0, r1, r2, r3, r4 = (
                        u.reg_read(A.UC_ARM_REG_R0),
                        u.reg_read(A.UC_ARM_REG_R1),
                        u.reg_read(A.UC_ARM_REG_R2),
                        u.reg_read(A.UC_ARM_REG_R3),
                        u.reg_read(A.UC_ARM_REG_R4),
                    )
                    if r7 == 224:
                        u.reg_write(A.UC_ARM_REG_R0, 777)
                    elif r7 == 263:
                        state["tick_ms"] += 25
                        t_ms = state["tick_ms"]
                        u.mem_write(r1, struct.pack("<II", t_ms // 1000, (t_ms % 1000) * 1000000))
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                    elif r7 == 5:
                        p = read_cstr(u, r0)
                        if p == "/tmp_bt/mods/look_picker.log":
                            u.reg_write(A.UC_ARM_REG_R0, (-2) & 0xFFFFFFFF)
                            return
                        if (r1 & 3) != 0:
                            state["sd_writes_seen"].append(p)
                            u.reg_write(A.UC_ARM_REG_R0, (-30) & 0xFFFFFFFF)
                            return
                        if p in state["blk_devs"]:
                            fd = state["next_fd"]
                            state["next_fd"] += 1
                            state["open_fds"][fd] = {"sectors": state["blk_devs"][p], "pos": 0}
                            u.reg_write(A.UC_ARM_REG_R0, fd)
                        else:
                            u.reg_write(A.UC_ARM_REG_R0, (-2) & 0xFFFFFFFF)
                    elif r7 == 6:
                        state["open_fds"].pop(r0, None)
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                    elif r7 == 3:
                        f = state["open_fds"][r0]
                        out = bytearray(r2)
                        p = f["pos"]
                        for off in range(0, r2, 512):
                            sec = f["sectors"].get((p + off) // 512, b"\0" * 512)
                            take = min(512, r2 - off)
                            out[off : off + take] = sec[:take]
                        f["pos"] += r2
                        u.mem_write(r1, bytes(out))
                        u.reg_write(A.UC_ARM_REG_R0, r2)
                    elif r7 == 140:
                        f = state["open_fds"][r0]
                        off64 = ((r1 & 0xFFFFFFFF) << 32) | (r2 & 0xFFFFFFFF)
                        if r1 > 0:
                            state["llseek_hi_seen"].append(r1)
                        f["pos"] = off64
                        u.mem_write(r3, struct.pack("<Q", off64))
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                    elif r7 == 192:
                        sz = (r1 + 0xFFF) & ~0xFFF
                        addr = state["mmap_next"]
                        state["mmap_next"] += sz
                        u.mem_map(addr, sz)
                        state["mmap_allocs"][addr] = sz
                        u.reg_write(A.UC_ARM_REG_R0, addr)
                    elif r7 == 91:
                        if r0 in state["mmap_allocs"]:
                            u.mem_unmap(r0, state["mmap_allocs"].pop(r0))
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                    elif r7 == 4:
                        if r0 == ZVC_FD_LOAD:
                            pkt = bytes(u.mem_read(r1, r2))
                            state["staging_slots"] |= (1 << struct.unpack_from("<I", pkt, 0)[0])
                            u.reg_write(A.UC_ARM_REG_R0, 0)
                        elif r0 == ZVC_FD_CATALOG:
                            if state["hot_staging"]:
                                if 0x240 <= r2 <= 0x240 + state["staging_count"]:
                                    state["hot_apply_pending"] = True
                                    u.reg_write(A.UC_ARM_REG_R0, 0)
                                elif r2 == 0x260 and state["hot_apply_pending"]:
                                    state["catalog_count"] = state["staging_count"]
                                    state["catalog_digest"] = r1
                                    state["hot_staging"] = False
                                    u.reg_write(A.UC_ARM_REG_R0, 0)
                                else:
                                    u.reg_write(A.UC_ARM_REG_R0, (-22) & 0xFFFFFFFF)
                            elif r2 == ZVC_CATALOG_VERIFY:
                                ok = state["catalog_count"] > 0 and r1 == state["catalog_digest"]
                                u.reg_write(A.UC_ARM_REG_R0, 0 if ok else (-22) & 0xFFFFFFFF)
                            elif 0x201 <= r2 <= 0x212 and state["catalog_count"] > 0 and r1 == state["catalog_digest"]:
                                state["hot_staging"] = True
                                state["staging_count"] = r2 - 0x200
                                state["staging_slots"] = 0
                                state["hot_apply_pending"] = False
                                u.reg_write(A.UC_ARM_REG_R0, 0)
                            elif state["catalog_count"] == 0 and 1 <= r2 <= 24:
                                state["staging_count"] = r2
                                state["staging_slots"] = 0
                                u.reg_write(A.UC_ARM_REG_R0, 0)
                            elif r2 == ZVC_CATALOG_COMMIT and state["staging_slots"] == (1 << state["staging_count"]) - 1:
                                state["catalog_count"] = state["staging_count"]
                                state["catalog_digest"] = r1
                                u.reg_write(A.UC_ARM_REG_R0, 0)
                            else:
                                u.reg_write(A.UC_ARM_REG_R0, (-22) & 0xFFFFFFFF)
                        elif r0 == ZVC_FD_APPLY:
                            u.reg_write(A.UC_ARM_REG_R0, 0 if r2 <= state["catalog_count"] else (-22) & 0xFFFFFFFF)

                emu.hook_add(uc.UC_HOOK_CODE, on_code)
                emu.hook_add(uc.UC_HOOK_INTR, on_intr)

                def call(addr, r0=0, r1=0, r2=0):
                    emu.reg_write(A.UC_ARM_REG_SP, SP_TOP)
                    emu.reg_write(A.UC_ARM_REG_R0, r0)
                    emu.reg_write(A.UC_ARM_REG_R1, r1)
                    emu.reg_write(A.UC_ARM_REG_R2, r2)
                    emu.reg_write(A.UC_ARM_REG_LR, SENTINEL | 1)
                    emu.emu_start(addr | 1, SENTINEL, count=500000)
                    return emu.reg_read(A.UC_ARM_REG_R0)

                self.assertEqual(call(mod_base + (mod["on_off"] & ~1), 1), 0)
                self.assertEqual(state["catalog_count"], 18)

                bss_bytes = bytes(emu.mem_read(bss_base, BSS_BYTES))
                vt_ptr = None
                for off in range(0, BSS_BYTES - 4, 4):
                    val = struct.unpack_from("<I", bss_bytes, off)[0]
                    if bss_base < val < bss_base + BSS_BYTES:
                        fn_cand = struct.unpack_from("<I", bss_bytes, (val - bss_base) + 32 * 4)[0]
                        if mod_base < fn_cand < mod_base + len(code):
                            vt_ptr = (bss_base + off, fn_cand)
                            break
                ticker_obj, tick_fn = vt_ptr
                state["mouse_state"] = 6
                call(tick_fn, ticker_obj)  # arm touch_ready

                def tap(x, y):
                    state["mouse_x"], state["mouse_y"], state["mouse_state"] = x, y, 5
                    call(tick_fn, ticker_obj)
                    state["mouse_state"] = 6
                    call(tick_fn, ticker_obj)

                tap(580, 70)  # [导入] tab -> scans raw /dev/mmca1!
                expected_fn = "富士精选.bin" if fs_kind == "fat32" else "富士64G包.bin"
                self.assertTrue(any(expected_fn in t for t in state["texts"].values()), state["texts"])
                tap(512, 170)  # select row 1
                tap(512, 420)  # [载入]
                self.assertEqual(state["catalog_count"], 2)
                self.assertTrue(any("01  经典负片" in t for t in state["texts"].values()))
                self.assertTrue(any("02  怀旧负片" in t for t in state["texts"].values()))
                self.assertEqual(state["sd_writes_seen"], [])
                self.assertEqual(state["mmap_allocs"], {})
                if fs_kind == "exfat64":
                    self.assertTrue(any(h >= 1 for h in state["llseek_hi_seen"]), "Expected >4 GiB 64-bit llseek")

    def test_unicorn_sd_native_fsys_and_83_fallback(self):
        """Verify Tier-2 native libInfraFsys.so SD scan, 8.3 short-name fallback, and read-only load."""
        d18_path = D18_PATH
        r1 = dict(lut_packer.load_input_spec(f"{d18_path}#10"), name="经典负片")
        r2 = dict(lut_packer.load_input_spec(f"{d18_path}#11"), name="怀旧负片")
        bundle_cn = lut_packer.pack_bundle([r1, r2])
        bundle_film = lut_packer.pack_bundle([dict(r2, name="富士胶片")])

        blob = MOD_PATH.read_bytes()
        mod = parse_smod_v2(blob)
        _, rels = parse_rlc1(mod["tail"])
        libobj_base = 0x06031000
        bias = libobj_base - REF_LIBOBJ_LO
        mod_base = 0x04A00000
        code = bytearray(mod["code"])
        for word_ref in rels:
            off = word_ref & 0x00FFFFFF
            struct.pack_into("<I", code, off, struct.unpack_from("<I", code, off)[0] + bias)

        emu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_ARM)
        enable_vfp(emu)
        emu.mem_map(mod_base, 0x20000)
        emu.mem_write(mod_base, bytes(code))
        bss_base = mod_base + len(code)
        emu.mem_map(libobj_base + 0x003E0000, 0x00060000)
        emu.mem_map(libobj_base + 0x00610000, 0x00070000)
        emu.mem_map(libobj_base + 0x00890000, 0x00030000)

        DATA_BASE = 0x18000000
        emu.mem_map(DATA_BASE, 0x10000)
        WIDGET_VT_MEM = DATA_BASE + 0x100
        on_anim_rel = libobj_base + LIBOBJ_SYMS["_ZN2ux6wgtsys10WidgetBase9onAnimateEv"]
        struct.pack_into("<I", (buf := bytearray(44 * 4)), (2 + 32) * 4, on_anim_rel)
        emu.mem_write(WIDGET_VT_MEM, bytes(buf))
        WIDGET_VPTR = WIDGET_VT_MEM + 8

        SYS_OBJ, KEYS_OBJ = DATA_BASE + 0x1000, DATA_BASE + 0x1100
        LAYER_UI, LAYER_TICK = DATA_BASE + 0x1200, DATA_BASE + 0x1300
        SP_TOP, SENTINEL = 0x20010000, 0x30000000
        emu.mem_map(0x20000000, 0x20000)
        emu.mem_map(SENTINEL, 0x1000)
        emu.mem_write(SENTINEL, b"\xfe\xe7" * 8)

        stub_addrs = {name: libobj_base + (off & ~1) for name, off in LIBOBJ_SYMS.items()}
        destroy_layer_addr = libobj_base + 0x0061E7AE
        for addr in list(stub_addrs.values()) + [destroy_layer_addr]:
            emu.mem_write(addr, b"\x70\x47")

        # Map mock /usr/lib/libInfraFsys.so at 0x074A5000 with exact a7C FW 2.00 prologues + bx lr
        fsys_base = 0x074A5000
        emu.mem_map(fsys_base, 0x20000)
        fsys_prologues = {
            0x000188A0: bytes.fromhex("26490120f8b57944"),
            0x00018E54: bytes.fromhex("2c49f0b5044683b0"),
            0x00018F1C: bytes.fromhex("2de9f04f0e467f49"),
            0x00019D1C: bytes.fromhex("2de9f0438846adf5"),
            0x00019F08: bytes.fromhex("54492de9f8430446"),
            0x0001E410: bytes.fromhex("2de9f0430d463949"),
        }
        for off, sig in fsys_prologues.items():
            emu.mem_write(fsys_base + off, sig + b"\x70\x47")

        # Precomputed FNV-1a-32 preimage yielding 0x01e02c42 over first 4096 B at exact file len 427984
        mock_fsys_head = b"\x00" * 4092 + bytes.fromhex("598f8e3b")
        maps_bytes = (
            f"{fsys_base:08x}-{fsys_base + 0x20000:08x} r-xp 00000000 fc:0f 54731      /usr/lib/libInfraFsys.so\n"
        ).encode("ascii")

        state = {
            "staging_count": 0, "staging_slots": 0, "hot_staging": False,
            "hot_apply_pending": False, "catalog_count": 0, "catalog_digest": 0,
            "layers_by_id": {}, "texts": {}, "mouse_state": 6, "mouse_x": 0, "mouse_y": 0,
            "blk_devs": {"/dev/mmca1": {0: b"\x00" * 512}},
            "vfs_files": {
                "/usr/lib/libInfraFsys.so": (427984, mock_fsys_head),
                "/proc/self/maps": (len(maps_bytes), maps_bytes),
            },
            "open_fds": {}, "next_fd": 10, "mmap_next": 0x10000000, "mmap_allocs": {},
            "fsys_find_idx": 0, "fsys_handles": {}, "fsys_opened": [], "blk_opens": [],
            "tick_ms": 1000,
        }

        def read_cstr(u, p):
            return bytes(u.mem_read(p, 128)).split(b"\0", 1)[0].decode("utf-8", "replace")

        def write_dta(u, dta_ptr, disp_name, s83_name, fsize):
            u.mem_write(dta_ptr, b"\x00" * 0x828)
            u.mem_write(dta_ptr + 0x4AF, disp_name.encode("utf-8") + b"\0")
            u.mem_write(dta_ptr + 0x4A2, s83_name.encode("ascii") + b"\0")
            u.mem_write(dta_ptr + 0x00, struct.pack("<I", dta_ptr + 0x4AF))
            u.mem_write(dta_ptr + 0x08, struct.pack("<Q", fsize))
            u.mem_write(dta_ptr + 0x26, b"\x20")

        def on_code(u, address, _size, _ud):
            if address == stub_addrs["_ZN2ux6wgtsys12WidgetSystem15sys_getInstanceEv"]:
                u.reg_write(A.UC_ARM_REG_R0, SYS_OBJ)
            elif address == stub_addrs["_ZN10InfraInput11GetInstanceEv"]:
                u.reg_write(A.UC_ARM_REG_R0, KEYS_OBJ)
            elif address == stub_addrs["_ZN2ux4core2ID5genIDEPKc"]:
                u.reg_write(A.UC_ARM_REG_R0, fnv1a_32(read_cstr(u, u.reg_read(A.UC_ARM_REG_R0)).encode("utf-8")))
            elif address == stub_addrs["_ZN2ux6wgtsys12WidgetSystem11createLayerERKNS_4core2IDE"]:
                lid = struct.unpack("<I", bytes(u.mem_read(u.reg_read(A.UC_ARM_REG_R1), 4)))[0]
                h = LAYER_UI if not state["layers_by_id"] else LAYER_TICK
                state["layers_by_id"][lid] = h
                u.reg_write(A.UC_ARM_REG_R0, h)
            elif address == stub_addrs["_ZNK2ux6wgtsys12WidgetSystem8getLayerERKNS_4core2IDE"]:
                lid = struct.unpack("<I", bytes(u.mem_read(u.reg_read(A.UC_ARM_REG_R1), 4)))[0]
                u.reg_write(A.UC_ARM_REG_R0, state["layers_by_id"].get(lid, 0))
            elif address == stub_addrs["_ZN2ux6wgtsys6WidgetC1Ev"]:
                u.mem_write(u.reg_read(A.UC_ARM_REG_R0), struct.pack("<I", WIDGET_VPTR))
            elif address == stub_addrs["_ZN9GEN_Label7setFontEj"]:
                u.mem_write(u.reg_read(A.UC_ARM_REG_R0) + 0x1F4, struct.pack("<I", 0x12345678))
            elif address == stub_addrs["_ZN9GEN_Label13setTextDirectEPKc"]:
                state["texts"][u.reg_read(A.UC_ARM_REG_R0)] = read_cstr(u, u.reg_read(A.UC_ARM_REG_R1))
            elif address == stub_addrs["_ZNK2ux6wgtsys12WidgetSystem24getMousePosInFramebufferEhRsS2_"]:
                u.mem_write(u.reg_read(A.UC_ARM_REG_R2), struct.pack("<h", state["mouse_x"]))
                u.mem_write(u.reg_read(A.UC_ARM_REG_R3), struct.pack("<h", state["mouse_y"]))
            elif address == stub_addrs["_ZNK2ux6wgtsys12WidgetSystem13getMouseStateEhh"]:
                u.reg_write(A.UC_ARM_REG_R0, state["mouse_state"])
            elif address == stub_addrs["_ZN10InfraInput14GetEventStatusEiiP16_InfraInputEvent"]:
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif address == fsys_base + 0x000188A0:  # Fsys_GetMountDrives
                u.reg_write(A.UC_ARM_REG_R0, 1)  # A:
                u.reg_write(A.UC_ARM_REG_PC, u.reg_read(A.UC_ARM_REG_LR))
            elif address == fsys_base + 0x00019D1C:  # Fsys_FindFirst(pat, attr, dta)
                pat = read_cstr(u, u.reg_read(A.UC_ARM_REG_R0))
                dta_ptr = u.reg_read(A.UC_ARM_REG_R2)
                if pat == "A:/ZVC/*":
                    state["fsys_find_idx"] = 1
                    write_dta(u, dta_ptr, "cinema_09.bin", "CINEMA~1.BIN", len(bundle_cn))
                    u.reg_write(A.UC_ARM_REG_R0, 0)
                else:
                    u.reg_write(A.UC_ARM_REG_R0, 0x80010002)
                u.reg_write(A.UC_ARM_REG_PC, u.reg_read(A.UC_ARM_REG_LR))
            elif address == fsys_base + 0x00019F08:  # Fsys_FindNext(dta)
                dta_ptr = u.reg_read(A.UC_ARM_REG_R0)
                if state["fsys_find_idx"] == 1:
                    state["fsys_find_idx"] = 2
                    write_dta(u, dta_ptr, "film_12.bin", "FILM_12.BIN", len(bundle_film))
                    u.reg_write(A.UC_ARM_REG_R0, 0)
                else:
                    u.reg_write(A.UC_ARM_REG_R0, 0x80010002)
                u.reg_write(A.UC_ARM_REG_PC, u.reg_read(A.UC_ARM_REG_LR))
            elif address == fsys_base + 0x0001E410:  # Fsys_Open(path, *handle, flags)
                path = read_cstr(u, u.reg_read(A.UC_ARM_REG_R0))
                h_ptr = u.reg_read(A.UC_ARM_REG_R1)
                flags = u.reg_read(A.UC_ARM_REG_R2)
                state["fsys_opened"].append((path, flags))
                if path == "A:/ZVC/cinema_09.bin":
                    # Simulate Sony PrFILE 8.3 CreatePathInfo rejection -> force 8.3 short_name fallback!
                    u.reg_write(A.UC_ARM_REG_R0, 0x80000041)
                elif path == "A:/ZVC/CINEMA~1.BIN" and flags == 1:
                    fh = 0x1001
                    state["fsys_handles"][fh] = [bundle_cn, 0]
                    u.mem_write(h_ptr, struct.pack("<I", fh))
                    u.reg_write(A.UC_ARM_REG_R0, 0)
                else:
                    u.reg_write(A.UC_ARM_REG_R0, 0x80000041)
                u.reg_write(A.UC_ARM_REG_PC, u.reg_read(A.UC_ARM_REG_LR))
            elif address == fsys_base + 0x00018F1C:  # Fsys_Read(fh, buf, len)
                fh = u.reg_read(A.UC_ARM_REG_R0)
                buf_p = u.reg_read(A.UC_ARM_REG_R1)
                want = u.reg_read(A.UC_ARM_REG_R2)
                data, pos = state["fsys_handles"][fh]
                take = min(want, len(data) - pos, 4096)
                u.mem_write(buf_p, data[pos : pos + take])
                state["fsys_handles"][fh][1] = pos + take
                u.reg_write(A.UC_ARM_REG_R0, take)
                u.reg_write(A.UC_ARM_REG_PC, u.reg_read(A.UC_ARM_REG_LR))
            elif address == fsys_base + 0x00018E54:  # Fsys_Close(fh)
                state["fsys_handles"].pop(u.reg_read(A.UC_ARM_REG_R0), None)
                u.reg_write(A.UC_ARM_REG_R0, 0)
                u.reg_write(A.UC_ARM_REG_PC, u.reg_read(A.UC_ARM_REG_LR))

        def on_intr(u, intno, _):
            if intno != 2:
                return
            r7 = u.reg_read(A.UC_ARM_REG_R7)
            r0, r1, r2, r3, r4 = (
                u.reg_read(A.UC_ARM_REG_R0),
                u.reg_read(A.UC_ARM_REG_R1),
                u.reg_read(A.UC_ARM_REG_R2),
                u.reg_read(A.UC_ARM_REG_R3),
                u.reg_read(A.UC_ARM_REG_R4),
            )
            if r7 == 224:
                u.reg_write(A.UC_ARM_REG_R0, 777)
            elif r7 == 263:
                state["tick_ms"] += 25
                t_ms = state["tick_ms"]
                u.mem_write(r1, struct.pack("<II", t_ms // 1000, (t_ms % 1000) * 1000000))
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif r7 == 5:
                p = read_cstr(u, r0)
                if p == "/tmp_bt/mods/look_picker.log":
                    u.reg_write(A.UC_ARM_REG_R0, (-2) & 0xFFFFFFFF)
                    return
                if p in state["vfs_files"]:
                    vsz, vbytes = state["vfs_files"][p]
                    fd = state["next_fd"]
                    state["next_fd"] += 1
                    state["open_fds"][fd] = {"kind": "vfile", "size": vsz, "data": vbytes, "pos": 0}
                    u.reg_write(A.UC_ARM_REG_R0, fd)
                    return
                if p in state["blk_devs"]:
                    state["blk_opens"].append(p)
                    if (r1 & 0x20000) == 0:
                        u.reg_write(A.UC_ARM_REG_R0, (-75) & 0xFFFFFFFF)
                        return
                    fd = state["next_fd"]
                    state["next_fd"] += 1
                    state["open_fds"][fd] = {"kind": "blk_eio", "pos": 0}
                    u.reg_write(A.UC_ARM_REG_R0, fd)
                    return
                u.reg_write(A.UC_ARM_REG_R0, (-2) & 0xFFFFFFFF)
            elif r7 == 6:
                state["open_fds"].pop(r0, None)
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif r7 == 3:
                f = state["open_fds"][r0]
                if f["kind"] == "blk_eio":
                    u.reg_write(A.UC_ARM_REG_R0, (-5) & 0xFFFFFFFF)  # Live View /dev/mmca1 -EIO
                    return
                pos = f["pos"]
                chunk = f["data"][pos : pos + r2]
                f["pos"] += len(chunk)
                u.mem_write(r1, chunk)
                u.reg_write(A.UC_ARM_REG_R0, len(chunk))
            elif r7 == 140:  # _llseek
                f = state["open_fds"][r0]
                off64 = ((r1 & 0xFFFFFFFF) << 32) | (r2 & 0xFFFFFFFF)
                if r4 == 2:
                    new_pos = f["size"] + off64
                elif r4 == 0:
                    new_pos = off64
                else:
                    u.reg_write(A.UC_ARM_REG_R0, (-22) & 0xFFFFFFFF)
                    return
                f["pos"] = new_pos
                u.mem_write(r3, struct.pack("<Q", new_pos))
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif r7 == 192:
                sz = (r1 + 0xFFF) & ~0xFFF
                addr = state["mmap_next"]
                state["mmap_next"] += sz
                u.mem_map(addr, sz)
                state["mmap_allocs"][addr] = sz
                u.reg_write(A.UC_ARM_REG_R0, addr)
            elif r7 == 91:
                if r0 in state["mmap_allocs"]:
                    u.mem_unmap(r0, state["mmap_allocs"].pop(r0))
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif r7 == 4:
                if r0 == ZVC_FD_LOAD:
                    pkt = bytes(u.mem_read(r1, r2))
                    state["staging_slots"] |= (1 << struct.unpack_from("<I", pkt, 0)[0])
                    u.reg_write(A.UC_ARM_REG_R0, 0)
                elif r0 == ZVC_FD_CATALOG:
                    if state["hot_staging"]:
                        if 0x240 <= r2 <= 0x240 + state["staging_count"]:
                            state["hot_apply_pending"] = True
                            u.reg_write(A.UC_ARM_REG_R0, 0)
                        elif r2 == 0x260 and state["hot_apply_pending"]:
                            state["catalog_count"] = state["staging_count"]
                            state["catalog_digest"] = r1
                            state["hot_staging"] = False
                            u.reg_write(A.UC_ARM_REG_R0, 0)
                        else:
                            u.reg_write(A.UC_ARM_REG_R0, (-22) & 0xFFFFFFFF)
                    elif r2 == ZVC_CATALOG_VERIFY:
                        ok = state["catalog_count"] > 0 and r1 == state["catalog_digest"]
                        u.reg_write(A.UC_ARM_REG_R0, 0 if ok else (-22) & 0xFFFFFFFF)
                    elif 0x201 <= r2 <= 0x212 and state["catalog_count"] > 0 and r1 == state["catalog_digest"]:
                        state["hot_staging"] = True
                        state["staging_count"] = r2 - 0x200
                        state["staging_slots"] = 0
                        state["hot_apply_pending"] = False
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                    elif state["catalog_count"] == 0 and 1 <= r2 <= 24:
                        state["staging_count"] = r2
                        state["staging_slots"] = 0
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                    elif r2 == ZVC_CATALOG_COMMIT and state["staging_slots"] == (1 << state["staging_count"]) - 1:
                        state["catalog_count"] = state["staging_count"]
                        state["catalog_digest"] = r1
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                    else:
                        u.reg_write(A.UC_ARM_REG_R0, (-22) & 0xFFFFFFFF)
                elif r0 == ZVC_FD_APPLY:
                    u.reg_write(A.UC_ARM_REG_R0, 0 if r2 <= state["catalog_count"] else (-22) & 0xFFFFFFFF)

        emu.hook_add(uc.UC_HOOK_CODE, on_code)
        emu.hook_add(uc.UC_HOOK_INTR, on_intr)

        def call(addr, r0=0, r1=0, r2=0):
            emu.reg_write(A.UC_ARM_REG_SP, SP_TOP)
            emu.reg_write(A.UC_ARM_REG_R0, r0)
            emu.reg_write(A.UC_ARM_REG_R1, r1)
            emu.reg_write(A.UC_ARM_REG_R2, r2)
            emu.reg_write(A.UC_ARM_REG_LR, SENTINEL | 1)
            emu.emu_start(addr | 1, SENTINEL, count=500000)
            return emu.reg_read(A.UC_ARM_REG_R0)

        self.assertEqual(call(mod_base + (mod["on_off"] & ~1), 1), 0)
        self.assertEqual(state["catalog_count"], 18)

        bss_bytes = bytes(emu.mem_read(bss_base, BSS_BYTES))
        vt_ptr = None
        for off in range(0, BSS_BYTES - 4, 4):
            val = struct.unpack_from("<I", bss_bytes, off)[0]
            if bss_base < val < bss_base + BSS_BYTES:
                fn_cand = struct.unpack_from("<I", bss_bytes, (val - bss_base) + 32 * 4)[0]
                if mod_base < fn_cand < mod_base + len(code):
                    vt_ptr = (bss_base + off, fn_cand)
                    break
        ticker_obj, tick_fn = vt_ptr
        state["mouse_state"] = 6
        call(tick_fn, ticker_obj)

        def tap(x, y):
            state["mouse_x"], state["mouse_y"], state["mouse_state"] = x, y, 5
            call(tick_fn, ticker_obj)
            state["mouse_state"] = 6
            call(tick_fn, ticker_obj)

        tap(580, 70)  # [导入] tab -> resolves libInfraFsys.so -> discovers both packs!
        self.assertTrue(any("cinema_09.bin" in t for t in state["texts"].values()), state["texts"])
        self.assertTrue(any("film_12.bin" in t for t in state["texts"].values()), state["texts"])
        tap(512, 170)  # select row 1 (cinema_09.bin)
        tap(512, 420)  # [载入] -> triggers 8.3 CINEMA~1.BIN fallback!
        self.assertIn(("A:/ZVC/cinema_09.bin", 1), state["fsys_opened"])
        self.assertIn(("A:/ZVC/CINEMA~1.BIN", 1), state["fsys_opened"])
        self.assertEqual(state["catalog_count"], 2)
        self.assertTrue(any("01  经典负片" in t for t in state["texts"].values()))
        self.assertTrue(any("02  怀旧负片" in t for t in state["texts"].values()))
        self.assertEqual(state["fsys_handles"], {})
        self.assertEqual(state["mmap_allocs"], {})
        self.assertEqual(state["blk_opens"], [])

    def test_unicorn_sd_native_fsys_missing_zvc_never_opens_raw_blk(self):
        """Issue #1 regression: when libInfraFsys.so resolves, E1/E2/E3 must NEVER open /dev/mmca*."""
        blob = MOD_PATH.read_bytes()
        mod = parse_smod_v2(blob)
        _, rels = parse_rlc1(mod["tail"])
        libobj_base = 0x06031000
        bias = libobj_base - REF_LIBOBJ_LO
        mod_base = 0x04A00000
        code_template = bytearray(mod["code"])
        for word_ref in rels:
            off = word_ref & 0x00FFFFFF
            struct.pack_into("<I", code_template, off, struct.unpack_from("<I", code_template, off)[0] + bias)

        fsys_prologues = {
            0x000188A0: bytes.fromhex("26490120f8b57944"),
            0x00018E54: bytes.fromhex("2c49f0b5044683b0"),
            0x00018F1C: bytes.fromhex("2de9f04f0e467f49"),
            0x00019D1C: bytes.fromhex("2de9f0438846adf5"),
            0x00019F08: bytes.fromhex("54492de9f8430446"),
            0x0001E410: bytes.fromhex("2de9f0430d463949"),
        }
        mock_fsys_head = b"\x00" * 4092 + bytes.fromhex("598f8e3b")
        fsys_base = 0x074A5000
        maps_bytes = (
            f"{fsys_base:08x}-{fsys_base + 0x20000:08x} r-xp 00000000 fc:0f 54731      /usr/lib/libInfraFsys.so\n"
        ).encode("ascii")

        cases = (
            ("missing_zvc_e2", 1, 0x80000042, "无包 E2000042"),
            ("empty_zvc_e3", 1, 0, "无包 E3000000"),
            ("no_card_e1", 0, 0x80000042, "无包 E1000000"),
        )
        for case_name, mounts_mask, ff_rc, expected_diag in cases:
            with self.subTest(case=case_name):
                emu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_ARM)
                enable_vfp(emu)
                emu.mem_map(mod_base, 0x20000)
                emu.mem_write(mod_base, bytes(code_template))
                bss_base = mod_base + len(code_template)
                emu.mem_map(libobj_base + 0x003E0000, 0x00060000)
                emu.mem_map(libobj_base + 0x00610000, 0x00070000)
                emu.mem_map(libobj_base + 0x00890000, 0x00030000)

                DATA_BASE = 0x18000000
                emu.mem_map(DATA_BASE, 0x10000)
                WIDGET_VT_MEM = DATA_BASE + 0x100
                on_anim_rel = libobj_base + LIBOBJ_SYMS["_ZN2ux6wgtsys10WidgetBase9onAnimateEv"]
                struct.pack_into("<I", (buf := bytearray(44 * 4)), (2 + 32) * 4, on_anim_rel)
                emu.mem_write(WIDGET_VT_MEM, bytes(buf))
                WIDGET_VPTR = WIDGET_VT_MEM + 8

                SYS_OBJ, KEYS_OBJ = DATA_BASE + 0x1000, DATA_BASE + 0x1100
                LAYER_UI, LAYER_TICK = DATA_BASE + 0x1200, DATA_BASE + 0x1300
                SP_TOP, SENTINEL = 0x20010000, 0x30000000
                emu.mem_map(0x20000000, 0x20000)
                emu.mem_map(SENTINEL, 0x1000)
                emu.mem_write(SENTINEL, b"\xfe\xe7" * 8)

                stub_addrs = {name: libobj_base + (off & ~1) for name, off in LIBOBJ_SYMS.items()}
                destroy_layer_addr = libobj_base + 0x0061E7AE
                for addr in list(stub_addrs.values()) + [destroy_layer_addr]:
                    emu.mem_write(addr, b"\x70\x47")

                emu.mem_map(fsys_base, 0x20000)
                for off, sig in fsys_prologues.items():
                    emu.mem_write(fsys_base + off, sig + b"\x70\x47")

                state = {
                    "staging_count": 0, "staging_slots": 0, "catalog_count": 0,
                    "layers_by_id": {}, "texts": {}, "mouse_state": 6, "mouse_x": 0, "mouse_y": 0,
                    "blk_devs": {"/dev/mmca1": {0: b"\x00" * 512}, "/dev/mmca": {0: b"\x00" * 512}},
                    "vfs_files": {
                        "/usr/lib/libInfraFsys.so": (427984, mock_fsys_head),
                        "/proc/self/maps": (len(maps_bytes), maps_bytes),
                    },
                    "open_fds": {}, "next_fd": 10, "mmap_next": 0x10000000, "mmap_allocs": {},
                    "blk_opens": [], "tick_ms": 1000,
                }

                def read_cstr(u, p):
                    return bytes(u.mem_read(p, 128)).split(b"\0", 1)[0].decode("utf-8", "replace")

                def write_non_bin_dta(u, dta_ptr):
                    u.mem_write(dta_ptr, b"\x00" * 0x828)
                    u.mem_write(dta_ptr + 0x4AF, b"README.TXT\0")
                    u.mem_write(dta_ptr + 0x4A2, b"README.TXT\0")
                    u.mem_write(dta_ptr + 0x00, struct.pack("<I", dta_ptr + 0x4AF))
                    u.mem_write(dta_ptr + 0x08, struct.pack("<Q", 64))
                    u.mem_write(dta_ptr + 0x26, b"\x20")

                def on_code(u, address, _size, _ud):
                    if address == stub_addrs["_ZN2ux6wgtsys12WidgetSystem15sys_getInstanceEv"]:
                        u.reg_write(A.UC_ARM_REG_R0, SYS_OBJ)
                    elif address == stub_addrs["_ZN10InfraInput11GetInstanceEv"]:
                        u.reg_write(A.UC_ARM_REG_R0, KEYS_OBJ)
                    elif address == stub_addrs["_ZN2ux4core2ID5genIDEPKc"]:
                        u.reg_write(A.UC_ARM_REG_R0, fnv1a_32(read_cstr(u, u.reg_read(A.UC_ARM_REG_R0)).encode("utf-8")))
                    elif address == stub_addrs["_ZN2ux6wgtsys12WidgetSystem11createLayerERKNS_4core2IDE"]:
                        lid = struct.unpack("<I", bytes(u.mem_read(u.reg_read(A.UC_ARM_REG_R1), 4)))[0]
                        h = LAYER_UI if not state["layers_by_id"] else LAYER_TICK
                        state["layers_by_id"][lid] = h
                        u.reg_write(A.UC_ARM_REG_R0, h)
                    elif address == stub_addrs["_ZNK2ux6wgtsys12WidgetSystem8getLayerERKNS_4core2IDE"]:
                        lid = struct.unpack("<I", bytes(u.mem_read(u.reg_read(A.UC_ARM_REG_R1), 4)))[0]
                        u.reg_write(A.UC_ARM_REG_R0, state["layers_by_id"].get(lid, 0))
                    elif address == stub_addrs["_ZN2ux6wgtsys6WidgetC1Ev"]:
                        u.mem_write(u.reg_read(A.UC_ARM_REG_R0), struct.pack("<I", WIDGET_VPTR))
                    elif address == stub_addrs["_ZN9GEN_Label7setFontEj"]:
                        u.mem_write(u.reg_read(A.UC_ARM_REG_R0) + 0x1F4, struct.pack("<I", 0x12345678))
                    elif address == stub_addrs["_ZN9GEN_Label13setTextDirectEPKc"]:
                        state["texts"][u.reg_read(A.UC_ARM_REG_R0)] = read_cstr(u, u.reg_read(A.UC_ARM_REG_R1))
                    elif address == stub_addrs["_ZNK2ux6wgtsys12WidgetSystem24getMousePosInFramebufferEhRsS2_"]:
                        u.mem_write(u.reg_read(A.UC_ARM_REG_R2), struct.pack("<h", state["mouse_x"]))
                        u.mem_write(u.reg_read(A.UC_ARM_REG_R3), struct.pack("<h", state["mouse_y"]))
                    elif address == stub_addrs["_ZNK2ux6wgtsys12WidgetSystem13getMouseStateEhh"]:
                        u.reg_write(A.UC_ARM_REG_R0, state["mouse_state"])
                    elif address == stub_addrs["_ZN10InfraInput14GetEventStatusEiiP16_InfraInputEvent"]:
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                    elif address == fsys_base + 0x000188A0:  # Fsys_GetMountDrives
                        u.reg_write(A.UC_ARM_REG_R0, mounts_mask)
                        u.reg_write(A.UC_ARM_REG_PC, u.reg_read(A.UC_ARM_REG_LR))
                    elif address == fsys_base + 0x00019D1C:  # Fsys_FindFirst
                        dta_ptr = u.reg_read(A.UC_ARM_REG_R2)
                        if ff_rc == 0:
                            write_non_bin_dta(u, dta_ptr)
                        u.reg_write(A.UC_ARM_REG_R0, ff_rc)
                        u.reg_write(A.UC_ARM_REG_PC, u.reg_read(A.UC_ARM_REG_LR))
                    elif address == fsys_base + 0x00019F08:  # Fsys_FindNext
                        u.reg_write(A.UC_ARM_REG_R0, 0x80010002)
                        u.reg_write(A.UC_ARM_REG_PC, u.reg_read(A.UC_ARM_REG_LR))

                def on_intr(u, intno, _):
                    if intno != 2:
                        return
                    r7 = u.reg_read(A.UC_ARM_REG_R7)
                    r0, r1, r2, r3, r4 = (
                        u.reg_read(A.UC_ARM_REG_R0),
                        u.reg_read(A.UC_ARM_REG_R1),
                        u.reg_read(A.UC_ARM_REG_R2),
                        u.reg_read(A.UC_ARM_REG_R3),
                        u.reg_read(A.UC_ARM_REG_R4),
                    )
                    if r7 == 224:
                        u.reg_write(A.UC_ARM_REG_R0, 777)
                    elif r7 == 263:
                        state["tick_ms"] += 25
                        t_ms = state["tick_ms"]
                        u.mem_write(r1, struct.pack("<II", t_ms // 1000, (t_ms % 1000) * 1000000))
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                    elif r7 == 5:
                        p = read_cstr(u, r0)
                        if p.startswith("/dev/mmca") or p.startswith("/dev/mmcblk"):
                            state["blk_opens"].append(p)
                        if p == "/tmp_bt/mods/look_picker.log":
                            u.reg_write(A.UC_ARM_REG_R0, (-2) & 0xFFFFFFFF)
                            return
                        if p in state["vfs_files"]:
                            vsz, vbytes = state["vfs_files"][p]
                            fd = state["next_fd"]
                            state["next_fd"] += 1
                            state["open_fds"][fd] = {"kind": "vfile", "size": vsz, "data": vbytes, "pos": 0}
                            u.reg_write(A.UC_ARM_REG_R0, fd)
                            return
                        u.reg_write(A.UC_ARM_REG_R0, (-2) & 0xFFFFFFFF)
                    elif r7 == 6:
                        state["open_fds"].pop(r0, None)
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                    elif r7 == 3:
                        f = state["open_fds"][r0]
                        pos = f["pos"]
                        chunk = f["data"][pos : pos + r2]
                        f["pos"] += len(chunk)
                        u.mem_write(r1, chunk)
                        u.reg_write(A.UC_ARM_REG_R0, len(chunk))
                    elif r7 == 140:
                        f = state["open_fds"][r0]
                        off64 = ((r1 & 0xFFFFFFFF) << 32) | (r2 & 0xFFFFFFFF)
                        new_pos = (f["size"] + off64) if r4 == 2 else off64
                        f["pos"] = new_pos
                        u.mem_write(r3, struct.pack("<Q", new_pos))
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                    elif r7 == 192:
                        sz = (r1 + 0xFFF) & ~0xFFF
                        addr = state["mmap_next"]
                        state["mmap_next"] += sz
                        u.mem_map(addr, sz)
                        state["mmap_allocs"][addr] = sz
                        u.reg_write(A.UC_ARM_REG_R0, addr)
                    elif r7 == 91:
                        if r0 in state["mmap_allocs"]:
                            u.mem_unmap(r0, state["mmap_allocs"].pop(r0))
                        u.reg_write(A.UC_ARM_REG_R0, 0)
                    elif r7 == 4:
                        if r0 == ZVC_FD_LOAD:
                            pkt = bytes(u.mem_read(r1, r2))
                            state["staging_slots"] |= (1 << struct.unpack_from("<I", pkt, 0)[0])
                            u.reg_write(A.UC_ARM_REG_R0, 0)
                        elif r0 == ZVC_FD_CATALOG:
                            if state["catalog_count"] == 0 and 1 <= r2 <= 24:
                                state["staging_count"] = r2
                                state["staging_slots"] = 0
                                u.reg_write(A.UC_ARM_REG_R0, 0)
                            elif r2 == ZVC_CATALOG_COMMIT and state["staging_slots"] == (1 << state["staging_count"]) - 1:
                                state["catalog_count"] = state["staging_count"]
                                u.reg_write(A.UC_ARM_REG_R0, 0)
                            else:
                                u.reg_write(A.UC_ARM_REG_R0, (-22) & 0xFFFFFFFF)
                        elif r0 == ZVC_FD_APPLY:
                            u.reg_write(A.UC_ARM_REG_R0, 0 if r2 <= state["catalog_count"] else (-22) & 0xFFFFFFFF)

                emu.hook_add(uc.UC_HOOK_CODE, on_code)
                emu.hook_add(uc.UC_HOOK_INTR, on_intr)

                def call(addr, r0=0, r1=0, r2=0):
                    emu.reg_write(A.UC_ARM_REG_SP, SP_TOP)
                    emu.reg_write(A.UC_ARM_REG_R0, r0)
                    emu.reg_write(A.UC_ARM_REG_R1, r1)
                    emu.reg_write(A.UC_ARM_REG_R2, r2)
                    emu.reg_write(A.UC_ARM_REG_LR, SENTINEL | 1)
                    emu.emu_start(addr | 1, SENTINEL, count=500000)
                    return emu.reg_read(A.UC_ARM_REG_R0)

                self.assertEqual(call(mod_base + (mod["on_off"] & ~1), 1), 0)
                bss_bytes = bytes(emu.mem_read(bss_base, BSS_BYTES))
                vt_ptr = None
                for off in range(0, BSS_BYTES - 4, 4):
                    val = struct.unpack_from("<I", bss_bytes, off)[0]
                    if bss_base < val < bss_base + BSS_BYTES:
                        fn_cand = struct.unpack_from("<I", bss_bytes, (val - bss_base) + 32 * 4)[0]
                        if mod_base < fn_cand < mod_base + len(code_template):
                            vt_ptr = (bss_base + off, fn_cand)
                            break
                ticker_obj, tick_fn = vt_ptr
                state["mouse_state"] = 6
                call(tick_fn, ticker_obj)

                state["mouse_x"], state["mouse_y"], state["mouse_state"] = 580, 70, 5
                call(tick_fn, ticker_obj)
                state["mouse_state"] = 6
                call(tick_fn, ticker_obj)

                self.assertEqual(state["blk_opens"], [])
                self.assertTrue(any(expected_diag in t for t in state["texts"].values()), state["texts"])
                self.assertEqual(state["mmap_allocs"], {})
                self.assertEqual(state["open_fds"], {})


if __name__ == "__main__":
    unittest.main()
