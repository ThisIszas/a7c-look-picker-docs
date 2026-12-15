"""Offline unit tests for the 黑柔 (mist) level model and the level tables."""
from __future__ import annotations

import json
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import a7c_dcv_psf as psf  # noqa: E402

CONFIG = ROOT / "src" / "mods" / "psf_table" / "mist_levels.json"


def load_config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def effective_sigma(kernel: list) -> tuple:
    """The blur a kernel is worth, in pixels, per axis."""
    total = sum(sum(row) for row in kernel)
    norm = [[v / total for v in row] for row in kernel]
    sx = sy = 0.0
    for r in range(psf.KERNEL_ROWS):
        for c in range(psf.KERNEL_COLS):
            dx = c - psf.KERNEL_CENTER_COL
            dy = r - psf.KERNEL_CENTER_ROW
            sx += norm[r][c] * dx * dx
            sy += norm[r][c] * dy * dy
    return sx ** 0.5, sy ** 0.5


def synthetic_stock() -> bytes:
    header = bytearray(psf.HEADER_BYTES)
    header[0:6] = b"IMX157"
    struct.pack_into("<I", header, psf.HDR_FILE_SIZE, psf.TOTAL_BYTES)
    struct.pack_into("<H", header, psf.HDR_GRID_W, psf.KERNEL_COLS)
    struct.pack_into("<H", header, psf.HDR_GRID_H, psf.KERNEL_ROWS)
    struct.pack_into("<H", header, psf.HDR_BODY_CHUNK, psf.HDR_BODY_CHUNK_VALUE)
    struct.pack_into("<I", header, psf.HDR_SIZE, psf.HEADER_BYTES)
    slots = []
    for gi in range(6):
        centre = 1552 * (gi + 1)
        grid = [[0] * psf.KERNEL_COLS for _ in range(psf.KERNEL_ROWS)]
        grid[psf.KERNEL_CENTER_ROW][psf.KERNEL_CENTER_COL] = centre
        grid[psf.KERNEL_CENTER_ROW][psf.KERNEL_CENTER_COL - 1] = -centre // 4
        grid[psf.KERNEL_CENTER_ROW][psf.KERNEL_CENTER_COL + 1] = -centre // 4
        slot = psf.grid_to_slot(grid)
        slots.extend([slot] * 60)
    body = struct.pack("<%dh" % (psf.NUM_SLOTS * psf.SLOT_WORDS),
                        *[w for s in slots for w in s])
    return bytes(header) + body


class TestMistKernel(unittest.TestCase):
    def test_mist_kernel_is_all_positive_and_centred(self) -> None:
        grid = psf.kernel_mist(1.05, 0.90, 2.70, 1.85, 0.45)
        self.assertAlmostEqual(grid[psf.KERNEL_CENTER_ROW][psf.KERNEL_CENTER_COL], 1.0)
        for row in grid:
            for v in row:
                self.assertGreater(v, 0.0, "a mist kernel must not have negative taps")
        for r in range(psf.KERNEL_ROWS):
            for c in range(psf.KERNEL_COLS):
                self.assertAlmostEqual(grid[r][c], grid[r][psf.KERNEL_COLS - 1 - c], places=12)

    def test_mist_kernel_rejects_a_bad_core_weight(self) -> None:
        for w in (0.0, 1.0, -0.2, 1.4):
            with self.assertRaises(psf.TableError):
                psf.kernel_mist(1.0, 1.0, 2.0, 2.0, w)

    def test_q14_centre_is_exactly_one_point(self) -> None:
        # 32768 does not fit in an int16, so the kernel travels as Q14.
        grid = psf.kernel_mist(1.05, 0.90, 2.70, 1.85, 0.45)
        q14 = psf.quantise_q14(grid)
        self.assertEqual(q14[psf.KERNEL_CENTER_INDEX], psf.PSF_Q14_ONE)
        self.assertTrue(all(-32768 <= v <= 32767 for v in q14))

    def test_device_build_keeps_the_six_group_gains(self) -> None:
        stock = synthetic_stock()
        q14 = psf.quantise_q14(psf.kernel_mist(1.05, 0.90, 2.70, 1.85, 0.45))
        info = psf.parse_table(psf.build_table_device(stock, q14))
        for gi in range(6):
            centre = info["slots"][gi * 60][psf.KERNEL_CENTER_INDEX]
            self.assertEqual(centre, 1552 * (gi + 1), "group %d lost its own gain" % gi)

    def test_device_build_is_all_positive(self) -> None:
        stock = synthetic_stock()
        q14 = psf.quantise_q14(psf.kernel_mist(1.05, 0.90, 2.70, 1.85, 0.45))
        info = psf.parse_table(psf.build_table_device(stock, q14))
        for slot in info["slots"]:
            for v in slot[:psf.KERNEL_ROWS * psf.KERNEL_COLS]:
                self.assertGreater(v, 0)

    def test_device_build_is_deterministic(self) -> None:
        stock = synthetic_stock()
        q14 = psf.quantise_q14(psf.kernel_mist(1.05, 0.90, 2.70, 1.85, 0.45))
        self.assertEqual(psf.build_table_device(stock, q14),
                         psf.build_table_device(stock, q14))

    def test_levels_are_ordered_from_weak_to_strong(self) -> None:
        cfg = load_config()
        sigmas = []
        for lv in cfg["levels"]:
            grid = psf.kernel_mist(lv["sigma_core_x"], lv["sigma_core_y"],
                                   lv["sigma_ring_x"], lv["sigma_ring_y"],
                                   lv["core_weight"])
            sigmas.append(effective_sigma(grid))
        self.assertEqual(len(sigmas), 3)
        for i in range(1, len(sigmas)):
            self.assertGreater(sigmas[i][0], sigmas[i - 1][0],
                               "level %d must be softer than level %d" % (i, i - 1))
            self.assertGreater(sigmas[i][1], sigmas[i - 1][1])

    def test_the_widest_skirt_belongs_to_the_strongest_level(self) -> None:
        cfg = load_config()
        rings = [lv["sigma_ring_x"] for lv in cfg["levels"]]
        self.assertEqual(rings, sorted(rings))
        self.assertGreater(rings[-1], rings[0] * 1.8,
                           "the strong level must have a clearly wider skirt")

    def test_labels_are_the_three_menu_options(self) -> None:
        cfg = load_config()
        self.assertEqual([lv["label"] for lv in cfg["levels"]], ["弱", "中", "高"])
        self.assertEqual(cfg["default_level"], 1)


if __name__ == "__main__":
    unittest.main()
