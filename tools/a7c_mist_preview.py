#!/usr/bin/env python3
"""Preview the three 黑柔 (mist) levels on a real photo, offline.

The camera applies the PSF table to the raw frame; this preview applies the
same kernel to a finished JPEG instead.  That is not the same pipeline, but
it shows the shape of the effect - how soft the frame gets and how much halo
the wide skirt adds - and it lets the three levels be compared and tuned
before a camera test.

The kernel that is simulated is exactly the one the module puts into the
table: the target kernel scaled to the stock slot gain and normalised by its
own sum, which is how the alpha7C was measured to treat a slot.

Usage:
    python3 tools/a7c_mist_preview.py --photo .lab/photos/DSC09041.JPG \
        --out .lab/photos/mist51_levels.png
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import sys
from operator import add, mul
from itertools import repeat

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import a7c_dcv_psf as psf  # noqa: E402

DEFAULT_PHOTO = ROOT / ".lab" / "photos" / "DSC09041.JPG"
# The bottles and the tissue box: printed text and hard edges show the
# softening far better than a flat wall.
DEFAULT_CROP = (1900, 520, 900, 700)
CJK_FONT = pathlib.Path("C:/Windows/Fonts/msyh.ttc")


def load_levels(cfg_path: pathlib.Path) -> list:
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    out = []
    for lv in cfg["levels"]:
        grid = psf.kernel_mist(lv["sigma_core_x"], lv["sigma_core_y"],
                               lv["sigma_ring_x"], lv["sigma_ring_y"],
                               lv["core_weight"])
        q14 = psf.quantise_q14(grid)
        total = sum(q14)
        kernel = [[q14[r * psf.KERNEL_COLS + c] / total for c in range(psf.KERNEL_COLS)]
                  for r in range(psf.KERNEL_ROWS)]
        out.append({"key": lv["key"], "label": lv["label"], "kernel": kernel})
    return out


def _shift(row, dx):
    if dx == 0:
        return row
    if dx > 0:
        return [0] * dx + row[:-dx]
    return row[-dx:] + [0] * (-dx)


def convolve(gray: bytes, w: int, h: int, kernel) -> bytes:
    """Convolve with a 7x11 kernel.  Integer maths on Q10 taps: fast enough
    in pure Python and free of floating point drift."""
    rows = [list(gray[y * w:(y + 1) * w]) for y in range(h)]
    scale = 1024
    taps_h = []
    taps_v = []
    for r in range(psf.KERNEL_ROWS):
        for c in range(psf.KERNEL_COLS):
            k = kernel[r][c]
            if abs(k) < 1e-9:
                continue
            q = int(round(k * scale))
            if q == 0:
                continue
            taps_h.append((c - psf.KERNEL_CENTER_COL, q))
            taps_v.append((r - psf.KERNEL_CENTER_ROW, q))

    # The mist kernel is a sum of two separable Gaussians, so it is not a
    # single separable kernel: accumulate it kernel row by kernel row.
    out_rows = [[0] * w for _ in range(h)]
    for r in range(psf.KERNEL_ROWS):
        dy = r - psf.KERNEL_CENTER_ROW
        rowtaps = [(c - psf.KERNEL_CENTER_COL, int(round(kernel[r][c] * scale)))
                   for c in range(psf.KERNEL_COLS) if abs(kernel[r][c]) > 1e-9]
        if not rowtaps:
            continue
        for y in range(h):
            sy = y + dy
            if sy < 0 or sy >= h:
                continue
            src = rows[sy]
            acc = out_rows[y]
            for dx, q in rowtaps:
                acc = list(map(add, acc, map(mul, _shift(src, dx), repeat(q))))
            out_rows[y] = acc

    res = bytearray(w * h)
    for y, row in enumerate(out_rows):
        base = y * w
        for x, v in enumerate(row):
            val = v >> 10
            res[base + x] = 0 if val < 0 else (255 if val > 255 else val)
    return bytes(res)


def metrics(gray: bytes, w: int, h: int) -> dict:
    """Edge energy, fine detail and halo lift of one frame.

    edge_energy is the mean of the squared gradient squared (the same idea as
    the lapvar of the 2026-12-15 camera test); detail is the mean absolute
    highpass against the four neighbours; halo_lift is how much brighter the
    pixels around the brightest 0.5% are than the frame average - that is the
    glow the wide skirt of the mist kernel adds.
    """
    px = list(gray)
    n = w * h
    edge = 0.0
    hp = 0.0
    over = 0
    for y in range(1, h - 1):
        row = y * w
        for i in range(row + 1, row + w - 1):
            gx = px[i + 1] - px[i - 1]
            gy = px[i + w] - px[i - w]
            e = gx * gx + gy * gy
            edge += e * e
            hp += abs(px[i] - (px[i - 1] + px[i + 1] + px[i - w] + px[i + w]) // 4)
            if e > 16:
                over += 1
    thr = sorted(px)[int(n * 0.995)]
    mask = {i for i, v in enumerate(px) if v >= thr}
    ring_sum = 0
    ring_n = 0
    for i in mask:
        for dy in range(-3, 4):
            for dx in range(-3, 4):
                if dx == 0 and dy == 0:
                    continue
                j = i + dy * w + dx
                if 0 <= j < n and j not in mask:
                    ring_sum += px[j]
                    ring_n += 1
    bg = sum(px) / n
    return {
        "edge_energy": round(edge / n, 1),
        "detail": round(hp / n, 4),
        "over_pct": round(over / n * 100, 2),
        "halo_lift": round((ring_sum / ring_n if ring_n else 0) - bg, 2),
        "mean": round(bg, 2),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="preview the 黑柔 levels on a photo")
    ap.add_argument("--photo", type=pathlib.Path, default=DEFAULT_PHOTO)
    ap.add_argument("--config", type=pathlib.Path,
                    default=ROOT / "src" / "mods" / "psf_table" / "mist_levels.json")
    ap.add_argument("--crop", type=int, nargs=4, default=list(DEFAULT_CROP),
                    help="x y w h in the source photo")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / ".lab" / "photos" / "mist51_levels.png")
    ap.add_argument("--json", type=pathlib.Path, default=None)
    args = ap.parse_args(argv)

    from PIL import Image

    im = Image.open(args.photo)
    im.load()
    x, y, w, h = args.crop
    crop = im.crop((x, y, x + w, y + h)).convert("L")
    base = crop.tobytes()

    levels = load_levels(args.config)
    lv_label_detail = {lv["label"]: lv["key"] for lv in levels}
    panels = [("原厂", base)]
    report = {"photo": str(args.photo), "crop": [x, y, w, h], "levels": []}
    base_m = metrics(base, w, h)
    report["stock"] = base_m
    print("原厂      edge=%-10s detail=%-9s over=%-7s halo=%s"
          % (base_m["edge_energy"], base_m["detail"], base_m["over_pct"], base_m["halo_lift"]))
    for lv in levels:
        out = convolve(base, w, h, lv["kernel"])
        panels.append((lv["label"], out))
        m = metrics(out, w, h)
        m["label"] = lv["label"]
        m["key"] = lv["key"]
        m["edge_ratio"] = round(m["edge_energy"] / base_m["edge_energy"], 3)
        m["detail_ratio"] = round(m["detail"] / base_m["detail"], 3)
        report["levels"].append(m)
        print("%-8s edge=%-10s (%.3f)  detail=%-9s (%.3f)  over=%-7s halo=%s"
              % (lv["label"], m["edge_energy"], m["edge_ratio"], m["detail"],
                 m["detail_ratio"], m["over_pct"], m["halo_lift"]))

    if args.out:
        bar = 34
        sheet = Image.new("RGB", (w * len(panels), h + bar), (16, 16, 16))
        font = None
        if CJK_FONT.exists():
            try:
                from PIL import ImageFont
                font = ImageFont.truetype(str(CJK_FONT), 22)
            except Exception:
                font = None
        for i, (label, data) in enumerate(panels):
            sheet.paste(Image.frombytes("L", (w, h), data).convert("RGB"), (i * w, 0))
            if font is not None:
                from PIL import ImageDraw
                draw = ImageDraw.Draw(sheet)
                text = label
                if label != "原厂":
                    text = "%s（%s）" % (label, lv_label_detail.get(label, ""))
                draw.text((i * w + 12, h + 5), text, fill=(235, 235, 235), font=font)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(args.out)
        print("wrote %s" % args.out)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print("wrote %s" % args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
