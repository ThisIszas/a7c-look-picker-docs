#!/usr/bin/env python3
"""MIT License - Objective A/B comparison of two camera JPEGs.

The black-mist work needs a verdict that does not depend on somebody's eyes:
did replacing the DCV PSF table actually change the captured frame?

This tool decodes two JPEGs with Pillow (no numpy needed) and reports
sharpness proxies on the same region of both frames:

  lapvar   variance of the Sobel edge response (ImageFilter.FIND_EDGES).
           A blurred frame has far less edge energy.
  detail   mean absolute difference between the frame and a radius-1
           Gaussian blur of itself, i.e. high-frequency energy.
  contrast standard deviation of the luminance.
  frame    mean absolute difference of the two frames downscaled to
           256 px wide; a small value means both shots framed the same
           scene, so the sharpness numbers are comparable.

It also writes a side-by-side crop (centre region of both frames) as PNG so
the result can be looked at directly.

Usage:
    python tools/a7c_photo_compare.py --a shot_a.jpg --b shot_b.jpg
    python tools/a7c_photo_compare.py --dir .lab/photos
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    from PIL import Image, ImageFilter
except ImportError:                                     # pragma: no cover
    print("Pillow is required: pip install pillow", file=sys.stderr)
    raise

CROP_W = 1600
CROP_H = 1200
EDGE = ImageFilter.FIND_EDGES
BLUR = ImageFilter.GaussianBlur(radius=1.0)


def _hist_stats(img) -> tuple:
    """Return (mean, stddev) of the luminance histogram of an L-mode image."""
    hist = img.histogram()
    total = sum(hist)
    if not total:
        return 0.0, 0.0
    mean = sum(i * c for i, c in enumerate(hist)) / total
    var = sum(c * (i - mean) ** 2 for i, c in enumerate(hist)) / total
    return mean, var ** 0.5


def _variance_of_pixels(img) -> float:
    hist = img.histogram()
    total = sum(hist)
    if not total:
        return 0.0
    mean = sum(i * c for i, c in enumerate(hist)) / total
    return sum(c * (i - mean) ** 2 for i, c in enumerate(hist)) / total


def _detail_energy(img) -> float:
    """Mean absolute difference between the frame and its own blur."""
    blurred = img.filter(BLUR)
    diff = Image.blend(img, blurred, 0.0)  # keep types simple
    # ImageChops is the right tool; import locally to keep the header short
    from PIL import ImageChops
    diff = ImageChops.difference(img, blurred)
    hist = diff.histogram()
    total = sum(hist)
    if not total:
        return 0.0
    return sum(i * c for i, c in enumerate(hist)) / total


def analyze(path: Path) -> dict:
    img = Image.open(path)
    img.load()
    w, h = img.size
    gray = img.convert("L")
    left = max((w - CROP_W) // 2, 0)
    top = max((h - CROP_H) // 2, 0)
    crop = gray.crop((left, top, left + CROP_W, top + CROP_H))
    edges = crop.filter(EDGE)
    small = gray.resize((256, max(1, round(256 * h / w))))
    # The full frame is the framing-insensitive measurement: a crop can land
    # on smooth surfaces (a white table, a blank wall) where the stock frame
    # has few edges too, which hides the difference.  The whole frame always
    # contains the textured areas that carry the high-frequency energy.
    return {
        "path": str(path),
        "size": [w, h],
        "lapvar": _variance_of_pixels(edges),
        "detail": _detail_energy(crop),
        "contrast": _hist_stats(crop)[1],
        "full_lapvar": _variance_of_pixels(gray.filter(EDGE)),
        "full_detail": _detail_energy(gray),
        "small": small,
    }


def frame_delta(a_small, b_small) -> float:
    from PIL import ImageChops
    if a_small.size != b_small.size:
        b_small = b_small.resize(a_small.size)
    diff = ImageChops.difference(a_small, b_small)
    hist = diff.histogram()
    total = sum(hist)
    if not total:
        return 0.0
    return sum(i * c for i, c in enumerate(hist)) / total


def write_pair(a_img, b_img, out_path: Path, labels) -> None:
    w = CROP_W
    h = CROP_H
    left = max((a_img.size[0] - w) // 2, 0)
    top = max((a_img.size[1] - h) // 2, 0)
    ca = a_img.convert("RGB").crop((left, top, left + w, top + h)).resize((w // 2, h // 2))
    cb = b_img.convert("RGB").crop((left, top, left + w, top + h)).resize((w // 2, h // 2))
    canvas = Image.new("RGB", (w // 2, h // 2 * 2 + 8), (20, 20, 20))
    canvas.paste(ca, (0, 0))
    canvas.paste(cb, (0, h // 2 + 8))
    canvas.save(out_path)
    print("pair image: %s  (top=%s, bottom=%s)" % (out_path, labels[0], labels[1]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Objective A/B comparison of two JPEGs")
    ap.add_argument("--a", default=None, help="first image (overlay / modified table)")
    ap.add_argument("--b", default=None, help="second image (stock / control)")
    ap.add_argument("--dir", default=None, help="directory with JPEGs (newest two are used)")
    ap.add_argument("--out", default=None, help="path of the side-by-side PNG")
    ap.add_argument("--json", default=None, help="write the report as JSON")
    args = ap.parse_args(argv)

    if args.dir:
        jpgs = sorted([p for p in Path(args.dir).iterdir()
                       if p.suffix.lower() in (".jpg", ".jpeg")],
                      key=lambda p: p.stat().st_mtime)
        if len(jpgs) < 2:
            print("need at least two JPEGs in %s" % args.dir, file=sys.stderr)
            return 2
        a_path, b_path = jpgs[-2], jpgs[-1]
    elif args.a and args.b:
        a_path, b_path = Path(args.a), Path(args.b)
    else:
        print("give --a and --b, or --dir", file=sys.stderr)
        return 2

    a = analyze(a_path)
    b = analyze(b_path)
    delta = frame_delta(a.pop("small"), b.pop("small"))

    report = {
        "a": a,
        "b": b,
        "frame_delta_256px": delta,
        "framing_matched": delta <= 20.0,
        "lapvar_ratio_b_over_a": (b["lapvar"] / a["lapvar"]) if a["lapvar"] else None,
        "detail_ratio_b_over_a": (b["detail"] / a["detail"]) if a["detail"] else None,
        "full_lapvar_ratio_b_over_a": ((b["full_lapvar"] / a["full_lapvar"])
                                       if a["full_lapvar"] else None),
        "full_detail_ratio_b_over_a": ((b["full_detail"] / a["full_detail"])
                                       if a["full_detail"] else None),
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if not report["framing_matched"]:
        print()
        print("[NOTE] frame_delta_256px=%.1f -> the two frames are NOT framed the same."
              % delta)
        print("[NOTE] The centre crop may land on different content; trust the")
        print("[NOTE] full-frame metrics (full_lapvar / full_detail) for the verdict.")

    if args.out:
        write_pair(Image.open(a_path), Image.open(b_path), Path(args.out),
                   (a_path.name, b_path.name))
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                                   encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
