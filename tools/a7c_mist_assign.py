#!/usr/bin/env python3
"""Recover the 黑柔 level of a captured frame from the picture itself.

The camera does not stamp the PSF level into the JPEG and the module log has
no timestamps, so "which shot was 弱 / 中 / 高" cannot be answered from the
file system alone.  This tool answers it from the content:

  * it convolves a reference frame with exactly the kernel the module puts
    into the PSF table (same code path as tools/a7c_dcv_psf.py, so the same
    Q14 grid the camera runs);
  * it compares every simulated level with every captured frame using a
    normalised RMSE of an affine fit (gain + offset, so exposure differences
    do not matter) and the Pearson correlation of the luminance.

The decisive case is the reference frame itself.  If the reference is the
stock frame, then sim(中) must match the frame that was shot at 中.  If the
reference already carries a level, sim(中) on top of it is a double blur and
matches nothing well - that is the tell that the reference is not stock.

Usage:
    python tools/a7c_mist_assign.py --dir .lab/photos/night \
        --base DSC09052.JPG --others DSC09052.JPG DSC09053.JPG DSC09054.JPG
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import a7c_dcv_psf as psf  # noqa: E402
from a7c_mist_preview import convolve, load_levels, metrics  # noqa: E402

DEFAULT_CROP = (1900, 520, 900, 700)
CJK_FONT = pathlib.Path("C:/Windows/Fonts/msyh.ttc")


def load_gray(path: pathlib.Path, crop):
    from PIL import Image

    im = Image.open(path)
    im.load()
    x, y, w, h = crop
    gray = im.crop((x, y, x + w, y + h)).convert("L")
    return gray.tobytes(), w, h


def affine_fit(a: bytes, b: bytes):
    """Fit b ~ alpha * a + beta; return (nrmse, corr).

    nrmse is the RMSE of the fit divided by the standard deviation of b, so
    it is a scale free "how different do these two frames look" number.
    """
    n = len(a)
    sa = sum(a)
    sb = sum(b)
    saa = sum(v * v for v in a)
    sbb = sum(v * v for v in b)
    sab = sum(p * q for p, q in zip(a, b))
    den = n * saa - sa * sa
    if den == 0:
        return None, None
    alpha = (n * sab - sa * sb) / den
    beta = (sb - alpha * sa) / n
    sse = 0.0
    for p, q in zip(a, b):
        d = (alpha * p + beta) - q
        sse += d * d
    rmse = math.sqrt(sse / n)
    # the sums above are n^2 * (variance / covariance), so divide by n^2
    varb = (n * sbb - sb * sb) / (n * n)
    sd = math.sqrt(varb) if varb > 0 else 1.0
    sda = math.sqrt(max((n * saa - sa * sa) / (n * n), 0.0))
    cov = (n * sab - sa * sb) / (n * n)
    corr = cov / (sda * sd) if sda > 0 else 0.0
    return rmse / sd, corr


def build_kernels(cfg: pathlib.Path):
    out = []
    for lv in load_levels(cfg):
        out.append((lv["label"], lv["key"], lv["kernel"]))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="assign mist levels to captured frames")
    ap.add_argument("--dir", type=pathlib.Path, required=True)
    ap.add_argument("--base", required=True, help="reference frame used as simulation base")
    ap.add_argument("--others", nargs="*", default=[],
                    help="captured frames to assign (defaults to every jpg in --dir)")
    ap.add_argument("--config", type=pathlib.Path,
                    default=ROOT / "src" / "mods" / "psf_table" / "mist_levels.json")
    ap.add_argument("--crop", type=int, nargs=4, default=list(DEFAULT_CROP))
    ap.add_argument("--json", type=pathlib.Path, default=None)
    ap.add_argument("--out", type=pathlib.Path, default=None)
    args = ap.parse_args(argv)

    crop = tuple(args.crop)
    others = args.others or sorted(p.name for p in args.dir.glob("*.JPG"))
    base_path = args.dir / args.base

    base_buf, w, h = load_gray(base_path, crop)
    base_m = metrics(base_buf, w, h)
    kernels = build_kernels(args.config)

    sims = []
    for label, key, kernel in kernels:
        buf = convolve(base_buf, w, h, kernel)
        m = metrics(buf, w, h)
        sims.append({"label": label, "key": key, "buf": buf, "metrics": m})
        print("sim %-4s (%s)  detail=%-9s edge=%-12s over=%-7s halo=%s"
              % (label, key, m["detail"], m["edge_energy"], m["over_pct"], m["halo_lift"]))
    print("base %-14s detail=%-9s edge=%-12s over=%-7s halo=%s"
          % (args.base, base_m["detail"], base_m["edge_energy"], base_m["over_pct"],
             base_m["halo_lift"]))

    report = {"base": args.base, "crop": list(crop), "base_metrics": base_m,
              "sims": [], "frames": []}
    for s in sims:
        report["sims"].append({"label": s["label"], "key": s["key"], "metrics": s["metrics"]})

    print("")
    print("%-14s %-10s %-10s %s" % ("frame", "nrmse", "corr", "detail / edge"))
    for name in others:
        path = args.dir / name
        buf, _, _ = load_gray(path, crop)
        m = metrics(buf, w, h)
        print("%-14s %-10s %-10s detail=%-9s edge=%-12s"
              % (name, "-", "-", m["detail"], m["edge_energy"]))
        entry = {"file": name, "metrics": m, "matches": []}
        for s in sims:
            nrmse, corr = affine_fit(s["buf"], buf)
            nrmse_base, corr_base = affine_fit(base_buf, buf)
            entry["matches"].append({
                "label": s["label"], "key": s["key"],
                "nrmse": round(nrmse, 4), "corr": round(corr, 4),
                "detail_ratio_sim_over_frame": round(s["metrics"]["detail"] / m["detail"], 3),
            })
            print("    vs sim %-3s  nrmse=%-9s corr=%-9s sim/frame detail=%s"
                  % (s["label"], round(nrmse, 4), round(corr, 4),
                     round(s["metrics"]["detail"] / m["detail"], 3)))
        entry["nrmse_vs_base"] = round(nrmse_base, 4)
        entry["corr_vs_base"] = round(corr_base, 4)
        report["frames"].append(entry)

    if args.out:
        from PIL import Image, ImageDraw, ImageFont

        panels = [("base " + args.base, base_buf)]
        for s in sims:
            panels.append(("sim " + s["label"], s["buf"]))
        for name in others:
            buf, _, _ = load_gray(args.dir / name, crop)
            panels.append((name, buf))
        bar = 30
        sheet = Image.new("RGB", (w * len(panels), h + bar), (16, 16, 16))
        font = None
        if CJK_FONT.exists():
            try:
                font = ImageFont.truetype(str(CJK_FONT), 20)
            except Exception:
                font = None
        draw = ImageDraw.Draw(sheet)
        for i, (label, data) in enumerate(panels):
            sheet.paste(Image.frombytes("L", (w, h), data).convert("RGB"), (i * w, 0))
            if font is not None:
                draw.text((i * w + 10, h + 4), label, fill=(235, 235, 235), font=font)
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
