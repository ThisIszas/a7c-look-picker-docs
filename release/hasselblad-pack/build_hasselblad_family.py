# -*- coding: utf-8 -*-
# Build the two Hasselblad family packs.
#
#   hasselblad-17.bin : the Phocus path (standard / nature) + the Lan Diao
#                        blue-tone presets 01-15
#   lantiao-15.bin     : the Lan Diao blue-tone presets 16-30
#
# Two packs keep the whole Hasselblad family (32 looks) inside the camera
# limit of 12 packs per card, with one slot left over for future work.
#
# Source: D:/调色预设/哈苏蓝 (30 Lightroom Export LUT presets, AdobeRGB1998
# working space).  The AdobeRGB -> sRGB round trip is the same one already
# used by build_hasselblad_pack_v4.py for presets 01-03.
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
        f.write('# converted to the sRGB display domain - see build_hasselblad_family.py' + chr(10))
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
    files = []
    for f in sorted(os.listdir(SRC)):
        if not f.lower().endswith('.cube'):
            continue
        m = re.search(r'-(\d+)(?: @[^@]*)?\.cube$', f)
        if not m:
            print('skip (no index):', f)
            continue
        files.append((int(m.group(1)), f))
    files.sort()
    print('source', SRC, '| presets:', len(files))
    first, second = [], []
    for idx, f in files:
        (first if idx <= 15 else second).append((idx, f))

    inputs = []
    for ident, name, nature, kchroma in PHOCUS_SLOTS:
        tf, expo = v3.make_creative(nature, kchroma)
        print('=== %s (%s) exposure %.4f' % (ident, name, expo))
        inputs.append(emit(ident, name, tf))
    for idx, f in first:
        ident = 'hb-lantiao-%02d' % idx
        name = '\u54c8\u82cf-\u84dd\u8c03%02d' % idx
        inputs.append(emit(ident, name, make_lantiao(SRC + '/' + f)))
        print('   ', ident, name)
    out1 = os.path.join(HB, 'hasselblad-17.bin')
    run([PY, '-B', TOOL, 'pack', '-o', out1] + inputs)
    print(run([PY, '-B', TOOL, 'inspect', out1]))
    print('bin:', out1, os.path.getsize(out1), 'bytes,', len(inputs), 'slots')

    inputs2 = []
    for idx, f in second:
        ident = 'hb-lantiao-%02d' % idx
        name = '\u54c8\u82cf-\u84dd\u8c03%02d' % idx
        inputs2.append(emit(ident, name, make_lantiao(SRC + '/' + f)))
        print('   ', ident, name)
    out2 = os.path.join(HB, 'lantiao-15.bin')
    run([PY, '-B', TOOL, 'pack', '-o', out2] + inputs2)
    print(run([PY, '-B', TOOL, 'inspect', out2]))
    print('bin:', out2, os.path.getsize(out2), 'bytes,', len(inputs2), 'slots')


if __name__ == '__main__':
    main()
