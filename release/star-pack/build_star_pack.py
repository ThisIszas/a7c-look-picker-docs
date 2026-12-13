# -*- coding: utf-8 -*-
# Build the "star recommend" ZVLOOK01 pack from the user's exported .cube presets.
#
# Rules (see docs/V5.0-立项调查.md section 42.38):
#   * duplicates are detected by comparing the sampled 11^3 lattice, not by the
#     file hash: the same preset is exported at 25^3 and at 33^3 and the two
#     files differ byte-wise while carrying the same curve.
#   * a file whose shadows are crushed to zero (neutral ramp f(0.15) ~ 0 and
#     f(0.18) ~ 0) is a log -> display grade, not a display-domain creative LUT
#     (the 42.34 trap); such a file is reported and rejected.
#   * the highest resolution copy of an accepted group wins.
#   * display names are normalised, de-duplicated and capped at 31 UTF-8 bytes.
import importlib.util
import os
import subprocess

REPO = 'D:/A7C\u9879\u76ee\u5f00\u53d1/a7c-emulator-lab'
OUT = REPO + '/release/star-pack'
WORK = OUT + '/build'
TOOL = REPO + '/tools/a7c_pack_lut_bundle.py'
PY = REPO + '/.venv/Scripts/python.exe'
SRCS = [('new', 'D:/\u8c03\u8272\u9884\u8bbe/\u661f\u661f\u63a8\u8350cube'),
        ('old', 'D:/\u8c03\u8272\u9884\u8bbe/\u661f\u661f\u63a8\u8350')]
CUBE_SIZE = 33
DUP_TOL = 0.004

ALIAS = {
    '\u5bcc\u58ebCCI': '\u5bcc\u58ebCC1',
    '\u5bcc\u58ebCCII': '\u5bcc\u58ebCC2',
    '\u5bcc\u58ebNCI': '\u5bcc\u58ebNC1',
    '\u5bcc\u58ebNCII': '\u5bcc\u58ebNC2',
    '\u5bcc\u58ebNCIII': '\u5bcc\u58ebNC3',
    '\u963f\u6cf0\u52d2': '\u963f\u6cf0\u52d2709',
    '\u67ef\u8fbe\u84dd\u767d5219': '\u67ef\u8fbe\u84dd\u767d',
    '\u9752\u6a59': '\u9752\u6a59',
}

spec = importlib.util.spec_from_file_location('hbv4', REPO + '/release/hasselblad-pack/build_hasselblad_pack_v4.py')
v4 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v4)
read_cube = v4.read_cube
sample = v4.sample


def base_name(stem):
    s = stem.strip()
    if s.startswith('\u9192\u56fe-'):
        s = s[3:]
    s = s.replace(' ', '')
    return s


def display_name(base, used):
    if base in ALIAS:
        s = ALIAS[base]
    else:
        s = base
        for rom, ara in (('III', '3'), ('II', '2'), ('I', '1')):
            if s.endswith(rom):
                s = s[:-len(rom)] + ara
                break
    while len(s.encode('utf-8')) > 31:
        s = s[:-1]
    root = s
    i = 2
    while s in used:
        suf = '-' + str(i)
        s = root[:31 - len(suf)] + suf
        i += 1
    used.add(s)
    return s


def lattice(size, dmin, dmax, vals, n=11):
    out = []
    for b in range(n):
        for g in range(n):
            for r in range(n):
                out.extend(sample(size, dmin, dmax, vals,
                                  [r / (n - 1.0), g / (n - 1.0), b / (n - 1.0)]))
    return out


def group_diff(a, b):
    s = 0.0
    for i in range(len(a)):
        s += abs(a[i] - b[i])
    return s / len(a)


def write_cube(path, title, size, tf):
    with open(path, 'w', encoding='ascii', newline=chr(10)) as f:
        f.write('TITLE ' + chr(34) + title + chr(34) + chr(10))
        f.write('# INPUT_COLORSPACE sRGB display (gamma encoded)' + chr(10))
        f.write('# OUTPUT_COLORSPACE sRGB display' + chr(10))
        f.write('# Derived from a user export LUT preset - see build_star_pack_v2.py' + chr(10))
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
    cands = []
    for tag, d in SRCS:
        if not os.path.isdir(d):
            print('missing source folder:', d)
            continue
        for f in sorted(os.listdir(d)):
            if not f.lower().endswith('.cube'):
                continue
            p = d + '/' + f
            size, dmin, dmax, vals = read_cube(p)
            if size is None or len(vals) != size ** 3:
                print('BAD CUBE', f, size, len(vals))
                continue
            lat = lattice(size, dmin, dmax, vals)
            neut = {}
            for t in (0.05, 0.10, 0.15, 0.18, 0.25, 0.50, 0.90):
                o = sample(size, dmin, dmax, vals, [t] * 3)
                neut[t] = sum(o) / 3.0
            cands.append(dict(tag=tag, file=f, path=p, size=size, lat=lat, neut=neut,
                              base=base_name(os.path.splitext(f)[0])))
    print('candidates:', len(cands))
    groups = []
    for c in cands:
        hit = None
    for c in cands:
        placed = False
        for g in groups:
            if group_diff(c['lat'], g['rep']['lat']) < DUP_TOL:
                g['members'].append(c)
                if c['size'] > g['rep']['size']:
                    g['rep'] = c
                placed = True
                break
        if not placed:
            groups.append(dict(rep=c, members=[c]))
    print('content groups:', len(groups))
    used = set()
    accepted = []
    for g in groups:
        mem = g['members']
        for c in mem:
            n = c['neut']
            crushed = n[0.15] < 0.01 and n[0.18] < 0.02
            c['kind'] = 'log-grade' if crushed else 'display'
        pick = None
        for c in sorted(mem, key=lambda x: -x['size']):
            if c['kind'] == 'display':
                pick = c
                break
        bases = sorted(set(c['base'] for c in mem))
        print('--- group: %s' % ' | '.join(bases))
        for c in mem:
            n = c['neut']
            print('    %-4s %-40s %2d^3  f.05=%.3f f.15=%.3f f.18=%.3f f.25=%.3f f.50=%.3f  %s' % (
                c['tag'], c['file'], c['size'], n[0.05], n[0.15], n[0.18], n[0.25], n[0.50], c['kind']))
        if pick is None:
            print('    !! all copies are log grades - rejected (needs a log->display composition)')
            continue
        name = display_name(pick['base'], used)
        accepted.append((pick, name))
        print('    -> use %s (%s) as %s' % (pick['file'], pick['tag'], name))
    inputs = []
    for i, (c, name) in enumerate(accepted, 1):
        size, dmin, dmax, vals = read_cube(c['path'])
        ident = 'star-%02d' % i
        cube = os.path.join(WORK, 'star_%s.cube' % ident)
        write_cube(cube, 'Star recommend ' + ident, CUBE_SIZE,
                   lambda x, s=size, a=dmin, b=dmax, v=vals: [min(1.0, max(0.0, t)) for t in sample(s, a, b, v, x)])
        z = os.path.join(WORK, 'star_%s.zvelook' % ident)
        run([PY, '-B', TOOL, 'convert-cube', '-i', cube, '-o', z, '--id', ident, '--name', name])
        inputs.append(z + ':' + name)
        print('   packed', ident, name)
    out_bin = os.path.join(OUT, 'star-%d.bin' % len(inputs))
    run([PY, '-B', TOOL, 'pack', '-o', out_bin] + inputs)
    print(run([PY, '-B', TOOL, 'inspect', out_bin]))
    print('bin:', out_bin, os.path.getsize(out_bin), 'bytes,', len(inputs), 'slots')


if __name__ == '__main__':
    main()
