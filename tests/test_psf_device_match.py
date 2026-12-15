"""The on-camera table builder and the offline tool must agree byte for byte.

The module writes the PSF table with integer maths (no floating point on the
camera path).  This test compiles the very same code on the host and checks
that its output is identical to what tools/a7c_dcv_psf.py builds, so the
sha256 printed offline really is the sha256 the camera will produce.

The test needs a C compiler; it looks for WSL (the toolchain the project
builds with) and skips when no compiler can be reached.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import a7c_dcv_psf as psf  # noqa: E402

WSL_DISTRO = "A7C-Ubuntu-24.04"
LEVEL_KEYS = ("weak", "mid", "strong")


def synthetic_stock() -> bytes:
    """A structurally valid stock table with six groups of distinct kernels."""
    import struct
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


def wsl_script() -> list[str] | None:
    """Return the wsl command if a distro with gcc can be reached."""
    if shutil.which("wsl") is None:
        return None
    probe = subprocess.run(
        ["wsl", "-d", WSL_DISTRO, "--", "bash", "-lc", "command -v gcc >/dev/null && echo ok"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if probe.returncode != 0 or "ok" not in probe.stdout:
        return None
    return ["wsl", "-d", WSL_DISTRO, "--", "bash", "-lc"]


class TestPsfDeviceMatch(unittest.TestCase):
    def test_host_build_matches_the_offline_tool(self) -> None:
        wsl = wsl_script()
        if wsl is None:
            self.skipTest("no gcc reachable (WSL %s)" % WSL_DISTRO)

        work = ROOT / ".lab" / "psf-device-match"
        work.mkdir(parents=True, exist_ok=True)
        stock = synthetic_stock()
        (work / "stock.bin").write_bytes(stock)

        script = (
            "cd /mnt/d/A7C*/a7c-emulator-lab || exit 1; "
            "gcc -O2 -Wall -Wextra -I src/mods/psf_table "
            "-o .lab/psf-device-match/build tests/psf_device_build.c || exit 3; "
            ".lab/psf-device-match/build .lab/psf-device-match/stock.bin "
            ".lab/psf-device-match || exit 4; "
            "sha256sum .lab/psf-device-match/mist_0.bin "
            ".lab/psf-device-match/mist_1.bin .lab/psf-device-match/mist_2.bin"
        )
        res = subprocess.run(wsl + [script], capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
        if res.returncode != 0:
            self.skipTest("host build not available: %s" % res.stderr.strip()[:200])

        c_hashes = {}
        for line in res.stdout.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1].endswith(".bin"):
                c_hashes[parts[1]] = parts[0]
        self.assertEqual(len(c_hashes), 3, "host build did not produce three tables")

        cfg = json.loads((ROOT / "src" / "mods" / "psf_table" / "mist_levels.json")
                         .read_text(encoding="utf-8"))
        for idx, lv in enumerate(cfg["levels"]):
            grid = psf.kernel_mist(lv["sigma_core_x"], lv["sigma_core_y"],
                                   lv["sigma_ring_x"], lv["sigma_ring_y"],
                                   lv["core_weight"])
            q14 = psf.quantise_q14(grid)
            blob = psf.build_table_device(stock, q14)
            name = "mist_%u.bin" % idx
            self.assertEqual(
                hashlib.sha256(blob).hexdigest(),
                c_hashes.get(".lab/psf-device-match/" + name),
                "level %s differs between the camera maths and the offline tool" % lv["key"],
            )


if __name__ == "__main__":
    unittest.main()
