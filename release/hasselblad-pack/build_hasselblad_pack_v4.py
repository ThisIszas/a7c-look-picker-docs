# -*- coding: utf-8 -*-
# Build the Hasselblad pack (v4): 5 looks in one ZVLOOK01 bundle.
#
#   hb-standard / hb-nature : the Phocus rendering path (see build_hasselblad_pack_v3.py)
#   hb-lantiao-01/02/03     : the 'Hasselblad blue' film presets, exported from
#                             Lightroom by the Export LUT plugin (32^3, AdobeRGB1998).
#                             They are already display-domain creative LUTs, so they
#                             are used as they are; the only added step is the
#                             AdobeRGB -> sRGB round trip, because the export
#                             declares AdobeRGB1998.icc as its colour space.
import importlib.util
import json
import math
import os
import subprocess

REPO = 'D:/A7C\u9879\u76ee\u5f00\u53d1/a7c-emulator-lab'
HB = REPO + '/release/hasselblad-pack'
WORK = HB + '/build'
LANTIAO = HB + '/lantiao'
TOOL = REPO + '/tools/a7c_pack_lut_bundle.py'
PY = REPO + '/.venv/Scripts/python.exe'

spec = importlib.util.spec_from_file_location('hbv3', HB + '/build_hasselblad_pack_v3.py')
v3 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v3)

mat_inv3 = v3.mat_inv3
mat_mul = v3.mat_mul
mat_vec = v3.mat_vec
rgb_to_xyz_matrix = v3.rgb_to_xyz_matrix
srgb_to_linear = v3.srgb_to_linear


def linear_to_srgb(x):
    if x <= 0.0031308:
        return 12.92 * x
    return 1.055 * (x ** (1.0 / 2.4)) - 0.055
ycc = v3.ycc
ycc_to_rgb = v3.ycc_to_rgb
luma = v3.luma

D65 = (0.3127, 0.3290)
R709 = (0.640, 0.330, 0.300, 0.600, 0.150, 0.060)
ADRGB = (0.640, 0.330, 0.210, 0.710, 0.150, 0.060)
M_SRGB_ADRGB = mat_mul(mat_inv3(rgb_to_xyz_matrix(ADRGB, D65)), rgb_to_xyz_matrix(R709, D65))
M_ADRGB_SRGB = mat_mul(mat_inv3(rgb_to_xyz_matrix(R709, D65)), rgb_to_xyz_matrix(ADRGB, D65))
ADRGB_GAMMA = 2.2

LANTIAO_SLOTS = [
    ('hb-lantiao-01', '\u54c8\u82cf-\u84dd\u8c03\u0030\u0031', 'hb-lantiao-01.cube'),
    ('hb-lantiao-02', '\u54c8\u82cf-\u84dd\u8c03\u0030\u0032', 'hb-lantiao-02.cube'),
    ('hb-lantiao-03', '\u54c8\u82cf-\u84dd\u8c03\u0030\u0033', 'hb-lantiao-03.cube'),
]
PHOCUS_SLOTS = [
    ('hb-standard', '\u54c8\u82cf-\u6807\u51c6', False, 1.50),
    ('hb-nature', '\u54c8\u82cf-\u81ea\u7136', True, 1.65),
]


def read_cube(path):
    size = None
    vals = []
    dmin = [0.0] * 3
    dmax = [1.0] * 3
    for line in open(path, encoding='utf-8', errors='replace'):
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        p = s.split()
        h = p[0].upper()
        if h == 'LUT_3D_SIZE':
            size = int(p[1]); continue
        if h == 'DOMAIN_MIN':
            dmin = [float(x) for x in p[1:4]]; continue
        if h == 'DOMAIN_MAX':
            dmax = [float(x) for x in p[1:4]]; continue
        if h == 'TITLE':
            continue
        if len(p) == 3:
            vals.append((float(p[0]), float(p[1]), float(p[2])))
    return size, dmin, dmax, vals


def sample(size, dmin, dmax, vals, rgb):
    den = size - 1
    f = []
    for i in range(3):
        span = dmax[i] - dmin[i]
        t = (rgb[i] - dmin[i]) / span if abs(span) > 1e-9 else 0.0
        f.append(min(1.0, max(0.0, t)) * den)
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


def make_lantiao(path, adobe_roundtrip=True):
    size, dmin, dmax, vals = read_cube(path)

    def tf(x):
        if adobe_roundtrip:
            lin = [srgb_to_linear(c) for c in x]
            ad = mat_vec(M_SRGB_ADRGB, lin)
            code = [min(1.0, max(0.0, c)) ** (1.0 / ADRGB_GAMMA) for c in ad]
        else:
            code = list(x)
        o = sample(size, dmin, dmax, vals, code)
        if adobe_roundtrip:
            olin = [max(0.0, c) ** ADRGB_GAMMA for c in o]
            s = mat_vec(M_ADRGB_SRGB, olin)
            return [min(1.0, max(0.0, linear_to_srgb(max(0.0, c)))) for c in s]
        return [min(1.0, max(0.0, c)) for c in o]

    return tf


def write_cube(path, title, size, tf):
    with open(path, 'w', encoding='ascii', newline=chr(10)) as f:
        f.write('TITLE ' + chr(34) + title + chr(34) + chr(10))
        f.write('# INPUT_COLORSPACE sRGB display (gamma encoded)' + chr(10))
        f.write('# OUTPUT_COLORSPACE sRGB display' + chr(10))
        f.write('# Derived from a Lightroom Export LUT preset (AdobeRGB1998),' + chr(10))
        f.write('# converted to the sRGB display domain - see build_hasselblad_pack_v4.py' + chr(10))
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
    print('--- AdobeRGB round trip vs direct application (preset 01) ---')
    p1 = LANTIAO + '/hb-lantiao-01.cube'
    d = make_lantiao(p1, True)
    dr = make_lantiao(p1, False)
    for c in [[0.5, 0.5, 0.5], [0.75, 0.55, 0.45], [0.2, 0.5, 0.8], [0.05, 0.05, 0.05]]:
        print('   ', c, 'roundtrip', ['%.4f' % v for v in d(c)], 'direct', ['%.4f' % v for v in dr(c)])
    print()
    inputs = []
    for ident, name, nature, kchroma in PHOCUS_SLOTS:
        tf, expo = v3.make_creative(nature, kchroma)
        print('=== %s (%s) exposure %.4f' % (ident, name, expo))
        diagnose(name, tf)
        cube = os.path.join(WORK, 'hb_%s.cube' % ident)
        write_cube(cube, 'Hasselblad creative (display domain) ' + ident, v3.CUBE_SIZE, tf)
        z = os.path.join(WORK, 'hb_%s.zvelook' % ident)
        run([PY, '-B', TOOL, 'convert-cube', '-i', cube, '-o', z, '--id', ident, '--name', name])
        inputs.append(z + ':' + name)
    for ident, name, src in LANTIAO_SLOTS:
        path = LANTIAO + '/' + src
        if not os.path.isfile(path):
            print('MISSING PRESET:', path)
            raise SystemExit(3)
        tf = make_lantiao(path, True)
        print('=== %s (%s) AdobeRGB round trip' % (ident, name))
        diagnose(name, tf)
        cube = os.path.join(WORK, 'hb_%s.cube' % ident)
        write_cube(cube, 'Hasselblad Lan Diao (display domain) ' + ident, v3.CUBE_SIZE, tf)
        z = os.path.join(WORK, 'hb_%s.zvelook' % ident)
        run([PY, '-B', TOOL, 'convert-cube', '-i', cube, '-o', z, '--id', ident, '--name', name])
        inputs.append(z + ':' + name)
    out_bin = os.path.join(HB, 'hasselblad-5.bin')
    run([PY, '-B', TOOL, 'pack', '-o', out_bin] + inputs)
    print(run([PY, '-B', TOOL, 'inspect', out_bin]))
    print('bin bytes:', os.path.getsize(out_bin))


if __name__ == '__main__':
    main()
