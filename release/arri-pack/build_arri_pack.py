# -*- coding: utf-8 -*-
# Build the ARRI-style ZVLOOK01 pack for the Sony ILCE-7C look_picker mod.
#
# Two looks, two independent sources:
#
#   1. arri-classic709 : ARRI Classic 709 (the well known K1S1 look).
#      Source: bheesma/V-Log-Alchemy, Luts/Arri/ARRI_LogC2Video_Classic709_VLog.cube
#      (Apache-2.0).  That file is a V-Log/V-Gamut -> Rec.709 display LUT, so it is
#      used as the far end of the creative composition below.
#      The .cube itself is NOT vendored here (third party LUT original); clone
#      https://github.com/bheesma/V-Log-Alchemy and point ARRI_LUT_PATH at it.
#
#   2. arri-logc3 : ARRI LogC3 (EI 800) / ARRI Wide Gamut 3 -> Rec.709, computed
#      from the published formulas only, exactly as Dathinel/rodaje-camaras
#      (CC0-1.0) does: ARRI 'ALEXA Log C Curve: Usage in VFX' (2017) for the
#      curve, ARRI Wide Gamut 3 primaries for the gamut, and the CC0 repo's
#      own tone curve T(x) = c*x^1.1/(x^1.1+d).
#
# Creative composition (same contract as the Hasselblad pack, doc 42.34):
#   display sRGB -> linear -> camera gamut -> camera log code -> ARRI render
#   -> Rec.709 display -> sRGB display, with a 0.45 pivot exposure calibration
#   and a chroma cap, so the mod receives a display-domain creative LUT.
import json
import math
import os
import subprocess

REPO = 'D:/A7C\u9879\u76ee\u5f00\u53d1/a7c-emulator-lab'
AR = REPO + '/release/arri-pack'
WORK = AR + '/build'
TOOL = REPO + '/tools/a7c_pack_lut_bundle.py'
PY = REPO + '/.venv/Scripts/python.exe'
ARRI_LUT_PATH = 'D:/Minimax/_scratch/luts/V-Log-Alchemy/Luts/Arri/ARRI_LogC2Video_Classic709_VLog.cube'

# ident, display name, kind
SLOTS = [
    ('arri-classic709', '\u963f\u83b1-\u7ecf\u5178\u0037\u0030\u0039', 'classic'),
    ('arri-logc3', '\u963f\u83b1-\u6807\u51c6LogC3', 'logc3'),
]
CUBE_SIZE = 33
PIVOT = 0.45


def mat_inv3(m):
    a, b, c = m[0]
    d, e, f = m[1]
    h, i, j = m[2]
    det = a * (e * j - f * i) - b * (d * j - f * h) + c * (d * i - e * h)
    return [[(e * j - f * i) / det, (c * i - b * j) / det, (b * f - c * e) / det],
            [(f * h - d * j) / det, (a * j - c * h) / det, (c * d - a * f) / det],
            [(d * i - e * h) / det, (b * h - a * i) / det, (a * e - b * d) / det]]


def mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def mat_vec(m, v):
    return [sum(m[i][j] * v[j] for j in range(3)) for i in range(3)]


def xy_to_xyz(x, y):
    return [x / y, 1.0, (1.0 - x - y) / y]


def rgb_to_xyz_matrix(prim, white):
    xr, yr, xg, yg, xb, yb = prim
    p = [[xy_to_xyz(xr, yr)[0], xy_to_xyz(xg, yg)[0], xy_to_xyz(xb, yb)[0]],
         [xy_to_xyz(xr, yr)[1], xy_to_xyz(xg, yg)[1], xy_to_xyz(xb, yb)[1]],
         [xy_to_xyz(xr, yr)[2], xy_to_xyz(xg, yg)[2], xy_to_xyz(xb, yb)[2]]]
    w = xy_to_xyz(*white)
    s = mat_vec(mat_inv3(p), w)
    return [[p[r][c] * s[c] for c in range(3)] for r in range(3)]


def gamut_matrix(src_prim, dst_prim):
    # src primaries -> dst primaries (both D65, no chromatic adaptation)
    return mat_mul(mat_inv3(rgb_to_xyz_matrix(dst_prim, D65)), rgb_to_xyz_matrix(src_prim, D65))


D65 = (0.3127, 0.3290)
R709 = (0.640, 0.330, 0.300, 0.600, 0.150, 0.060)
VG = (0.730, 0.280, 0.165, 0.840, 0.100, -0.030)
AWG3 = (0.6840, 0.3130, 0.2210, 0.8480, 0.0861, -0.1020)
M_709_VG = gamut_matrix(R709, VG)
M_709_AWG3 = gamut_matrix(R709, AWG3)
M_AWG3_709 = gamut_matrix(AWG3, R709)


def srgb_to_linear(x):
    return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4


def rec709_to_linear(x):
    if x < 0.081:
        return x / 4.5
    return ((x + 0.099) / 1.099) ** (1.0 / 0.45)


def linear_to_srgb(x):
    if x <= 0.0031308:
        return 12.92 * x
    return 1.055 * (x ** (1.0 / 2.4)) - 0.055


def linear_to_vlog(L):
    if L <= 0.01:
        return 5.6 * L + 0.125
    return 0.241514 * math.log10(L + 0.00873) + 0.598206


# ARRI LogC3 (EI 800), ARRI 'ALEXA Log C Curve: Usage in VFX' (2017).
LOGC3_CUT = 0.149613


def linear_to_logc3(L):
    if L <= 0.010591:
        return 5.367655 * L + 0.092809
    return 0.247190 * math.log10(L * 5.555556 + 0.052272) + 0.385537


# CC0 tone curve: T(x) = c*x^p/(x^p+d), 18% -> 0.43 signal, linear 16 -> 1.
TP = 1.1
_a = 16.0 ** TP
_g = 0.18 ** TP
_t = 0.43 ** 2.4
TONE_D = _a * _g * (1 - _t) / (_t * _a - _g)
TONE_C = (_a + TONE_D) / _a


def tone(x):
    if x <= 0:
        return 0.0
    xp = x ** TP
    return min(1.0, TONE_C * xp / (xp + TONE_D))


def read_cube(path):
    size = None
    vals = []
    for line in open(path, encoding='ascii'):
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        p = s.split()
        if p[0].upper() == 'LUT_3D_SIZE':
            size = int(p[1])
            continue
        if p[0].upper() in ('DOMAIN_MIN', 'DOMAIN_MAX', 'TITLE'):
            continue
        if len(p) == 3:
            vals.append((float(p[0]), float(p[1]), float(p[2])))
    return size, vals


def sample(size, vals, rgb):
    den = size - 1
    f = [max(0.0, min(1.0, c)) * den for c in rgb]
    i0 = [min(int(math.floor(v)), den - 1) for v in f]
    d = [f[i] - i0[i] for i in range(3)]
    out = [0.0, 0.0, 0.0]
    for c in range(3):
        acc = 0.0
        for bi in (0, 1):
            for gi in (0, 1):
                for ri in (0, 1):
                    idx = ((i0[2] + bi) * size + (i0[1] + gi)) * size + (i0[0] + ri)
                    w = (d[0] if ri else 1 - d[0]) * (d[1] if gi else 1 - d[1]) * (d[2] if bi else 1 - d[2])
                    acc += w * vals[idx][c]
        out[c] = acc
    return out


def ycc(r, gg, b):
    return (0.299 * r + 0.587 * gg + 0.114 * b,
            -0.168736 * r - 0.331264 * gg + 0.5 * b,
            0.5 * r - 0.418688 * gg - 0.081312 * b)


def ycc_to_rgb(y, cb, cr):
    return (y + 1.402 * cr, y - 0.344136 * cb - 0.714136 * cr, y + 1.772 * cb)


def luma(c):
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def make_classic(kchroma):
    size, vals = read_cube(ARRI_LUT_PATH)

    def raw(x, expo):
        lin = [srgb_to_linear(c) for c in x]
        vg = [max(0.0, c) for c in mat_vec(M_709_VG, lin)]
        vg = [min(1.0, c * expo) for c in vg]
        v = [linear_to_vlog(c) for c in vg]
        o = sample(size, vals, v)
        return [linear_to_srgb(max(0.0, min(1.0, rec709_to_linear(c)))) for c in o]

    return wrap(raw, kchroma)


def make_logc3(kchroma):
    def raw(x, expo):
        lin = [srgb_to_linear(c) for c in x]
        vg = [max(0.0, c) for c in mat_vec(M_709_AWG3, lin)]
        vg = [min(1.0, c * expo) for c in vg]
        lin709 = mat_vec(M_AWG3_709, vg)
        out = [tone(c) ** (1.0 / 2.4) for c in lin709]
        return [linear_to_srgb(max(0.0, min(1.0, rec709_to_linear(c)))) for c in out]

    return wrap(raw, kchroma)


def wrap(raw, kchroma):
    def pivot_delta(expo):
        return luma(raw([PIVOT] * 3, expo)) - PIVOT

    lo, hi = 0.05, 4.0
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if pivot_delta(mid) < 0.0:
            lo = mid
        else:
            hi = mid
    expo = (lo + hi) / 2.0

    def tf(x):
        o = raw(x, expo)
        if kchroma > 0.0:
            yi, ci, cri = ycc(*x)
            yo, co, cro = ycc(*o)
            rin = (ci * ci + cri * cri) ** 0.5
            rout = (co * co + cro * cro) ** 0.5
            lim = rin * kchroma + 0.015
            if rout > lim and rout > 1e-9:
                f = lim / rout
                o = [min(1.0, max(0.0, c)) for c in ycc_to_rgb(yo, co * f, cro * f)]
        return o

    return tf, expo


def write_cube(path, title, size, tf):
    with open(path, 'w', encoding='ascii', newline=chr(10)) as f:
        f.write('TITLE ' + chr(34) + title + chr(34) + chr(10))
        f.write('# INPUT_COLORSPACE sRGB display (gamma encoded)' + chr(10))
        f.write('# OUTPUT_COLORSPACE sRGB display' + chr(10))
        f.write('# ARRI-style creative LUT, see release/arri-pack/build_arri_pack.py' + chr(10))
        f.write('LUT_3D_SIZE ' + str(size) + chr(10) + chr(10))
        den = size - 1
        for b in range(size):
            for gg in range(size):
                for r in range(size):
                    o = tf([r / den, gg / den, b / den])
                    f.write('%.9g %.9g %.9g' % (o[0], o[1], o[2]) + chr(10))


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if p.returncode != 0:
        print('FAILED:', ' '.join(cmd))
        print((p.stdout or '')[-1500:])
        print((p.stderr or '')[-1500:])
        raise SystemExit(1)
    return p.stdout or ''


def diagnose(tag, tf):
    ramp = []
    for i in range(0, 21, 2):
        x = i / 20.0
        ramp.append('%.2f->%.3f' % (x, luma(tf([x] * 3))))
    print(' ', tag, 'gray', ' '.join(ramp))
    for t in [[0.8, 0.2, 0.2], [0.2, 0.5, 0.8], [0.5, 0.5, 0.2], [0.2, 0.4, 0.3],
              [0.1, 0.1, 0.6], [0.0, 0.0, 1.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0],
              [0.9, 0.6, 0.5], [0.75, 0.55, 0.45]]:
        o = tf(t)
        yi, ci, cri = ycc(*t)
        yo, co, cro = ycc(*o)
        rin = (ci * ci + cri * cri) ** 0.5
        rout = (co * co + cro * cro) ** 0.5
        print('   ', t, '->', ['%.4f' % v for v in o], 'ratio %.3f' % (rout / rin if rin > 1e-6 else 0.0))
    n = n0 = n1 = 0
    rmax = 0.0
    for ri in range(11):
        for gi in range(11):
            for bi in range(11):
                t = [ri / 10.0, gi / 10.0, bi / 10.0]
                o = tf(t)
                yi, ci, cri = ycc(*t)
                yo, co, cro = ycc(*o)
                rin = (ci * ci + cri * cri) ** 0.5
                rout = (co * co + cro * cro) ** 0.5
                if rin > 0.02:
                    rmax = max(rmax, rout / rin)
                n += 1
                if any(v <= 1e-6 for v in o):
                    n0 += 1
                if any(v >= 0.999 for v in o):
                    n1 += 1
    print('    lattice %d clip0 %d clip1 %d maxRatio %.3f' % (n, n0, n1, rmax))


def main():
    os.makedirs(WORK, exist_ok=True)
    inputs = []
    for ident, name, kind in SLOTS:
        kchroma = 1.55
        if kind == 'classic':
            tf, expo = make_classic(kchroma)
        else:
            tf, expo = make_logc3(kchroma)
        print('=== %s (%s) exposure %.4f chromaCap %.2f' % (ident, name, expo, kchroma))
        diagnose(name, tf)
        cube = os.path.join(WORK, 'arri_%s.cube' % ident)
        write_cube(cube, 'ARRI creative (display domain) ' + ident, CUBE_SIZE, tf)
        z = os.path.join(WORK, 'arri_%s.zvelook' % ident)
        run([PY, '-B', TOOL, 'convert-cube', '-i', cube, '-o', z, '--id', ident, '--name', name])
        rec = json.load(open(z, encoding='utf-8'))
        print('   matrix row0', rec['matrix'][:3], 'gamma[0:3]', rec['gamma96'][:3])
        inputs.append(z + ':' + name)
    out_bin = os.path.join(AR, 'arri-2.bin')
    run([PY, '-B', TOOL, 'pack', '-o', out_bin] + inputs)
    print(run([PY, '-B', TOOL, 'inspect', out_bin]))
    print('bin bytes:', os.path.getsize(out_bin))


if __name__ == '__main__':
    main()
