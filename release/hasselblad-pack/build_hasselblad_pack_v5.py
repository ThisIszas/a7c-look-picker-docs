# -*- coding: utf-8 -*-
# Build the Hasselblad pack (v5): 5 looks.
#
#   hb-standard / hb-nature : the Phocus rendering path (see build_hasselblad_pack_v3.py)
#   hb-lantiao-01/02/03      : the 'Hasselblad blue' film presets exported from
#                             Lightroom by the Export LUT plugin (32^3, AdobeRGB1998).
#                             They are display-domain creative LUTs, so they are
#                             used as they are; the only added step is the
#                             AdobeRGB -> sRGB round trip.
#
# Source of the presets: D:/调色预设/哈苏蓝/ (the owner's own folder), so this
# script needs no copy of the third-party .cube inside the repository.
import importlib.util
import os
import re
import subprocess

REPO = 'D:/A7C\u9879\u76ee\u5f00\u53d1/a7c-emulator-lab'
HB = REPO + '/release/hasselblad-pack'
WORK = HB + '/build'
TOOL = REPO + '/tools/a7c_pack_lut_bundle.py'
PY = REPO + '/.venv/Scripts/python.exe'
SRC = 'D:/\u8c03\u8272\u9884\u8bbe/\u54c8\u82cf\u84dd'
KEEP = [1, 2, 3]
CUBE_SIZE = 33


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


v3 = load('hbv3', HB + '/build_hasselblad_pack_v3.py')
v4 = load('hbv4', HB + '/build_hasselblad_pack_v4.py')

read_cube = v4.read_cube
sample = v4.sample
srgb_to_linear = v4.srgb_to_linear
linear_to_srgb = v4.linear_to_srgb
mat_vec = v4.mat_vec
M_SRGB_ADRGB = v4.M_SRGB_ADRGB
M_ADRGB_SRGB = v4.M_ADRGB_SRGB
ADRGB_GAMMA = v4.ADRGB_GAMMA

PHOCUS_SLOTS = [
    ('hb-standard', '\u54c8\u82cf-\u6807\u51c6', False, 1.50),
    ('hb-nature', '\u54c8\u82cf-\u81ea\u7136', True, 1.65),
]


def make_lantiao(path):
    size, dmin, dmax, vals = read_cube(path)

    def tf(x):
        lin = [srgb_to_linear(c) for c in x]
        ad = mat_vec(M_SRGB_ADRGB, lin)
        code = [min(1.0, max(0.0, c)) ** (1.0 / ADRGB_GAMMA) for c in ad]
        o = sample(size, dmin, dmax, vals, code)
        olin = [max(0.0, c) ** ADRGB_GAMMA for c in o]
        s = mat_vec(M_ADRGB_SRGB, olin)
        return [min(1.0, max(0.0, linear_to_srgb(max(0.0, c)))) for c in s]
    return tf


def write_cube(path, title, size, tf):
    with open(path, 'w', encoding='ascii', newline=chr(10)) as f:
        f.write('TITLE ' + chr(34) + title + chr(34) + chr(10))
        f.write('# INPUT_COLORSPACE sRGB display (gamma encoded)' + chr(10))
        f.write('# OUTPUT_COLORSPACE sRGB display' + chr(10))
        f.write('# Derived from a Lightroom Export LUT preset (AdobeRGB1998),' + chr(10))
        f.write('# converted to the sRGB display domain - see build_hasselblad_pack_v5.py' + chr(10))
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


def emit(ident, name, tf):
    cube = os.path.join(WORK, 'hb_%s.cube' % ident)
    write_cube(cube, 'Hasselblad (display domain) ' + ident, CUBE_SIZE, tf)
    z = os.path.join(WORK, 'hb_%s.zvelook' % ident)
    run([PY, '-B', TOOL, 'convert-cube', '-i', cube, '-o', z, '--id', ident, '--name', name])
    return z + ':' + name


def main():
    os.makedirs(WORK, exist_ok=True)
    picks = {}
    for f in sorted(os.listdir(SRC)):
        if not f.lower().endswith('.cube'):
            continue
        m = re.search(r'-(\d+)(?: @[^@]*)?\.cube$', f)
        if not m:
            continue
        idx = int(m.group(1))
        if idx in KEEP:
            picks[idx] = f
    print('presets to use:', sorted(picks))
    inputs = []
    for ident, name, nature, kchroma in PHOCUS_SLOTS:
        tf, expo = v3.make_creative(nature, kchroma)
        print('=== %s (%s) exposure %.4f' % (ident, name, expo))
        inputs.append(emit(ident, name, tf))
    for idx in KEEP:
        ident = 'hb-lantiao-%02d' % idx
        name = '\u54c8\u82cf-\u84dd\u8c03%02d' % idx
        inputs.append(emit(ident, name, make_lantiao(SRC + '/' + picks[idx])))
        print('   ', ident, name)
    out = os.path.join(HB, 'hasselblad-5.bin')
    run([PY, '-B', TOOL, 'pack', '-o', out] + inputs)
    print(run([PY, '-B', TOOL, 'inspect', out]))
    print('bin:', out, os.path.getsize(out), 'bytes,', len(inputs), 'slots')


if __name__ == '__main__':
    main()
