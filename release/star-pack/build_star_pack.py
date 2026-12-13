# -*- coding: utf-8 -*-
# Build a ZVLOOK01 pack from every .cube in a presets folder.
#
# The folder is the source of truth: drop more .cube files in and re-run, the pack
# grows.  Each .cube is probed first (cube size, colour space declaration, neutral
# axis) so that a log->display transform is never silently applied as if it were a
# display-domain creative LUT.
#
# Current source folder: D:/调色预设/星星推荐
import importlib.util
import json
import os
import subprocess

REPO = 'D:/A7C\u9879\u76ee\u5f00\u53d1/a7c-emulator-lab'
OUT = REPO + '/release/star-pack'
WORK = OUT + '/build'
TOOL = REPO + '/tools/a7c_pack_lut_bundle.py'
PY = REPO + '/.venv/Scripts/python.exe'
SRC = 'D:/\u8c03\u8272\u9884\u8bbe/\u661f\u661f\u63a8\u8350'
CUBE_SIZE = 33

spec = importlib.util.spec_from_file_location('hbv4', REPO + '/release/hasselblad-pack/build_hasselblad_pack_v4.py')
v4 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v4)

read_cube = v4.read_cube
sample = v4.sample
srgb_to_linear = v4.srgb_to_linear
linear_to_srgb = v4.linear_to_srgb
mat_vec = v4.mat_vec
M_SRGB_ADRGB = v4.M_SRGB_ADRGB
M_ADRGB_SRGB = v4.M_ADRGB_SRGB
ycc = v4.ycc
luma = v4.luma


def display_name(stem, used):
    name = stem.split('@')[0].strip()
    while name and len(name.encode('utf-8')) > 31:
        name = name[:-1]
    base = name
    i = 2
    while name in used:
        suf = '-' + str(i)
        name = base[:31 - len(suf)] + suf
        i += 1
    used.add(name)
    return name


def probe(path):
    size, dmin, dmax, vals = read_cube(path)
    ramp = []
    for i in range(size):
        t = i / (size - 1.0)
        o = sample(size, dmin, dmax, vals, [t, t, t])
        ramp.append((t, o[0]))
    mid = [abs(o - t) for t, o in ramp if 0.3 <= t <= 0.7]
    dev = sum(mid) / len(mid) if mid else 1.0
    kind = 'display' if dev < 0.12 else 'LOG?'
    return size, dmin, dmax, vals, ramp, dev, kind


def make_display(size, dmin, dmax, vals, adobe=False):
    def tf(x):
        if adobe:
            lin = [srgb_to_linear(c) for c in x]
            ad = mat_vec(M_SRGB_ADRGB, lin)
            code = [min(1.0, max(0.0, c)) ** (1.0 / 2.2) for c in ad]
            o = sample(size, dmin, dmax, vals, code)
            olin = [max(0.0, c) ** 2.2 for c in o]
            s = mat_vec(M_ADRGB_SRGB, olin)
            return [min(1.0, max(0.0, linear_to_srgb(max(0.0, c)))) for c in s]
        o = sample(size, dmin, dmax, vals, x)
        return [min(1.0, max(0.0, c)) for c in o]
    return tf


def write_cube(path, title, size, tf):
    with open(path, 'w', encoding='ascii', newline=chr(10)) as f:
        f.write('TITLE ' + chr(34) + title + chr(34) + chr(10))
        f.write('# INPUT_COLORSPACE sRGB display (gamma encoded)' + chr(10))
        f.write('# OUTPUT_COLORSPACE sRGB display' + chr(10))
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
        print((p.stdout or '')[-1200:])
        print((p.stderr or '')[-1200:])
        raise SystemExit(1)
    return p.stdout or ''


def main():
    os.makedirs(WORK, exist_ok=True)
    files = sorted(f for f in os.listdir(SRC) if f.lower().endswith('.cube'))
    others = sorted(f for f in os.listdir(SRC) if not f.lower().endswith('.cube'))
    print('source', SRC)
    print('  .cube files:', len(files), '| other files (not convertible here):', len(others))
    for f in others:
        print('    skip', f)
    used = set()
    inputs = []
    for f in files:
        path = SRC + '/' + f
        size, dmin, dmax, vals, ramp, dev, kind = probe(path)
        stem = os.path.splitext(f)[0]
        name = display_name(stem, used)
        print(' ', f)
        print('     cube size', size, '| domain', dmin, dmax, '| neutral mid deviation %.3f' % dev, '| kind', kind)
        print('     ramp', ' '.join('%.2f->%.3f' % (t, o) for t, o in ramp[::max(1, len(ramp) // 8)]))
        if kind != 'display':
            print('     !! NOT a display-domain LUT - needs the log->display composition, skipped')
            continue
        tf = make_display(size, dmin, dmax, vals, adobe=False)
        ident = 'star-' + str(len(inputs) + 1)
        cube = os.path.join(WORK, 'star_%s.cube' % ident)
        write_cube(cube, 'Star recommend ' + ident, CUBE_SIZE, tf)
        z = os.path.join(WORK, 'star_%s.zvelook' % ident)
        run([PY, '-B', TOOL, 'convert-cube', '-i', cube, '-o', z, '--id', ident, '--name', name])
        inputs.append(z + ':' + name)
        print('     ->', ident, name)
    if not inputs:
        print('nothing to pack')
        return
    out_bin = os.path.join(OUT, 'star-%d.bin' % len(inputs))
    run([PY, '-B', TOOL, 'pack', '-o', out_bin] + inputs)
    print(run([PY, '-B', TOOL, 'inspect', out_bin]))
    print('bin:', out_bin, os.path.getsize(out_bin), 'bytes,', len(inputs), 'slots')
    print('manifest line: %d slots -> "%s"' % (len(inputs), '\\u661f\\u661f\\u63a8\\u8350-' + str(len(inputs)) + '\\u6b3e.bin'))


if __name__ == '__main__':
    main()
