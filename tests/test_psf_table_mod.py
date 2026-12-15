"""The packed PsfTable.mod must carry the SMNU submenu the core opens.

The Mods page reads the module name and the submenu straight out of the
packed file, so a mistake here is invisible in the build and only shows up
on the camera.  This test parses the packed module the same way the core
does (src/mlv2/core.c, submenu_parse).
"""
from __future__ import annotations

import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD = ROOT / ".lab" / "builds" / "psf-a7c" / "PsfTable.mod"

SMOD_MAGIC = 0x444F4D53
SUBMENU_MAGIC = 0x554E4D53
FLAG_AUTO_ON = 8
FLAG_SUBMENU = 32


def fnv1a(data: bytes) -> int:
    h = 0x811C9DC5
    for b in data:
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


class TestPackedPsfModule(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not MOD.exists():
            raise unittest.SkipTest("PsfTable.mod has not been built: %s" % MOD)
        cls.blob = MOD.read_bytes()

    def test_header_is_a_v2_module_named_黑柔(self) -> None:
        magic, version, flags = struct.unpack_from("<III", self.blob, 0)
        name = self.blob[12:44].split(b"\0")[0].decode("utf-8")
        self.assertEqual(magic, SMOD_MAGIC)
        self.assertEqual(version, 2)
        self.assertEqual(name, "黑柔")
        self.assertTrue(flags & FLAG_AUTO_ON)
        self.assertTrue(flags & FLAG_SUBMENU)

    def test_submenu_carries_the_three_levels(self) -> None:
        _magic, _version, _flags = struct.unpack_from("<III", self.blob, 0)
        code_size, _fnv, bss_size, _on, _off, hooks = struct.unpack_from("<6I", self.blob, 44)
        off = 68 + hooks * 40 + code_size
        magic, item_count, bss_cfg_off, _reserved, cfg_call_off = struct.unpack_from(
            "<IBBHI", self.blob, off)
        self.assertEqual(magic, SUBMENU_MAGIC)
        self.assertEqual(item_count, 1)
        self.assertLessEqual(bss_cfg_off + item_count, bss_size)
        self.assertTrue(cfg_call_off & 1, "the cfg callback has to be a Thumb entry")

        opt_count, default_val, label = struct.unpack_from("<BB2x24s", self.blob, off + 12)
        opts = self.blob[off + 12 + 28:off + 12 + 28 + 18 * 6]
        names = [opts[k * 18:(k + 1) * 18].split(b"\0")[0].decode("utf-8")
                 for k in range(opt_count)]
        self.assertEqual(label.split(b"\0")[0].decode("utf-8"), "柔光")
        self.assertEqual(names, ["弱", "中", "高"])
        self.assertEqual(default_val, 1)

    def test_submenu_checksum_matches(self) -> None:
        _magic, _version, _flags = struct.unpack_from("<III", self.blob, 0)
        code_size, _fnv, _bss, _on, _off, hooks = struct.unpack_from("<6I", self.blob, 44)
        off = 68 + hooks * 40 + code_size
        item_count = self.blob[off + 4]
        end = off + 12 + item_count * 136
        stored = struct.unpack_from("<I", self.blob, end)[0]
        self.assertEqual(stored, fnv1a(self.blob[off:end]))


if __name__ == "__main__":
    unittest.main()
