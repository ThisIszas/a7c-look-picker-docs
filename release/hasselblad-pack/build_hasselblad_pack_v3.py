# -*- coding: utf-8 -*-
# Build the Hasselblad-style ZVLOOK01 pack (v3) for the Sony ILCE-7C look_picker mod.
#
# Source of truth: the recovered Hasselblad Phocus rendering path published as
# bheesma/V-Log-Alchemy (Apache-2.0).  The upstream generator is vendored under
# release/hasselblad-pack/upstream/ and is reused here through its own functions.
# This script adds three things the published .cube files cannot give us:
#
#   1. gamut mapping : V-Gamut -> Hasselblad RGB can leave the RGB cube, so the
#      colour is desaturated towards its luma axis instead of being hard-clipped
#      (clipping crushed saturated blue to black).
#   2. guarded ColorCorrect : the Phocus ColorCorrect stage divides by its own Y
#      and degenerates for extreme hues; it is faded out where its Y degenerates
#      and kept everywhere else.
#   3. display-domain composition : the mod fits a .cube as a creative LUT on
#      the camera's display image, so the pack is built as display -> linear ->
#      V-Gamut -> Phocus -> display, with an exposure calibration that keeps the
#      0.45 display pivot.
import importlib.util
import json
import os
import subprocess

REPO = 'D:/A7C\u9879\u76ee\u5f00\u53d1/a7c-emulator-lab'
HB = REPO + '/release/hasselblad-pack'
UP = HB + '/upstream'
WORK = HB + '/build'
TOOL = REPO + '/tools/a7c_pack_lut_bundle.py'
PY = REPO + '/.venv/Scripts/python.exe'

# ident, display name, use Nature gradation, chroma cap
SLOTS = [
    ('hb-standard', '\u54c8\u82cf-\u6807\u51c6', False, 1.50),
    ('hb-nature', '\u54c8\u82cf-\u81ea\u7136', True, 1.65),
]
CUBE_SIZE = 33
PIVOT = 0.45

spec = importlib.util.spec_from_file_location('hbgen', UP + '/generate_hasselblad_vlog.py')
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)

_art_path, ART = g.load_artifact(UP + '/hasselblad_x2d100c_standard_cc.json')
FILM = g.load_film_curve(UP + '/hasselblad_standard_film_curve_float_65536.bin', 65536)
GRAD = g.load_u16_curve(UP + '/hasselblad_nature_gradation_u16.bin', 65536)
TEX = g.load_float2_texture(UP + '/hasselblad_daylight_colormap_float2_105x89.bin', 105, 89)
PARAMS = ART['color_correct']['params']
WS = ART['working_space']
M_VG_HB = g.build_vgamut_to_hasselblad_rgb_matrix(WS)
M_HB_DISP = g.build_hasselblad_to_display_matrix(WS)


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


D65 = (0.3127, 0.3290)
VG = (0.730, 0.280, 0.165, 0.840, 0.100, -0.030)
R709 = (0.640, 0.330, 0.300, 0.600, 0.150, 0.060)
M_709_VG = mat_mul(mat_inv3(rgb_to_xyz_matrix(VG, D65)), rgb_to_xyz_matrix(R709, D65))


def srgb_to_linear(x):
    return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4


# V-Gamut -> Hasselblad RGB with luma preserving desaturation.
def gamut_safe(vg):
    hb = mat_vec(M_VG_HB, vg)
    if min(hb) >= 0.0:
        return hb
    Y = 0.2627 * vg[0] + 0.6780 * vg[1] + 0.0593 * vg[2]
    gray = [Y, Y, Y]
    t = 1.0
    for c in range(3):
        hb_g = sum(M_VG_HB[c][k] * gray[k] for k in range(3))
        hb_d = sum(M_VG_HB[c][k] * (vg[k] - gray[k]) for k in range(3))
        if hb_d < 0.0 and hb_g + hb_d < 0.0:
            t = min(t, -hb_g / hb_d)
    t = max(0.0, min(1.0, t))
    vg2 = [gray[c] + t * (vg[c] - gray[c]) for c in range(3)]
    return mat_vec(M_VG_HB, vg2)


# Phocus ColorCorrect, faded out where its own Y degenerates.
def cc_guarded(hb):
    rgb16 = [max(0.0, c) * 65535.0 for c in hb]
    mag = sum(rgb16)
    if mag <= 1e-6:
        return list(hb)
    y0 = sum(rgb16[i] * PARAMS['input_matrix'][0][i] for i in range(3))
    if y0 <= 0.0:
        return list(hb)
    cc = g.apply_color_correct(hb, PARAMS, TEX, 105, 89)
    wgt = min(1.0, y0 / (0.08 * mag))
    if wgt >= 1.0:
        return cc
    return [hb[i] + wgt * (cc[i] - hb[i]) for i in range(3)]


def render(vg, nature):
    hb = [max(0.0, c) for c in gamut_safe(vg)]
    hb = cc_guarded(hb)
    hb = g.highlight_rolloff(hb, 0.5)
    rend = g.apply_film_curve(hb, FILM)
    if nature:
        rend = g.apply_u16_curve(rend, GRAD)
    out = g.convert_output_space(rend, 'srgb', WS, M_HB_DISP)
    return [min(1.0, max(0.0, c)) for c in out]


def ycc(r, gg, b):
    return (0.299 * r + 0.587 * gg + 0.114 * b,
            -0.168736 * r - 0.331264 * gg + 0.5 * b,
            0.5 * r - 0.418688 * gg - 0.081312 * b)


def ycc_to_rgb(y, cb, cr):
    return (y + 1.402 * cr, y - 0.344136 * cb - 0.714136 * cr, y + 1.772 * cb)


def luma(c):
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def make_creative(nature, kchroma):
    def raw(x, expo):
        lin = [srgb_to_linear(c) for c in x]
        vg = [max(0.0, c) for c in mat_vec(M_709_VG, lin)]
        vg = [min(1.0, c * expo) for c in vg]
        return render(vg, nature)

    def pivot_delta(expo):
        return luma(raw([PIVOT] * 3, expo)) - PIVOT

    lo, hi = 0.05, 3.0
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
        f.write('# Derived from bheesma/V-Log-Alchemy Hasselblad Phocus path (Apache-2.0)' + chr(10))
        f.write('# composition: display -> linear -> V-Gamut -> Phocus -> display' + chr(10))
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
    for ident, name, nature, kchroma in SLOTS:
        tf, expo = make_creative(nature, kchroma)
        print('=== %s (%s) exposure %.4f chromaCap %.2f' % (ident, name, expo, kchroma))
        diagnose(name, tf)
        cube = os.path.join(WORK, 'hb_%s.cube' % ident)
        write_cube(cube, 'Hasselblad creative (display domain) ' + ident, CUBE_SIZE, tf)
        z = os.path.join(WORK, 'hb_%s.zvelook' % ident)
        run([PY, '-B', TOOL, 'convert-cube', '-i', cube, '-o', z, '--id', ident, '--name', name])
        rec = json.load(open(z, encoding='utf-8'))
        print('   matrix row0', rec['matrix'][:3], 'gamma[0:3]', rec['gamma96'][:3])
        inputs.append(z + ':' + name)
    out_bin = os.path.join(HB, 'hasselblad-2.bin')
    run([PY, '-B', TOOL, 'pack', '-o', out_bin] + inputs)
    print(run([PY, '-B', TOOL, 'inspect', out_bin]))
    print('bin bytes:', os.path.getsize(out_bin))


if __name__ == '__main__':
    main()
