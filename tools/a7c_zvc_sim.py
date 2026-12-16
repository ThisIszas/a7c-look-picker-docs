# -*- coding: utf-8 -*-
"""Host-side simulator of the alpha7C ZVC colour pipeline (4 stages).

Documented cascade (docs/COLOR_OPTIMIZATION.md):
   3x3 colour matrix -> 96 point gamma -> 8 chroma coefs -> 5x9x9 YCbCr residual grid
"""
import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("pack", str(REPO / "tools" / "a7c_pack_lut_bundle.py"))
P = importlib.util.module_from_spec(spec)
spec.loader.exec_module(P)

STOCK = list(P.STOCK_GAMMA96)


def s7(v):
    v &= 0x7F
    return v - 128 if v > 63 else v


def unpack_grid(grid):
    """405 words -> 5x9x9 nested cells of (d0, d1, d2) as stored."""
    cells = []
    k = 0
    for _y in range(5):
        rows = []
        for _cb in range(9):
            row = []
            for _cr in range(9):
                w = grid[k]
                k += 1
                row.append((s7(w & 0x7F), s7((w >> 8) & 0x7F), s7((w >> 16) & 0x7F)))
            rows.append(row)
        cells.append(rows)
    return cells


def gamma_curve(g96, y):
    """96 point curve, uniform input axis 0..1023."""
    x = max(0.0, min(1.0, y)) * 95.0
    i = min(int(x), 94)
    f = x - i
    return (g96[i] + (g96[i + 1] - g96[i]) * f) / 1023.0


def apply_recipe(rec, rgb, grid_mode="out", gamma_mode="luma",
                 grid_scale=(64.0, 127.0, 127.0), grid_perm=(0, 1, 2)):
    m = rec["matrix"]
    r, g, b = rgb
    pr = (m[0] * r + m[1] * g + m[2] * b) / 1024.0
    pg = (m[3] * r + m[4] * g + m[5] * b) / 1024.0
    pb = (m[6] * r + m[7] * g + m[8] * b) / 1024.0
    pr = max(0.0, min(1.0, pr))
    pg = max(0.0, min(1.0, pg))
    pb = max(0.0, min(1.0, pb))
    g96 = rec["gamma96"]
    if gamma_mode == "luma":
        y, cb, cr = P._srgb_to_ycbcr(pr, pg, pb)
        y = gamma_curve(g96, y)
        pr, pg, pb = P._ycbcr_to_srgb(y, cb, cr)
    else:
        pr = gamma_curve(g96, pr)
        pg = gamma_curve(g96, pg)
        pb = gamma_curve(g96, pb)
    if grid_mode == "none":
        return pr, pg, pb
    if grid_mode == "in":
        gy, gcb, gcr = P._srgb_to_ycbcr(*rgb)
    else:
        gy, gcb, gcr = P._srgb_to_ycbcr(pr, pg, pb)
    cells = unpack_grid(rec["grid405"])
    yf = max(0.0, min(4.0, gy * 4.0))
    y0 = min(int(yf), 3)
    ty = yf - y0
    cbf = max(0.0, min(8.0, (gcb + 0.4) / 0.1))
    cb0 = min(int(cbf), 7)
    tcb = cbf - cb0
    crf = max(0.0, min(8.0, (gcr + 0.4) / 0.1))
    cr0 = min(int(crf), 7)
    tcr = crf - cr0
    d = [0.0, 0.0, 0.0]
    for iy in (0, 1):
        wy = (1 - ty) if iy == 0 else ty
        for icb in (0, 1):
            wcb = (1 - tcb) if icb == 0 else tcb
            for icr in (0, 1):
                wcr = (1 - tcr) if icr == 0 else tcr
                cell = cells[y0 + iy][cb0 + icb][cr0 + icr]
                ww = wy * wcb * wcr
                for k in range(3):
                    d[k] += cell[grid_perm[k]] * ww
    y, cb, cr = P._srgb_to_ycbcr(pr, pg, pb)
    y += d[0] / grid_scale[0]
    cb += d[1] / grid_scale[1]
    cr += d[2] / grid_scale[2]
    return P._ycbcr_to_srgb(y, cb, cr)
