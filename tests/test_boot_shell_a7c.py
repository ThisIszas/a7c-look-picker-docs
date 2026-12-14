"""Offline & Unicorn tests for Stage 2.3 minimal boot shell, SD hot-updater, and WBI inspector."""
from __future__ import annotations

import hashlib
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

from elftools.elf.elffile import ELFFile
import unicorn as uc
import unicorn.arm_const as A

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import a7c_prepare_sd as prep  # noqa: E402
import a7c_stage2_boot_shell as bs  # noqa: E402
import a7c_wbi_inspect as wbi  # noqa: E402
import verify_elf_abi as vabi  # noqa: E402

PRELOAD_PATH = ROOT / ".lab" / "builds" / "boot-a7c" / "a7c_preload.so"
BOOTD_PATH = ROOT / ".lab" / "builds" / "boot-a7c" / "a7c_bootd.elf"
STOCK_WBI_PATH = ROOT / ".lab" / "dumps" / "a7c-fw200-stock" / "partitions" / "nflasha5.raw"
TEST_CN3_PATH = ROOT / ".lab" / "qemu" / "test_cn3.bin"


def _enable_vfp(emu: uc.Uc) -> None:
    cpacr = emu.reg_read(A.UC_ARM_REG_C1_C0_2)
    emu.reg_write(A.UC_ARM_REG_C1_C0_2, cpacr | (0xF << 20))
    emu.reg_write(A.UC_ARM_REG_FPEXC, 0x40000000)


def _load_elf_segments(emu: uc.Uc, elf_path: Path, bias: int = 0) -> tuple[ELFFile, int]:
    fh = elf_path.open("rb")
    ef = ELFFile(fh)
    mapped_pages: set[int] = set()
    for seg in ef.iter_segments():
        if seg["p_type"] != "PT_LOAD":
            continue
        vaddr = (seg["p_vaddr"] + bias) & ~0xFFF
        end = (seg["p_vaddr"] + bias + seg["p_memsz"] + 0xFFF) & ~0xFFF
        for page in range(vaddr, end, 0x1000):
            if page not in mapped_pages:
                emu.mem_map(page, 0x1000)
                mapped_pages.add(page)
        emu.mem_write(seg["p_vaddr"] + bias, seg.data())
    return ef, ef.header["e_entry"] + bias


def _build_sparse_exfat_64bit_boot(
    raw_files: dict[str, dict[str, bytes] | bytes],
    entry_set=prep._exfat_entry_set,
) -> dict[int, bytes]:
    """Sparse 64-bit >4 GiB exFAT block image keyed by LBA."""
    sector = 512
    spc_shift = 3  # 4 KiB clusters
    spc = 1 << spc_shift
    clus_bytes = sector * spc
    part_lba = 2048
    fat_off = 24
    fat_len = 256
    heap_off = fat_off + fat_len
    high_clu = 1_100_000  # (~4.2 GiB offset inside cluster heap -> exercises 64-bit _llseek!)
    part_sectors = heap_off + (high_clu + 128) * spc

    sectors: dict[int, bytearray] = {}

    def put_sec(abs_lba: int, data: bytes) -> None:
        assert len(data) == sector
        sectors[abs_lba] = bytearray(data)

    mbr = bytearray(sector)
    struct.pack_into("<16s", mbr, 446, struct.pack("<B3sB3sII", 0x00, b"\x00\x00\x00", 0x07, b"\x00\x00\x00", part_lba, part_sectors))
    struct.pack_into("<H", mbr, 510, 0xAA55)
    put_sec(0, bytes(mbr))

    vbr = bytearray(sector)
    vbr[0:3] = b"\xEB\x76\x90"
    vbr[3:11] = b"EXFAT   "
    root_clu = 4
    struct.pack_into(
        "<QQIIIIIIHHBBB",
        vbr,
        64,
        part_lba,
        part_sectors,
        fat_off,
        fat_len,
        heap_off,
        high_clu + 128,
        root_clu,
        0x11223344,
        0x0100,
        0,
        9,
        spc_shift,
        1,
    )
    struct.pack_into("<H", vbr, 510, 0xAA55)
    put_sec(part_lba, bytes(vbr))

    next_c = [high_clu]

    def write_clus(c: int, blob: bytes) -> int:
        n_clus = max(1, (len(blob) + clus_bytes - 1) // clus_bytes)
        start = next_c[0] if c == 0 else c
        if c == 0:
            next_c[0] += n_clus
        for i in range(n_clus):
            lba = part_lba + heap_off + (start + i - 2) * spc
            chunk = blob[i * clus_bytes : (i + 1) * clus_bytes].ljust(clus_bytes, b"\0")
            for s in range(spc):
                put_sec(lba + s, chunk[s * sector : (s + 1) * sector])
        return start

    root_ents = bytearray()
    for name, item in raw_files.items():
        if isinstance(item, dict):
            sub_ents = bytearray()
            for fname, fdata in item.items():
                fc = write_clus(0, fdata)
                sub_ents += entry_set(fname, False, fc, len(fdata), no_fat_chain=True)
            dc = write_clus(0, bytes(sub_ents))
            root_ents += entry_set(name, True, dc, len(sub_ents), no_fat_chain=True)
        else:
            fc = write_clus(0, item)
            root_ents += entry_set(name, False, fc, len(item), no_fat_chain=True)
    write_clus(root_clu, bytes(root_ents))
    return {k: bytes(v) for k, v in sectors.items()}


def _exfat_sony_entry_set(
    name: str, is_dir: bool, first_cluster: int, size: int, no_fat_chain: bool = False
) -> bytes:
    """Directory entry set in the layout the ILCE-7C firmware writes.

    Measured on the card of an ILCE-7C body (2026-12-15, raw root directory
    at LBA 33280):
      File entry  : timestamps where the Microsoft layout has the cluster
      Stream entry: name length at +0x03, length at +0x08, a non-zero word at
                    +0x0c, first cluster at +0x14, allocated size at +0x18
    A reader that takes the length as a 64 bit value at +0x08 therefore reads
    a huge number for every directory entry and loses the /mods directory.
    """
    u16 = name.encode("utf-16le")
    n_chars = len(u16) // 2
    n_name_ents = max(1, (n_chars + 14) // 15)
    sec_count = 1 + n_name_ents
    attr = 0x10 if is_dir else 0x20
    buf = bytearray((1 + sec_count) * 32)
    struct.pack_into("<BBHI", buf, 0, 0x85, sec_count, 0, attr)
    struct.pack_into("<IIII", buf, 8, 0x5D86822F, 0x5D86822F, 0x5D86822F, 0x00006464)
    stream = bytearray(32)
    stream[0] = 0xC0
    stream[1] = 0x03 if no_fat_chain else 0x01
    stream[3] = n_chars
    if is_dir:
        struct.pack_into("<I", stream, 4, size)       # bytes in use
        struct.pack_into("<I", stream, 8, 131072)    # allocated size
        struct.pack_into("<I", stream, 12, 2)         # the firmware writes 2 here
        struct.pack_into("<I", stream, 24, 131072)
    else:
        struct.pack_into("<I", stream, 4, 12345)      # not the length
        struct.pack_into("<I", stream, 8, size)       # the length
        struct.pack_into("<I", stream, 12, 0)
        struct.pack_into("<I", stream, 24, size)
    struct.pack_into("<I", stream, 20, first_cluster)
    buf[32:64] = stream
    for i in range(n_name_ents):
        off = (2 + i) * 32
        buf[off] = 0xC1
        chunk = u16[i * 30 : (i + 1) * 30]
        buf[off + 2 : off + 2 + len(chunk)] = chunk
    return bytes(buf)


def _build_sparse_fat32_boot(raw_files: dict[str, dict[str, bytes] | bytes]) -> dict[int, bytes]:
    """Sparse MBR + FAT32 (LFN + 8.3) image keyed by LBA."""
    sector = 512
    part_lba = 2048
    rsvd = 32
    nfats = 2
    fatsz = 64
    spc = 8
    clus_bytes = sector * spc
    tot_secs = 65536
    data_lba = rsvd + nfats * fatsz
    sectors: dict[int, bytearray] = {}

    def put_sec(abs_lba: int, data: bytes) -> None:
        sectors[abs_lba] = bytearray(data)

    mbr = bytearray(sector)
    struct.pack_into("<16s", mbr, 446, struct.pack("<B3sB3sII", 0x00, b"\x00\x00\x00", 0x0C, b"\x00\x00\x00", part_lba, tot_secs))
    struct.pack_into("<H", mbr, 510, 0xAA55)
    put_sec(0, bytes(mbr))

    vbr = bytearray(sector)
    vbr[11:13] = struct.pack("<H", sector)
    vbr[13] = spc
    vbr[14:16] = struct.pack("<H", rsvd)
    vbr[16] = nfats
    vbr[32:36] = struct.pack("<I", tot_secs)
    vbr[36:40] = struct.pack("<I", fatsz)
    vbr[44:48] = struct.pack("<I", 2)
    vbr[510:512] = b"\x55\xAA"
    put_sec(part_lba, bytes(vbr))

    fat: dict[int, int] = {0: 0x0FFFFFF8, 1: 0x0FFFFFFF, 2: 0x0FFFFFFF}
    next_c = [3]

    def alloc_write(blob: bytes) -> int:
        n_clus = max(1, (len(blob) + clus_bytes - 1) // clus_bytes)
        first = next_c[0]
        next_c[0] += n_clus
        for i in range(n_clus):
            c = first + i
            fat[c] = (c + 1) if i < n_clus - 1 else 0x0FFFFFFF
            lba = part_lba + data_lba + (c - 2) * spc
            chunk = blob[i * clus_bytes : (i + 1) * clus_bytes].ljust(clus_bytes, b"\0")
            for s in range(spc):
                put_sec(lba + s, chunk[s * sector : (s + 1) * sector])
        return first

    def make_83_lfn_entries(idx: int, full_name: str, is_dir: bool, cluster: int, size: int) -> bytes:
        short = f"F{idx:05d}  ".encode("ascii") + (b"   " if is_dir else b"MOD")
        csum = 0
        for b in short:
            csum = (((csum & 1) << 7) | (csum >> 1)) + b
            csum &= 0xFF
        u16 = [ord(ch) for ch in full_name] + [0]
        while len(u16) % 13 != 0:
            u16.append(0xFFFF)
        n_lfn = len(u16) // 13
        out = bytearray()
        for seq in range(n_lfn, 0, -1):
            c13 = u16[(seq - 1) * 13 : seq * 13]
            lfn = bytearray(32)
            lfn[0] = seq | (0x40 if seq == n_lfn else 0)
            lfn[11] = 0x0F
            lfn[13] = csum
            offs = (1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30)
            for k, o in enumerate(offs):
                struct.pack_into("<H", lfn, o, c13[k])
            out += lfn
        de = bytearray(32)
        de[0:11] = short
        de[11] = 0x10 if is_dir else 0x20
        struct.pack_into("<H", de, 20, cluster >> 16)
        struct.pack_into("<H", de, 26, cluster & 0xFFFF)
        struct.pack_into("<I", de, 28, size)
        return bytes(out + de)

    root_ents = bytearray()
    fidx = 1
    for name, item in raw_files.items():
        if isinstance(item, dict):
            sub_ents = bytearray()
            for fname, fdata in item.items():
                fc = alloc_write(fdata)
                sub_ents += make_83_lfn_entries(fidx, fname, False, fc, len(fdata))
                fidx += 1
            dc = alloc_write(bytes(sub_ents))
            root_ents += make_83_lfn_entries(fidx, name, True, dc, len(sub_ents))
            fidx += 1
        else:
            fc = alloc_write(item)
            root_ents += make_83_lfn_entries(fidx, name, False, fc, len(item))
            fidx += 1

    # Write FAT sectors
    fat_blob = bytearray(fatsz * sector)
    for clu, nxt in fat.items():
        struct.pack_into("<I", fat_blob, clu * 4, nxt)
    for fs in range(fatsz):
        put_sec(part_lba + rsvd + fs, bytes(fat_blob[fs * sector : (fs + 1) * sector]))

    root_lba = part_lba + data_lba
    chunk = bytes(root_ents).ljust(clus_bytes, b"\0")
    for s in range(spc):
        put_sec(root_lba + s, chunk[s * sector : (s + 1) * sector])
    return {k: bytes(v) for k, v in sectors.items()}


class TestStage2BootShell(unittest.TestCase):
    def test_abi_and_locked_manifest(self) -> None:
        loaded = bs.load_and_verify_boot_artifacts(ROOT)
        self.assertEqual(len(loaded), 2)
        self.assertEqual(sum(len(d) for _, d in loaded), 4876 + 15752)

        errs_pre, _warn_pre, info_pre = vabi.inspect_elf(PRELOAD_PATH.read_bytes(), "shared", (2, 4, 0))
        self.assertEqual(errs_pre, [], f"a7c_preload.so ABI errors: {errs_pre}")
        self.assertEqual(info_pre["dt_needed"], [])

        errs_d, _warn_d, info_d = vabi.inspect_elf(BOOTD_PATH.read_bytes(), "exec", (2, 4, 0))
        self.assertEqual(errs_d, [], f"a7c_bootd.elf ABI errors: {errs_d}")
        self.assertEqual(info_d["dt_needed"], [])

        self.assertEqual(
            bs.merge_ld_so_preload(None),
            "/setting/a7c_boot/a7c_preload.so\n",
        )
        self.assertEqual(
            bs.merge_ld_so_preload("/usr/lib/foo.so\n"),
            "/usr/lib/foo.so\n/setting/a7c_boot/a7c_preload.so\n",
        )
        self.assertEqual(
            bs.remove_from_ld_so_preload("/usr/lib/foo.so\n/setting/a7c_boot/a7c_preload.so\n"),
            "/usr/lib/foo.so\n",
        )
        self.assertIsNone(bs.remove_from_ld_so_preload("/setting/a7c_boot/a7c_preload.so\n"))

        with self.assertRaises(ValueError):
            bs.check_apply_gate(apply=True, confirm_persistent=False)
        with self.assertRaises(ValueError):
            bs.validate_boot_dest("/usr/lib/evil.so")
        with self.assertRaises(ValueError):
            bs.validate_boot_shell_command("dd if=/tmp_bt/x of=/dev/nflasha5")
        with self.assertRaises(ValueError):
            bs.validate_boot_shell_command("touch /setting/a7c_boot/.qemu_sd_test")

    def test_wbi_inspector_readonly(self) -> None:
        # Synthetic valid WBI1 header
        valid_hdr = struct.pack("<4s6I", b"WBI1", 656, 1, 0x00124D7C, 0x20060224, 512, 32293888).ljust(512, b"\0")
        rep = wbi.inspect_wbi_header(valid_hdr)
        self.assertEqual(rep["status"], "WBI_VALID")
        self.assertTrue(rep["wbi_valid"])
        self.assertEqual(rep["resume_vector"], "0x00124d7c")

        # Synthetic invalidated header
        rep0 = wbi.inspect_wbi_header(b"\0" * 512)
        self.assertEqual(rep0["status"], "WBI_INVALID_ERASED")
        self.assertFalse(rep0["wbi_valid"])

        dmesg_rep = wbi.analyze_warmboot_dmesg("[    0.041196] [LIRO]: liro resume\n")
        self.assertTrue(dmesg_rep["warmboot_detected"])

        if STOCK_WBI_PATH.is_file():
            real_rep = wbi.inspect_wbi_file(STOCK_WBI_PATH)
            self.assertEqual(real_rep["status"], "WBI_VALID")
            self.assertEqual(real_rep["file_bytes"], wbi.NFLASHA5_BYTES)

    def test_prepare_sd_and_exfat_builder(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            zvc = [TEST_CN3_PATH] if TEST_CN3_PATH.is_file() else []
            written = prep.build_sd_directory(td_p / "sd", with_zvc=zvc, with_a7c_off=True)
            self.assertIn("a7c_boot/core.bin", written)
            self.assertIn("mods/LookPicker.mod", written)
            self.assertIn("A7C_OFF", written)

            img_p = td_p / "sd.img"
            nbytes, sizes = prep.build_compact_exfat_image(img_p, with_zvc=zvc)
            self.assertEqual(nbytes, 512 * 1024)
            self.assertIn("a7c_boot/zvc_fl4.ko", sizes)
            self.assertIn("mods/MenuTouchFull.mod", sizes)

    def test_unicorn_a7c_preload_constructor(self) -> None:
        def run_preload(exe_path: str, uid: int, files: dict[str, bytes]) -> list[tuple]:
            emu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_ARM)
            _enable_vfp(emu)
            bias = 0x05000000
            ef, _ = _load_elf_segments(emu, PRELOAD_PATH, bias=bias)
            init_arr = ef.get_section_by_name(".init_array")
            self.assertIsNotNone(init_arr)
            ctor_addr = struct.unpack("<I", init_arr.data()[:4])[0]
            if ctor_addr < bias:
                ctor_addr += bias
            ef.stream.close()

            sentinel = 0x30000000
            sp = 0x20000000
            emu.mem_map(sentinel, 0x1000)
            emu.mem_map(sp - 0x4000, 0x8000)
            emu.mem_write(sentinel, b"\xFE\xE7" * 8)

            events: list[tuple] = []
            open_fds: dict[int, tuple[bytes, int]] = {}

            def alloc_fd() -> int:
                fd = 0
                while fd in open_fds:
                    fd += 1
                return fd

            fork_step = [0]

            def read_cstr(u: uc.Uc, p: int) -> str:
                return bytes(u.mem_read(p, 256)).split(b"\0", 1)[0].decode("utf-8", "replace")

            def on_intr(u: uc.Uc, intno: int, _ud) -> None:
                if intno != 2:
                    return
                r7 = u.reg_read(A.UC_ARM_REG_R7)
                r0, r1, r2 = u.reg_read(A.UC_ARM_REG_R0), u.reg_read(A.UC_ARM_REG_R1), u.reg_read(A.UC_ARM_REG_R2)
                if r7 == 85:  # readlink
                    b = exe_path.encode("ascii")
                    n = min(len(b), r2)
                    u.mem_write(r1, b[:n])
                    u.reg_write(A.UC_ARM_REG_R0, n)
                elif r7 == 199:  # getuid32
                    u.reg_write(A.UC_ARM_REG_R0, uid)
                elif r7 == 33:  # access
                    p = read_cstr(u, r0)
                    u.reg_write(A.UC_ARM_REG_R0, 0 if p in files else (-2) & 0xFFFFFFFF)
                elif r7 == 5:  # open
                    p = read_cstr(u, r0)
                    if p == "/dev/null":
                        fd = alloc_fd()
                        open_fds[fd] = (b"", 0)
                        u.reg_write(A.UC_ARM_REG_R0, fd)
                        return
                    if p in files:
                        fd = alloc_fd()
                        open_fds[fd] = (files[p], 0)
                        u.reg_write(A.UC_ARM_REG_R0, fd)
                    else:
                        u.reg_write(A.UC_ARM_REG_R0, (-2) & 0xFFFFFFFF)
                elif r7 == 3:  # read
                    data, pos = open_fds[r0]
                    chunk = data[pos : pos + r2]
                    open_fds[r0] = (data, pos + len(chunk))
                    u.mem_write(r1, chunk)
                    u.reg_write(A.UC_ARM_REG_R0, len(chunk))
                elif r7 == 63:  # dup2
                    u.reg_write(A.UC_ARM_REG_R0, r1)
                elif r7 == 6:  # close
                    open_fds.pop(r0, None)
                    u.reg_write(A.UC_ARM_REG_R0, 0)
                elif r7 == 2:  # fork -> simulate grandchild path cleanly
                    fork_step[0] += 1
                    events.append(("fork", fork_step[0]))
                    u.reg_write(A.UC_ARM_REG_R0, 0)
                elif r7 == 241:  # sched_setaffinity
                    mask0 = struct.unpack("<I", bytes(u.mem_read(r2, 4)))[0]
                    events.append(("setaffinity", r0, r1, mask0))
                    u.reg_write(A.UC_ARM_REG_R0, 0)
                elif r7 == 66:  # setsid
                    events.append(("setsid",))
                    u.reg_write(A.UC_ARM_REG_R0, 0)
                elif r7 == 11:  # execve
                    events.append(("execve", read_cstr(u, r0)))
                    u.emu_stop()
                elif r7 == 1:  # exit
                    events.append(("exit", r0))
                    u.emu_stop()
                else:
                    u.reg_write(A.UC_ARM_REG_R0, (-38) & 0xFFFFFFFF)

            emu.hook_add(uc.UC_HOOK_INTR, on_intr)
            emu.reg_write(A.UC_ARM_REG_SP, sp)
            emu.reg_write(A.UC_ARM_REG_LR, sentinel | 1)
            emu.emu_start(ctor_addr, sentinel, count=100000)
            return events

        base_files = {
            "/version.txt": b"39119_05.2021111501\n",
            bs.A7C_BOOTD_PATH if hasattr(bs, "A7C_BOOTD_PATH") else "/setting/a7c_boot/a7c_bootd.elf": b"\x7fELF",
        }
        self.assertEqual(run_preload("/usr/bin/other.elf", 0, base_files), [])
        self.assertEqual(run_preload("/usr/bin/im.elf", 1000, base_files), [])
        self.assertEqual(run_preload("/usr/bin/im.elf", 0, {**base_files, "/tmp/A7C_OFF": b""}), [])
        self.assertEqual(run_preload("/usr/bin/im.elf", 0, {**base_files, "/version.txt": b"WRONG\n"}), [])
        ev = run_preload("/usr/bin/im.elf", 0, base_files)
        self.assertEqual(
            ev,
            [
                ("fork", 1),
                ("setaffinity", 0, 16, 1),
                ("fork", 2),
                ("setsid",),
                ("execve", "/setting/a7c_boot/a7c_bootd.elf"),
            ],
        )

    def _run_bootd(
        self,
        *,
        version_txt: bytes = b"39119_05.2021111501\n",
        files: dict[str, bytes] | None = None,
        dirs: dict[str, dict[str, bytes]] | None = None,
        blk_devs: dict[str, dict[int, bytes]] | None = None,
        argv: list[str] | None = None,
        im_alive_after: bool = True,
        guard_check_rc: int = 0,
        guard_install_rc: int = 0,
        insmod_rc: int = 0,
        proc_modules: bytes = b"",
        mount_tmp_bt_after_reads: int = 0,
        uptime_121_after_reads: int = 0,
    ) -> tuple[int, dict]:
        emu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_ARM)
        _enable_vfp(emu)
        ef, entry = _load_elf_segments(emu, BOOTD_PATH, bias=0)
        ef.stream.close()

        sp = 0x20000000
        emu.mem_map(sp - 0x8000, 0x10000)
        argv = argv or ["a7c_bootd.elf", "--no-wait"]
        ptrs = []
        pos = sp + 0x100
        for a in argv:
            ab = a.encode("utf-8") + b"\0"
            emu.mem_write(pos, ab)
            ptrs.append(pos)
            pos += len(ab)
        sp_top = sp - (len(ptrs) + 2) * 4
        emu.mem_write(sp_top, struct.pack(f"<I{len(ptrs)}II", len(ptrs), *ptrs, 0))
        emu.reg_write(A.UC_ARM_REG_SP, sp_top)

        fs_files: dict[str, bytearray] = {
            "/version.txt": bytearray(version_txt),
            "/proc/self/mounts": bytearray(b"rootfs / rootfs rw 0 0\n/dev/nflasha7 / ext2 ro 0 0\nnone /tmp_bt tmpfs rw,sync,dirsync,noatime,size=1024k 0 0\n"),
            "/proc/uptime": bytearray(b"125.00 400.00\n"),
            "/proc/162/comm": bytearray(b"im.elf\n"),
            "/proc/162/status": bytearray(b"Name:\tim.elf\nState:\tS (sleeping)\nThreads:\t185\n"),
            "/proc/162/task/162/stat": bytearray(b"162 (im.elf) S 1 1 1 0 -1\n"),
            "/proc/162/maps": bytearray(b"045c7000-045ca000 r-xp /usr/lib/libtestcmd.so\n155e6000-15fff000 r-xp /usr/lib/viewUnified2.so\n"),
            "/proc/modules": bytearray(proc_modules),
        }
        if files:
            for k, v in files.items():
                fs_files[k] = bytearray(v)

        vfs_dirs = dict(dirs or {})
        vfs_dirs.setdefault("/proc/162/task", {"162": b""})
        blk = dict(blk_devs or {})
        state: dict = {
            "files": fs_files,
            "blk_writes": [],
            "exec_calls": [],
            "insmod_calls": [],
            "fsync_calls": [],
            "sync_calls": 0,
            "nanosleep_calls": 0,
            "mounts_reads": 0,
            "uptime_reads": 0,
            "affinity_calls": [],
            "mmap_allocs": {},
            "mmap_next": 0x10000000,
            "llseek_hi_seen": [],
            "exit_code": None,
        }
        open_fds: dict[int, dict] = {}
        next_fd = [10]
        child_wait = [0]

        def read_cstr(u: uc.Uc, p: int) -> str:
            return bytes(u.mem_read(p, 256)).split(b"\0", 1)[0].decode("utf-8", "replace")

        def on_intr(u: uc.Uc, intno: int, _ud) -> None:
            if intno != 2:
                return
            r7 = u.reg_read(A.UC_ARM_REG_R7)
            r0, r1, r2, r3 = (
                u.reg_read(A.UC_ARM_REG_R0),
                u.reg_read(A.UC_ARM_REG_R1),
                u.reg_read(A.UC_ARM_REG_R2),
                u.reg_read(A.UC_ARM_REG_R3),
            )
            if r7 == 1:
                state["exit_code"] = r0
                u.emu_stop()
            elif r7 == 33:  # access
                p = read_cstr(u, r0)
                u.reg_write(A.UC_ARM_REG_R0, 0 if (p in fs_files or p in vfs_dirs or p in blk) else (-2) & 0xFFFFFFFF)
            elif r7 == 39:  # mkdir
                p = read_cstr(u, r0)
                vfs_dirs.setdefault(p, {})
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif r7 == 10:  # unlink
                p = read_cstr(u, r0)
                fs_files.pop(p, None)
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif r7 == 5:  # open
                p = read_cstr(u, r0)
                if (r1 & 3) != 0 and p in blk:
                    state["blk_writes"].append((p, r1))
                    u.reg_write(A.UC_ARM_REG_R0, (-30) & 0xFFFFFFFF)
                    return
                if p == "/proc":
                    fd = next_fd[0]; next_fd[0] += 1
                    open_fds[fd] = {"kind": "dir", "entries": ["162"], "done": False}
                    u.reg_write(A.UC_ARM_REG_R0, fd)
                    return
                if p in vfs_dirs:
                    fd = next_fd[0]; next_fd[0] += 1
                    open_fds[fd] = {"kind": "dir", "entries": sorted(vfs_dirs[p].keys()), "done": False}
                    u.reg_write(A.UC_ARM_REG_R0, fd)
                    return
                if p in blk and (r1 & 3) == 0:
                    if (r1 & 0x20000) == 0:
                        u.reg_write(A.UC_ARM_REG_R0, (-75) & 0xFFFFFFFF)  # -EOVERFLOW without ARM O_LARGEFILE
                        return
                    fd = next_fd[0]; next_fd[0] += 1
                    open_fds[fd] = {"kind": "blk", "sectors": blk[p], "pos": 0}
                    u.reg_write(A.UC_ARM_REG_R0, fd)
                    return
                if (r1 & 0x40) and (r1 & 0x80) and p in fs_files:  # O_CREAT | O_EXCL
                    u.reg_write(A.UC_ARM_REG_R0, (-17) & 0xFFFFFFFF)
                    return
                if r1 & 0x40:  # O_CREAT
                    if (r1 & 0x200) or p not in fs_files:
                        fs_files[p] = bytearray()
                    fd = next_fd[0]; next_fd[0] += 1
                    open_fds[fd] = {"kind": "file", "path": p, "pos": 0}
                    u.reg_write(A.UC_ARM_REG_R0, fd)
                    return
                if p == "/proc/mounts":
                    if r1 & 0x8000:  # Linux /proc/mounts -> self/mounts symlink fails with -ELOOP under O_NOFOLLOW
                        u.reg_write(A.UC_ARM_REG_R0, (-40) & 0xFFFFFFFF)
                        return
                    p = "/proc/self/mounts"
                if p in fs_files:
                    if p == "/proc/self/mounts":
                        state["mounts_reads"] += 1
                        if state["mounts_reads"] <= mount_tmp_bt_after_reads:
                            fs_files["/proc/self/mounts"] = bytearray(b"rootfs / rootfs rw 0 0\n/dev/nflasha7 / ext2 ro 0 0\n")
                        else:
                            fs_files["/proc/self/mounts"] = bytearray(
                                b"rootfs / rootfs rw 0 0\n/dev/nflasha7 / ext2 ro 0 0\nnone /tmp_bt tmpfs rw,sync,dirsync,noatime,size=1024k 0 0\n"
                            )
                    elif p == "/proc/uptime":
                        state["uptime_reads"] += 1
                        if state["uptime_reads"] <= uptime_121_after_reads:
                            fs_files["/proc/uptime"] = bytearray(b"65.00 100.00\n")
                        else:
                            fs_files["/proc/uptime"] = bytearray(b"121.00 400.00\n")
                    fd = next_fd[0]; next_fd[0] += 1
                    open_fds[fd] = {"kind": "file", "path": p, "pos": 0}
                    u.reg_write(A.UC_ARM_REG_R0, fd)
                    return
                u.reg_write(A.UC_ARM_REG_R0, (-2) & 0xFFFFFFFF)
            elif r7 == 6:  # close
                open_fds.pop(r0, None)
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif r7 == 3:  # read
                f = open_fds[r0]
                if f["kind"] == "blk":
                    out = bytearray(r2)
                    p = f["pos"]
                    for off in range(0, r2, 512):
                        sec = f["sectors"].get((p + off) // 512, b"\0" * 512)
                        take = min(512, r2 - off)
                        out[off : off + take] = sec[:take]
                    f["pos"] += r2
                    u.mem_write(r1, bytes(out))
                    u.reg_write(A.UC_ARM_REG_R0, r2)
                else:
                    buf = fs_files[f["path"]]
                    chunk = bytes(buf[f["pos"] : f["pos"] + r2])
                    f["pos"] += len(chunk)
                    u.mem_write(r1, chunk)
                    u.reg_write(A.UC_ARM_REG_R0, len(chunk))
            elif r7 == 4:  # write
                f = open_fds[r0]
                data = bytes(u.mem_read(r1, r2))
                buf = fs_files[f["path"]]
                end = f["pos"] + len(data)
                if end > len(buf):
                    buf.extend(b"\0" * (end - len(buf)))
                buf[f["pos"] : end] = data
                f["pos"] = end
                u.reg_write(A.UC_ARM_REG_R0, len(data))
            elif r7 == 140:  # _llseek
                f = open_fds[r0]
                off64 = ((r1 & 0xFFFFFFFF) << 32) | (r2 & 0xFFFFFFFF)
                if r1 > 0:
                    state["llseek_hi_seen"].append(r1)
                f["pos"] = off64
                u.mem_write(r3, struct.pack("<Q", off64))
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif r7 == 217:  # getdents64
                f = open_fds[r0]
                if f["done"]:
                    u.reg_write(A.UC_ARM_REG_R0, 0)
                    return
                buf = bytearray()
                for ino, name in enumerate(f["entries"], 1):
                    nb = name.encode("utf-8") + b"\0"
                    reclen = (19 + len(nb) + 7) & ~7
                    ent = bytearray(reclen)
                    struct.pack_into("<QqHB", ent, 0, ino, ino, reclen, 8)
                    ent[19 : 19 + len(nb)] = nb
                    if len(buf) + len(ent) <= r2:
                        buf.extend(ent)
                f["done"] = True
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
                    u.mem_unmap(r0, state["mmap_allocs"].pop(r0))
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif r7 == 118:  # fsync
                if r0 in open_fds:
                    state["fsync_calls"].append(open_fds[r0]["path"])
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif r7 == 36:  # sync
                state["sync_calls"] += 1
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif r7 == 128:  # init_module(buf, len, args)
                state["insmod_calls"].append((r1, hashlib.sha256(bytes(u.mem_read(r0, r1))).hexdigest()))
                u.reg_write(A.UC_ARM_REG_R0, insmod_rc)
            elif r7 == 2:  # fork -> simulate parent returning pid 4242, tracking wait4 status
                child_wait[0] = 0
                u.reg_write(A.UC_ARM_REG_R0, 4242)
            elif r7 == 114:  # wait4
                rc = child_wait[0]
                u.mem_write(r1, struct.pack("<I", (rc & 0xFF) << 8))
                u.reg_write(A.UC_ARM_REG_R0, r0)
            elif r7 == 63:
                u.reg_write(A.UC_ARM_REG_R0, r1)
            elif r7 == 162:  # nanosleep
                state["nanosleep_calls"] += 1
                u.reg_write(A.UC_ARM_REG_R0, 0)
            elif r7 == 241:  # sched_setaffinity
                mask0 = struct.unpack("<I", bytes(u.mem_read(r2, 4)))[0]
                state["affinity_calls"].append((r0, r1, mask0))
                u.reg_write(A.UC_ARM_REG_R0, 0)
            else:
                u.reg_write(A.UC_ARM_REG_R0, (-38) & 0xFFFFFFFF)

            # Intercept fork before exec: override run_child_exec easily by hooking fork=0 then execve?
            # Even cleaner: let parent see pid=4242 wait4 with result driven directly on fork!

        # Actually let fork return 0 once, record execve, then fake child return via _exit?
        # No: inside single-CPU Unicorn a forked child is same address space. Better: fork returns 4242
        # AND we hook execve? No, if fork returns 4242 parent doesn't call execve; if fork returns 0,
        # child calls execve which replaces process (we'd have to return to parent).
        # Solution: hook bl to run_child_exec? Wait - we can inspect run_child_exec behavior via fork returning 0?
        # Even simpler: when fork returns 0, child calls dup2/execve -> in on_intr for execve we rewind PC
        # to parent wait4? Or even easier: look at wait4 status right after reading guard_cmd!
        # Let's make fork return 0, and on SYS_EXECVE record argv and write exit code? No: child calls exit(127)
        # if execve returns! Instead, on SYS_FORK: return 4242 AND set child_wait from next command?
        # Wait: at fork() time parent hasn't called execve yet, so wait4 happens inside run_child_exec.
        # Cleanest way in Unicorn without any guesswork: map a 1-word child flow where fork returns 0,
        # and on SYS_EXECVE record (prog, arg1, arg2) then jump straight to LR or simulate? No, child doesn't return
        # from run_child_exec; PARENT calls wait4!
        # So: patch `run_child_exec`? NO, we must execute real machine code!
        # Wait: in a real kernel fork+wait4 splits execution: parent runs `wait4`, child runs `dup2+execve`.
        # We can snapshot CPU regs at SYS_FORK: return 0 -> run child until SYS_EXECVE -> capture (prog, arg1, arg2),
        # restore parent regs with r0=4242 and child_wait=(rc<<8)! That executes 100% of real machine code!
        saved_ctx: list = []

        def on_intr_real_fork(u: uc.Uc, intno: int, _ud) -> None:
            if intno != 2:
                return
            r7 = u.reg_read(A.UC_ARM_REG_R7)
            if r7 == 2:  # fork: save parent context, return 0 first so child executes dup2+execve!
                ctx = u.context_save()
                saved_ctx.append((ctx, u.reg_read(A.UC_ARM_REG_PC)))
                u.reg_write(A.UC_ARM_REG_R0, 0)
                return
            if r7 == 11 and saved_ctx:  # execve inside child!
                r0 = u.reg_read(A.UC_ARM_REG_R0)
                r1 = u.reg_read(A.UC_ARM_REG_R1)
                prog = read_cstr(u, r0)
                args_list = []
                for idx in range(4):
                    aptr = struct.unpack("<I", bytes(u.mem_read(r1 + idx * 4, 4)))[0]
                    if aptr == 0:
                        break
                    args_list.append(read_cstr(u, aptr))
                state["exec_calls"].append((prog, args_list))
                if len(args_list) >= 2 and args_list[1] == "check":
                    rc = guard_check_rc
                else:
                    rc = guard_install_rc
                    if not im_alive_after:
                        fs_files["/proc/162/comm"] = bytearray(b"dead\n")
                child_wait[0] = rc
                ctx, pc = saved_ctx.pop()
                u.context_restore(ctx)
                u.reg_write(A.UC_ARM_REG_PC, pc)
                u.reg_write(A.UC_ARM_REG_R0, 4242)
                return
            on_intr(u, intno, _ud)

        emu.hook_add(uc.UC_HOOK_INTR, on_intr_real_fork)
        emu.emu_start(entry, 0, count=8000000)
        return state["exit_code"], state

    def test_unicorn_a7c_bootd_sony_exfat_layout(self) -> None:
        """A card formatted by the camera (Sony exFAT layout) must still
        deliver /mods to the body - this is the layout of the card of an
        ILCE-7C, and the reader used to lose every directory entry in it."""
        sd_payload = prep._load_verified_sd_payload()
        sd_sony = _build_sparse_exfat_64bit_boot(sd_payload, entry_set=_exfat_sony_entry_set)
        rc, st = self._run_bootd(blk_devs={"/dev/mmca1": sd_sony})
        self.assertEqual(rc, 0)
        log = bytes(st["files"]["/tmp_bt/mlv2/a7c_boot.log"]).decode()
        self.assertIn("STAGED_MOD LookPicker.mod", log)
        self.assertIn("STAGED_MOD MenuTouchFull.mod", log)
        self.assertIn("A7C_BOOT_OK mods=2", log)
        self.assertIn("/tmp_bt/mods/LookPicker.mod", st["files"])
        self.assertIn("/tmp_bt/mods/MenuTouchFull.mod", st["files"])
        self.assertEqual(len(st["files"]["/tmp_bt/mods/LookPicker.mod"]), 63044)
        self.assertEqual(len(st["files"]["/tmp_bt/mods/MenuTouchFull.mod"]), 5104)

    def test_unicorn_a7c_bootd_all_paths(self) -> None:
        sd_payload = prep._load_verified_sd_payload(
            with_zvc=[TEST_CN3_PATH] if TEST_CN3_PATH.is_file() else None
        )
        sd_fat32 = _build_sparse_fat32_boot(sd_payload)
        sd_exfat64 = _build_sparse_exfat_64bit_boot(sd_payload)

        # 1. Wrong version -> fail-closed exit 0, zero writes
        rc, st = self._run_bootd(version_txt=b"WRONG_VER\n", blk_devs={"/dev/mmca1": sd_fat32})
        self.assertEqual(rc, 0)
        self.assertEqual(st["exec_calls"], [])
        self.assertNotIn("/setting/a7c_boot/boot.guard", st["files"])

        # 2. No SD card -> silent skip, zero boot.guard, zero insmod, zero exec
        rc, st = self._run_bootd()
        self.assertEqual(rc, 0)
        self.assertIn("NO_SD_CARD", bytes(st["files"]["/tmp_bt/mlv2/a7c_boot.log"]).decode())
        self.assertNotIn("/setting/a7c_boot/boot.guard", st["files"])
        self.assertEqual(st["exec_calls"], [])
        self.assertEqual(st["insmod_calls"], [])

        # 3. SD with A7C_OFF -> immediate fuse trip
        sd_off_blk = _build_sparse_fat32_boot({**sd_payload, "A7C_OFF": b""})
        rc, st = self._run_bootd(blk_devs={"/dev/mmca1": sd_off_blk})
        self.assertEqual(rc, 0)
        self.assertIn("ABORT_SD_A7C_OFF", bytes(st["files"]["/tmp_bt/mlv2/a7c_boot.log"]).decode())
        self.assertNotIn("/setting/a7c_boot/boot.guard", st["files"])
        self.assertEqual(st["exec_calls"], [])

        # 4. Pre-tripped boot.guard (strikes=2) and corrupt boot.guard -> trip & skip
        g_raw = struct.pack("<3I", 0x47433741, 2, 1)
        g_tripped = g_raw + struct.pack("<I", zlib.crc32(g_raw) & 0xFFFFFFFF)
        rc, st = self._run_bootd(
            files={"/setting/a7c_boot/boot.guard": g_tripped},
            blk_devs={"/dev/mmca1": sd_fat32},
        )
        self.assertEqual(rc, 0)
        self.assertIn("TRIPPED_BOOT_GUARD", bytes(st["files"]["/tmp_bt/mlv2/a7c_boot.log"]).decode())
        self.assertEqual(st["exec_calls"], [])

        rc, st = self._run_bootd(
            files={"/setting/a7c_boot/boot.guard": b"BAD_GUARD_123456"},
            blk_devs={"/dev/mmca1": sd_fat32},
        )
        self.assertEqual(rc, 0)
        self.assertIn("TRIPPED_GUARD_CORRUPT", bytes(st["files"]["/tmp_bt/mlv2/a7c_boot.log"]).decode())
        self.assertEqual(st["exec_calls"], [])

        # 5. Valid MBR+FAT32 full cold boot -> guard armed then cleared (strikes=0, stage=2), zero SD writes
        rc, st = self._run_bootd(blk_devs={"/dev/mmca1": sd_fat32})
        self.assertEqual(rc, 0)
        log = bytes(st["files"]["/tmp_bt/mlv2/a7c_boot.log"]).decode()
        self.assertIn("GUARD_ARMED strike=1", log)
        self.assertIn("ZVC_INSMOD rc=0", log)
        self.assertIn("A7C_BOOT_OK mods=2", log)
        self.assertEqual(st["blk_writes"], [])
        self.assertEqual(st["mmap_allocs"], {})
        self.assertEqual(st["affinity_calls"], [(0, 16, 1)])
        self.assertEqual(len(st["insmod_calls"]), 1)
        self.assertEqual(
            st["exec_calls"],
            [
                ("/tmp_bt/mlv2/mlv2_guard", ["/tmp_bt/mlv2/mlv2_guard", "check", "/tmp_bt/mlv2/mlv2.req"]),
                ("/tmp_bt/mlv2/mlv2_guard", ["/tmp_bt/mlv2/mlv2_guard", "install", "/tmp_bt/mlv2/mlv2.req"]),
            ],
        )
        self.assertNotIn("/tmp_bt/mlv2/mlv2_guard", st["files"])
        self.assertNotIn("/tmp_bt/mlv2/mlv2.req", st["files"])
        self.assertIn("/tmp_bt/mlv2/core.bin", st["files"])
        self.assertIn("/tmp_bt/mlv2/sd-managed", st["files"])
        self.assertIn("/tmp_bt/mods/MenuTouchFull.mod", st["files"])
        self.assertIn("/tmp_bt/mods/LookPicker.mod", st["files"])
        mg, strikes, stage, gcrc = struct.unpack("<4I", bytes(st["files"]["/setting/a7c_boot/boot.guard"]))
        self.assertEqual((mg, strikes, stage), (0x47433741, 0, 2))
        self.assertGreaterEqual(st["sync_calls"], 2)

        # 6. Valid >4 GiB 64-bit exFAT raw block image -> exercises 64-bit _llseek + full boot
        rc, st = self._run_bootd(blk_devs={"/dev/mmca1": sd_exfat64})
        self.assertEqual(rc, 0)
        self.assertTrue(any(h >= 1 for h in st["llseek_hi_seen"]))
        self.assertIn("A7C_BOOT_OK mods=2", bytes(st["files"]["/tmp_bt/mlv2/a7c_boot.log"]).decode())

        # 7. Generated compact MBR+exFAT QEMU image round-trip via qemu-flush-cpu01 -> /tmp/qemu_sd.img
        with tempfile.TemporaryDirectory() as td:
            qimg = Path(td) / "a7c_sd_boot.img"
            prep.build_compact_exfat_image(qimg, with_zvc=[TEST_CN3_PATH] if TEST_CN3_PATH.is_file() else None)
            qsecs = {
                idx: qimg.read_bytes()[idx * 512 : (idx + 1) * 512]
                for idx in range(qimg.stat().st_size // 512)
            }
            rc, st = self._run_bootd(
                files={"/tmp_bt/mlv2/qemu-flush-cpu01": b"1"},
                blk_devs={"/tmp/qemu_sd.img": qsecs},
            )
            self.assertEqual(rc, 0)
            self.assertIn("A7C_BOOT_OK mods=2", bytes(st["files"]["/tmp_bt/mlv2/a7c_boot.log"]).decode())

        # 8. Two consecutive im.elf failures -> 3rd boot automatically trips TRIPPED_BOOT_GUARD
        rc1, st1 = self._run_bootd(blk_devs={"/dev/mmca1": sd_fat32}, im_alive_after=False)
        self.assertEqual(rc1, 1)
        g1 = bytes(st1["files"]["/setting/a7c_boot/boot.guard"])
        self.assertEqual(struct.unpack("<4I", g1)[1], 1)

        rc2, st2 = self._run_bootd(
            files={"/setting/a7c_boot/boot.guard": g1},
            blk_devs={"/dev/mmca1": sd_fat32},
            guard_install_rc=1,
        )
        self.assertEqual(rc2, 1)
        g2 = bytes(st2["files"]["/setting/a7c_boot/boot.guard"])
        self.assertEqual(struct.unpack("<4I", g2)[1], 2)

        rc3, st3 = self._run_bootd(
            files={"/setting/a7c_boot/boot.guard": g2},
            blk_devs={"/dev/mmca1": sd_fat32},
        )
        self.assertEqual(rc3, 0)
        self.assertIn("TRIPPED_BOOT_GUARD", bytes(st3["files"]["/tmp_bt/mlv2/a7c_boot.log"]).decode())
        self.assertEqual(st3["exec_calls"], [])

        # 9. Corrupt .mod alongside valid .mod -> corrupt skipped cleanly, valid still installed
        bad_payload = prep._load_verified_sd_payload(corrupt_mod=True)
        sd_bad_mod = _build_sparse_fat32_boot(bad_payload)
        rc, st = self._run_bootd(blk_devs={"/dev/mmca1": sd_bad_mod})
        self.assertEqual(rc, 0)
        log = bytes(st["files"]["/tmp_bt/mlv2/a7c_boot.log"]).decode()
        self.assertIn("SKIP_BAD_MOD LookPicker.mod", log)
        self.assertIn("A7C_BOOT_OK mods=1", log)
        self.assertNotIn("/tmp_bt/mods/LookPicker.mod", st["files"])
        self.assertIn("/tmp_bt/mods/MenuTouchFull.mod", st["files"])

        # 10. Delayed /tmp_bt tmpfs mount (no --no-wait): bootd waits until Bluetooth mounts /tmp_bt tmpfs
        rc, st = self._run_bootd(
            argv=["a7c_bootd.elf"],
            blk_devs={"/dev/mmca1": sd_fat32},
            mount_tmp_bt_after_reads=3,
        )
        self.assertEqual(rc, 0)
        self.assertGreaterEqual(st["mounts_reads"], 4)
        self.assertGreaterEqual(st["nanosleep_calls"], 3)
        self.assertIn("A7C_BOOT_OK mods=2", bytes(st["files"]["/tmp_bt/mlv2/a7c_boot.log"]).decode())
        self.assertEqual(struct.unpack("<4I", bytes(st["files"]["/setting/a7c_boot/boot.guard"]))[1], 0)

        # 11. Unmounted /tmp_bt with --no-wait -> fail-closed exit 0, zero .boot.lock, zero boot.guard
        rc, st = self._run_bootd(
            argv=["a7c_bootd.elf", "--no-wait"],
            blk_devs={"/dev/mmca1": sd_fat32},
            mount_tmp_bt_after_reads=99,
        )
        self.assertEqual(rc, 0)
        self.assertNotIn("/tmp_bt/mlv2/.boot.lock", st["files"])
        self.assertNotIn("/setting/a7c_boot/boot.guard", st["files"])
        self.assertEqual(st["exec_calls"], [])

        # 12. Persistent QEMU marker /setting/a7c_boot/.qemu_sd_test auto-enables /tmp/qemu_sd.img on cold boot
        rc, st = self._run_bootd(
            files={"/setting/a7c_boot/.qemu_sd_test": b""},
            blk_devs={"/tmp/qemu_sd.img": sd_fat32},
        )
        self.assertEqual(rc, 0)
        self.assertIn("/tmp_bt/mlv2/qemu-flush-cpu01", st["files"])
        self.assertIn("A7C_BOOT_OK mods=2", bytes(st["files"]["/tmp_bt/mlv2/a7c_boot.log"]).decode())

        # 13. Full cold-boot settle gate (no --no-wait): waits for uptime >= 120 and 5 stable 185-thread D==0 polls
        rc, st = self._run_bootd(
            argv=["a7c_bootd.elf"],
            files={"/setting/a7c_boot/.qemu_sd_test": b""},
            blk_devs={"/tmp/qemu_sd.img": sd_fat32},
            uptime_121_after_reads=2,
        )
        self.assertEqual(rc, 0)
        log13 = bytes(st["files"]["/tmp_bt/mlv2/a7c_boot.log"]).decode()
        self.assertIn("IM_SETTLED threads=185 uptime=121", log13)
        self.assertIn("A7C_BOOT_OK mods=2", log13)
        self.assertEqual(struct.unpack("<4I", bytes(st["files"]["/setting/a7c_boot/boot.guard"]))[1], 0)


if __name__ == "__main__":
    unittest.main()
