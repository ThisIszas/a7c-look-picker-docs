"""Offline unit tests for tools/a7c_dcv_psf.py (ILCE-7C FW 2.00 DCV PSF table tool)."""
from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import a7c_dcv_psf as psf  # noqa: E402

DUMP = ROOT / ".lab" / "dumps" / "a7c-fw200-shell" / "partitions" / "nflasha.raw"
NFLASH15_OFFSET = 763363328


def make_stock_table() -> bytes:
    """A structurally valid table with six groups of distinct kernels."""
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


class TestPsfTable(unittest.TestCase):
    def test_stock_table_round_trips(self) -> None:
        blob = make_stock_table()
        info = psf.parse_table(blob)
        self.assertEqual(info["size"], 57848)
        self.assertEqual(len(info["slots"]), 360)
        self.assertEqual(info["slots"][0][psf.KERNEL_CENTER_INDEX], 1552)
        self.assertEqual(info["slots"][300][psf.KERNEL_CENTER_INDEX], 1552 * 6)

    def test_bad_size_fails_closed(self) -> None:
        with self.assertRaises(psf.TableError):
            psf.parse_table(make_stock_table()[:-2])

    def test_bad_header_fails_closed(self) -> None:
        blob = bytearray(make_stock_table())
        struct.pack_into("<I", blob, psf.HDR_FILE_SIZE, 1234)
        with self.assertRaises(psf.TableError):
            psf.parse_table(bytes(blob))

    def test_grid_invariant_is_checked(self) -> None:
        blob = bytearray(make_stock_table())
        struct.pack_into("<H", blob, psf.HDR_GRID_W, 9)
        with self.assertRaises(psf.TableError):
            psf.parse_table(bytes(blob))

    def test_kernel_models(self) -> None:
        lp = psf.kernel_lowpass(1.2, 1.2)
        self.assertAlmostEqual(lp[psf.KERNEL_CENTER_ROW][psf.KERNEL_CENTER_COL], 1.0)
        self.assertAlmostEqual(lp[psf.KERNEL_CENTER_ROW][psf.KERNEL_CENTER_COL - 1],
                               lp[psf.KERNEL_CENTER_ROW][psf.KERNEL_CENTER_COL + 1])
        self.assertLess(lp[0][0], lp[psf.KERNEL_CENTER_ROW][psf.KERNEL_CENTER_COL])

        ring = psf.kernel_ring(1.1, 2.8, 1.6)
        self.assertLess(ring[psf.KERNEL_CENTER_ROW][psf.KERNEL_CENTER_COL], 0.0)
        self.assertGreater(max(max(r) for r in ring), 0.0)

        with self.assertRaises(psf.TableError):
            psf.kernel_ring(2.8, 1.1, 1.6)
        with self.assertRaises(psf.TableError):
            psf.kernel_ring(1.1, 2.8, 0.9)
        with self.assertRaises(psf.TableError):
            psf.kernel_lowpass(0.0, 1.0)

    def test_blend_keeps_the_six_group_structure(self) -> None:
        stock = make_stock_table()
        target = psf.normalise_centre(psf.kernel_lowpass(1.2, 1.2))
        blob = psf.build_table(stock, "blend", ("lowpass", target), 20)
        info = psf.parse_table(blob)
        centres = [info["slots"][i * 60][psf.KERNEL_CENTER_INDEX] for i in range(6)]
        self.assertEqual(centres, [1552 * (i + 1) for i in range(6)])
        # every slot moved, none of them collapsed onto a single common pattern
        self.assertEqual(len({s for s in info["slots"]}), 6)
        self.assertNotEqual(info["slots"][0], psf.parse_table(stock)["slots"][0])

    def test_native_mode_is_a_no_op(self) -> None:
        stock = make_stock_table()
        target = psf.kernel_lowpass(1.2, 1.2)
        self.assertEqual(psf.build_table(stock, "native", ("lowpass", target), 50), stock)
        report = psf.verify_table(stock, stock, "native", 0, target)
        self.assertEqual(report["changed_slots"], 0)

    def test_uniform_mode_flattens_the_groups(self) -> None:
        stock = make_stock_table()
        target = psf.normalise_centre(psf.kernel_lowpass(1.2, 1.2))
        blob = psf.build_table(stock, "uniform", ("lowpass", target), 100)
        info = psf.parse_table(blob)
        self.assertEqual(len({s for s in info["slots"]}), 1)

    def test_sharp_model_boosts_the_stock_negative_taps(self) -> None:
        stock = make_stock_table()
        grid = psf.slot_to_grid(psf.parse_table(stock)["slots"][0])
        boosted = psf.boost_negative(grid, 1.5)
        self.assertLess(boosted[psf.KERNEL_CENTER_ROW][psf.KERNEL_CENTER_COL - 1],
                        grid[psf.KERNEL_CENTER_ROW][psf.KERNEL_CENTER_COL - 1])
        self.assertEqual(boosted[psf.KERNEL_CENTER_ROW][psf.KERNEL_CENTER_COL],
                         grid[psf.KERNEL_CENTER_ROW][psf.KERNEL_CENTER_COL])

    def test_verify_rejects_a_table_that_did_not_change(self) -> None:
        stock = make_stock_table()
        target = psf.normalise_centre(psf.kernel_lowpass(1.2, 1.2))
        with self.assertRaises(psf.TableError):
            psf.verify_table(stock, stock, "blend", 20, target)

    def test_verify_rejects_a_foreign_header(self) -> None:
        stock = make_stock_table()
        target = psf.normalise_centre(psf.kernel_lowpass(1.2, 1.2))
        blob = bytearray(psf.build_table(stock, "blend", ("lowpass", target), 20))
        blob[0] ^= 0xFF
        with self.assertRaises(psf.TableError):
            psf.verify_table(stock, bytes(blob), "blend", 20, target)

    def test_cli_build_and_verify_round_trip(self) -> None:
        stock = make_stock_table()
        target = psf.normalise_centre(psf.kernel_lowpass(1.2, 1.2))
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            sp = tmp / "stock.bin"
            tp = tmp / "mist.bin"
            sp.write_bytes(stock)
            rc = psf.main(["build", "--stock", str(sp), "--out", str(tp),
                           "--mode", "blend", "--kernel", "ring", "--strength", "14"])
            self.assertEqual(rc, 0)
            rc = psf.main(["verify", "--stock", str(sp), "--table", str(tp),
                           "--mode", "blend", "--kernel", "ring", "--strength", "14"])
            self.assertEqual(rc, 0)
            self.assertEqual(tp.stat().st_size, 57848)

    def test_cli_reports_a_bad_table(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            bad = tmp / "bad.bin"
            bad.write_bytes(b"\x00" * 1024)
            self.assertEqual(psf.main(["inspect", str(bad)]), 1)


@unittest.skipUnless(DUMP.is_file(), "local flash dump not present")
class TestPsfFromCameraDump(unittest.TestCase):
    def test_extract_and_inspect_the_stock_table(self) -> None:
        blob = psf.extract_from_ext2(DUMP, NFLASH15_OFFSET,
                                     ["sabin", "dcv_psf_table_still.bin"])
        self.assertEqual(len(blob), 57848)
        info = psf.parse_table(blob)
        self.assertEqual(len(info["slots"]), 360)
        centres = sorted({s[psf.KERNEL_CENTER_INDEX] for s in info["slots"]})
        self.assertEqual(centres, [1552, 2644, 3228, 4000, 5700, 7488])
        # the six groups are blocks of 60 slots
        for gi in range(6):
            block = info["slots"][gi * 60:(gi + 1) * 60]
            self.assertEqual(len({s for s in block}), 1)

    def test_stock_kernel_is_a_deconvolution_kernel(self) -> None:
        blob = psf.extract_from_ext2(DUMP, NFLASH15_OFFSET,
                                     ["sabin", "dcv_psf_table_still.bin"])
        info = psf.parse_table(blob)
        grid = psf.slot_to_grid(info["slots"][0])
        centre = grid[psf.KERNEL_CENTER_ROW][psf.KERNEL_CENTER_COL]
        self.assertGreater(centre, 0)
        self.assertLess(grid[psf.KERNEL_CENTER_ROW][psf.KERNEL_CENTER_COL - 1], 0)


if __name__ == "__main__":
    unittest.main()
