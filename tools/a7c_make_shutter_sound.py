#!/usr/bin/env python3
"""Generate a custom Sony alpha beep sound (8-bit signed PCM, mono, no header).

Sony's AVBBC sound files under /usr/share/avsystemsound/*.bin are headerless
8-bit signed PCM.  The shutter sound Dslr_Emnt_Shutter_Sha.bin is 1216 bytes
(1216 samples), so a replacement written with the same sample count keeps the
exact duration of the stock sound whatever the hardware sample rate is.

Usage:
    python3 tools/a7c_make_shutter_sound.py --style mech --out sound.bin
    python3 tools/a7c_make_shutter_sound.py --style beep --samples 1216 --out beep.bin
"""
import argparse
import math
import random

RATE = 48000


def _noise(n, seed):
    rnd = random.Random(seed)
    return [rnd.uniform(-1.0, 1.0) for _ in range(n)]


def _lowpass(sig, alpha):
    out = []
    y = 0.0
    for x in sig:
        y += alpha * (x - y)
        out.append(y)
    return out


def _highpass(sig, alpha):
    out = []
    y = 0.0
    prev = 0.0
    for x in sig:
        y = alpha * (y + x - prev)
        prev = x
        out.append(y)
    return out


def _resonate(sig, freq, decay, amp=1.0):
    out = [0.0] * len(sig)
    w = 2.0 * math.pi * freq / RATE
    for i in range(len(sig)):
        out[i] = amp * math.exp(-decay * i / RATE) * math.sin(w * i)
    return out


def _mix(*layers):
    n = max(len(l) for l in layers)
    out = [0.0] * n
    for l in layers:
        for i, v in enumerate(l):
            out[i] += v
    return out


def _fit(sig, n):
    """Resample to exactly n samples (linear) and normalise to +-1."""
    if len(sig) == 0:
        return [0.0] * n
    if len(sig) != n:
        out = []
        for i in range(n):
            x = i * (len(sig) - 1) / max(1, n - 1)
            i0 = int(x)
            i1 = min(i0 + 1, len(sig) - 1)
            f = x - i0
            out.append(sig[i0] * (1.0 - f) + sig[i1] * f)
        sig = out
    peak = max((abs(v) for v in sig), default=0.0)
    if peak > 0:
        sig = [v / peak * 0.92 for v in sig]
    return sig


def style_mech(n, seed):
    """Two stage camera shutter: mirror slap then the shutter itself."""
    a = _noise(n, seed)
    a = _lowpass(a, 0.35)
    a = _highpass(a, 0.6)
    body = _resonate(a, 2100.0, 190.0, 0.9)
    tail = _resonate(a, 520.0, 70.0, 0.6)
    slp = _mix(body, tail)
    out = [0.0] * n
    split = int(n * 0.42)
    for i, v in enumerate(slp):
        if i < split:
            out[i] = v * 0.75 * (i / max(1, split))
        else:
            k = i - split
            out[i] = v * 1.0 * math.exp(-140.0 * k / RATE)
    return out


def style_beep(n, seed):
    """Two short tones: unmistakable on a camera."""
    out = [0.0] * n
    f1, f2 = 1760.0, 2640.0
    seg = n // 2
    for i in range(n):
        f = f1 if i < seg else f2
        env = math.exp(-9.0 * (i % seg) / RATE)
        out[i] = math.sin(2.0 * math.pi * f * i / RATE) * env
    return out


def style_thud(n, seed):
    """Low, soft mechanical thump."""
    a = _lowpass(_noise(n, seed), 0.08)
    body = _resonate(a, 140.0, 26.0, 1.0)
    return [v * math.exp(-16.0 * i / RATE) for i, v in enumerate(body)]


STYLES = {"mech": style_mech, "beep": style_beep, "thud": style_thud}


def main():
    ap = argparse.ArgumentParser(description="Generate a Sony 8-bit PCM beep sound")
    ap.add_argument("--style", choices=sorted(STYLES), default="mech")
    ap.add_argument("--samples", type=int, default=1216, help="sample count (1216 = stock shutter sound)")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    if args.samples < 16:
        raise SystemExit("--samples must be >= 16")
    sig = _fit(STYLES[args.style](args.samples, args.seed), args.samples)
    data = bytearray()
    for v in sig:
        s = int(round(v * 127.0))
        if s > 127:
            s = 127
        elif s < -128:
            s = -128
        data.append(s & 0xFF)
    with open(args.out, "wb") as f:
        f.write(bytes(data))
    print("wrote %s: %d bytes (%d samples, style=%s)" % (args.out, len(data), args.samples, args.style))


if __name__ == "__main__":
    main()
