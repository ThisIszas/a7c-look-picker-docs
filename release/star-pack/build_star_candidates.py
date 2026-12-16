# -*- coding: utf-8 -*-
"""Candidate pack v2: isolate the constant chroma-coefficient offset.

  A 原样        control (known pink on camera)
  B 上游中性    coef = (-32,-32,-32,-32,128,128,128,128)   <- the actual fix
  C 原生富士CC  coef copied from upstream native Classic Chrome
  D 原厂ST      coef copied from upstream native Sony ST
  E 矩阵单位    matrix forced to identity
  F 原厂色调    gamma96 forced back to the stock curve
  G 网格交换    the two grid channels swapped
  H 原生富士CC  upstream native recipe (visual reference)
"""
import importlib.util, sys
from pathlib import Path

REPO = Path(r'D:\\A7C项目开发\\a7c-emulator-lab')
spec = importlib.util.spec_from_file_location('pack', str(REPO / 'tools' / 'a7c_pack_lut_bundle.py'))
P = importlib.util.module_from_spec(spec); spec.loader.exec_module(P)

ZVC = REPO / 'release' / 'v5.0-payload' / 'ZVC'
star = P.inspect_bundle((ZVC / '星星推荐-8款.bin').read_bytes())
fuji = P.inspect_bundle((ZVC / '富士-12款.bin').read_bytes())
sony = P.inspect_bundle((ZVC / '索尼-10款.bin').read_bytes())
cc1 = [l for l in star['looks'] if l['name'] == '富士CC1'][0]
native = [l for l in fuji['looks'] if l['name'] == 'Classic Chrome'][0]
st = [l for l in sony['looks'] if l['id'] == 'zv1m2-st'][0]
REF_T = [-32, -32, -32, -32, 128, 128, 128, 128]

def rec_of(src, rid, name, **over):
    r = dict(src)
    r['id'] = rid
    r['name'] = name
    r.update(over)
    return r

V = []
V.append(rec_of(cc1, 'cc1-a-asis', '候选A原样'))
V.append(rec_of(cc1, 'cc1-b-coefref', '候选B上游中性', coef=list(REF_T)))
V.append(rec_of(cc1, 'cc1-c-coefcc', '候选C原生CC系数', coef=list(native['coef'])))
V.append(rec_of(cc1, 'cc1-d-coefst', '候选D原厂ST系数', coef=list(st['coef'])))
V.append(rec_of(cc1, 'cc1-e-matI', '候选E矩阵单位', matrix=[1024,0,0,0,1024,0,0,0,1024]))
V.append(rec_of(cc1, 'cc1-f-gstock', '候选F原厂色调', gamma96=list(P.STOCK_GAMMA96)))
sw = []
for w in cc1['grid405']:
    sw.append(((w & 0x7F) << 16) | ((w >> 8) & 0x7F) << 8 | ((w >> 16) & 0x7F))
V.append(rec_of(cc1, 'cc1-g-gridswap', '候选G网格交换', grid405=sw))
V.append(rec_of(native, 'cc1-h-native', '候选H原生富士CC'))

def to_recipe(r):
    return {
        'schema': 'zve10-look/1', 'id': r['id'], 'name': r['name'], 'revision': 1,
        'matrix': list(r['matrix']), 'coef': list(r['coef']), 'gamma96': list(r['gamma96']),
        'grid_enabled': bool(r['grid_enabled']), 'grid405': list(r['grid405']),
    }

packed = P.pack_bundle([to_recipe(r) for r in V])
out = REPO / 'release' / 'star-pack' / 'star-cand-8.bin'
out.write_bytes(packed)
print('wrote', out, out.stat().st_size, 'bytes')
for lk in P.inspect_bundle(packed)['looks']:
    print('   %-16s %-14s coef=%s' % (lk['id'], lk['name'], lk['coef']))

# also build the corrected full star pack (coef fixed on every look)
fixed = []
for lk in star['looks']:
    r = dict(lk)
    r['coef'] = list(REF_T)
    fixed.append(to_recipe(r))
fp = REPO / 'release' / 'star-pack' / 'star-8-coefref.bin'
fp.write_bytes(P.pack_bundle(fixed))
print('wrote', fp, fp.stat().st_size, 'bytes')
