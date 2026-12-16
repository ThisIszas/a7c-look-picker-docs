# -*- coding: utf-8 -*-
"""Patch the static chroma coefficients of our cube-derived packs to the
upstream neutral reference and refresh every affected manifest.

Only the 16 coef bytes per record change; matrix, gamma96 and grid405 are
copied verbatim, and both the per-record CRC32 and the file CRC32 are
recomputed by the packer.
"""
import hashlib, importlib.util, shutil, sys
from pathlib import Path

REPO = Path(r'D:\\A7C项目开发\\a7c-emulator-lab')
spec = importlib.util.spec_from_file_location('pack', str(REPO / 'tools' / 'a7c_pack_lut_bundle.py'))
P = importlib.util.module_from_spec(spec); spec.loader.exec_module(P)

REF_T = [-32, -32, -32, -32, 128, 128, 128, 128]
PACKS = ['星星推荐-8款.bin', '哈苏-5款.bin', '阿莱-2款.bin']
DIRS = [REPO / 'release' / 'v5.0-payload' / 'ZVC',
        REPO / 'release' / 'v0.3-sd-boot' / 'sd_card_files' / 'ZVC']

def patch(src: Path, dst: Path):
    looks = P.inspect_bundle(src.read_bytes())['looks']
    recs = []
    changed = 0
    for lk in looks:
        new = {'schema': 'zve10-look/1', 'id': lk['id'], 'name': lk['name'], 'revision': 1,
               'matrix': list(lk['matrix']), 'coef': list(REF_T), 'gamma96': list(lk['gamma96']),
               'grid_enabled': bool(lk['grid_enabled']), 'grid405': list(lk['grid405'])}
        if list(lk['coef']) != REF_T:
            changed += 1
        recs.append(new)
    blob = P.pack_bundle(recs)
    dst.write_bytes(blob)
    return changed, len(looks), hashlib.sha256(blob).hexdigest()

def sha(p: Path):
    return hashlib.sha256(p.read_bytes()).hexdigest()

manifest_touch = {}
for d in DIRS:
    for name in PACKS:
        src = d / name
        if not src.is_file():
            print('MISSING', src); continue
        before = sha(src)
        changed, total, after = patch(src, src)
        print('%-22s %d/%d looks patched  %s -> %s' % (name, changed, total, before[:12], after[:12]))
        manifest_touch.setdefault(str(d), []).append(name)

print()
print('refreshing manifests')
TOUCH = {
    REPO / 'release' / 'v5.0-payload': PACKS,
    REPO / 'release' / 'v0.3-sd-boot': PACKS + ['a7c_pack_lut_bundle.py'],
    REPO / 'release' / 'beta-stage1-ram': ['a7c_pack_lut_bundle.py'],
}
for base, rels in TOUCH.items():
    man = base / 'MANIFEST.sha256'
    lines = man.read_text(encoding='utf-8').splitlines()
    out = []
    n = 0
    for line in lines:
        s = line.strip()
        if not s:
            out.append(line); continue
        parts = s.split(None, 1)
        if len(parts) != 2:
            out.append(line); continue
        old_h, rel = parts[0], parts[1].strip().lstrip('*')
        if rel in rels:
            p = base / rel
            new_h = sha(p)
            if new_h != old_h:
                n += 1
                out.append(new_h + '  ' + rel)
                continue
        out.append(line)
    man.write_text('\n'.join(out) + '\n', encoding='utf-8', newline='\n')
    print('  %-34s %d lines updated' % (str(base.relative_to(REPO)), n))
