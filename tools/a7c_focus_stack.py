#!/usr/bin/env python3
"""a7c_focus_stack.py - stack the frames of a Sony alpha 7C focus bracket.

The camera side of the bracket (the "a7c-focus-bracket" package, MIT) only
shoots the frames. The all-in-focus picture is made here, on the computer.

Two methods:

  best   per pixel take the frame with the highest local sharpness. Needs
         nothing but Pillow: the sharpness maps are combined with
         ImageChops.lighter (a per pixel maximum) and the frames are
         composited with the masks.
  blend  per pixel weighted average, weights = sharpness^p. This is the
         better picture, but it needs numpy; without numpy the script says
         so and falls back to "best".

Usage:
    python a7c_focus_stack.py --out stack.png shot1.jpg shot2.jpg ...
    python a7c_focus_stack.py --out stack.png --method blend --power 4 *.ARW
"""
import argparse
import os
import sys

try:
    from PIL import Image, ImageChops, ImageFilter
except ImportError:
    sys.stderr.write("Pillow is required: pip install Pillow\n")
    raise SystemExit(2)

Image.MAX_IMAGE_PIXELS = None


def load(path):
    im = Image.open(path)
    im = ImageOps_exif_transpose(im)
    return im.convert("RGB")


def ImageOps_exif_transpose(im):
    try:
        from PIL import ImageOps
        return ImageOps.exif_transpose(im)
    except Exception:
        return im


def sharpness_map(im, scale, sigma=1.0):
    """Local sharpness: the absolute value of a Laplacian, on the luma plane."""
    small = im if scale == 1 else im.resize(
        (max(1, im.width // scale), max(1, im.height // scale)), Image.BILINEAR)
    gray = small.convert("L")
    lap = gray.filter(ImageFilter.Kernel((3, 3), (0, 1, 0, 1, -4, 1, 0, 1, 0), scale=1))
    return lap.convert("L").filter(ImageFilter.GaussianBlur(sigma))


def stack_best(frames, scale, sigma):
    maps = [sharpness_map(im, scale, sigma) for im in frames]
    best = maps[0]
    for m in maps[1:]:
        best = ImageChops.lighter(best, m)
    out = frames[0].copy()
    for im, m in zip(frames, maps):
        # 255 where this frame is the sharpest one at this pixel
        diff = ImageChops.difference(m, best)
        mask = diff.point(lambda v: 255 if v == 0 else 0)
        if mask.size != im.size:
            mask = mask.resize(im.size, Image.BILINEAR)
        out = Image.composite(im, out, mask)
    return out


def stack_blend(frames, scale, sigma, power):
    import numpy as np
    arrs, weights = [], []
    for im in frames:
        a = np.asarray(im, dtype=np.float32)
        s = np.asarray(sharpness_map(im, scale, sigma), dtype=np.float32)
        s = s / 255.0
        w = np.power(s, power)
        arrs.append(a)
        weights.append(w)
    wsum = np.sum(weights, axis=0)
    out = np.zeros_like(arrs[0])
    for a, w in zip(arrs, weights):
        out += a * w[:, :, None]
    out = np.divide(out, np.maximum(wsum, 1e-6)[:, :, None])
    return Image.fromarray(np.clip(out, 0, 255).astype("uint8"), "RGB")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("images", nargs="+")
    ap.add_argument("--out", default="focus-stack.png")
    ap.add_argument("--method", choices=("best", "blend"), default="best")
    ap.add_argument("--scale", type=int, default=4,
                    help="sharpness map is computed at 1/scale (default 4)")
    ap.add_argument("--sigma", type=float, default=1.0)
    ap.add_argument("--power", type=float, default=4.0)
    args = ap.parse_args()

    frames = [load(p) for p in args.images]
    sizes = {(im.width, im.height) for im in frames}
    if len(sizes) != 1:
        sys.stderr.write("the frames have different sizes: %s\n" % sorted(sizes))
        return 1
    method = args.method
    if method == "blend":
        try:
            import numpy  # noqa: F401
        except ImportError:
            sys.stderr.write("numpy is not available, falling back to --method best\n")
            method = "best"
    if method == "blend":
        out = stack_blend(frames, args.scale, args.sigma, args.power)
    else:
        out = stack_best(frames, args.scale, args.sigma)
    out.save(args.out)
    print("wrote %s (%dx%d, %d frames, method=%s)" % (
        args.out, out.width, out.height, len(frames), method))
    return 0


if __name__ == "__main__":
    sys.exit(main())
