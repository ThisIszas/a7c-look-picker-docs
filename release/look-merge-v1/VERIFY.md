# 滤镜合并产物校验报告 look-merge-v1

生成时间: 2026-12-13 02:06:22

## 1. 合并滤镜包 a7c-look-merged-18.bin

- 底包: a7c-look-v3/packages/tuned/r6-final.bin (我们多轮调优的 18 档胶片向)
- FL2/FL3 数据来源: 上游 a7c_extra_11.bin 的 sony-fl2w / sony-fl3w (FL2_Warm / FL3_Warm)
- 显示名: FL2 / FL3 保持我们原名, 不采用上游 FL2_Warm / FL3_Warm 名字
- 其余 16 条: 逐字节取自 r6-final, 未做任何改动

- 大小: 38832 B
- sha256: 71ed09657eb41d52b07da26e50920c31a8880332023259c3c3e69454220cc948
- ZVLOOK01 ver=1 count=18 rec_size=2156
- 文件 CRC32: 5c6715ff  (OK)
- 18 条 record CRC32 逐条复算: PASS

| # | id | 显示名 | rev | 数据来源 |
|---|---|---|---|---|
| 01 | zv1m2-fl | FL | 2 | r6-final 原样 |
| 02 | sony-fl2w | FL2 | 1 | 上游 FL2_Warm |
| 03 | sony-fl3w | FL3 | 1 | 上游 FL3_Warm |
| 04 | zv1m2-in | IN | 3 | r6-final 原样 |
| 05 | zv1m2-pt | PT | 3 | r6-final 原样 |
| 06 | fuji-provia | Provia | 23 | r6-final 原样 |
| 07 | fuji-cc | Classic Chrome | 22 | r6-final 原样 |
| 08 | fuji-nc | Classic Neg. | 22 | r6-final 原样 |
| 09 | fuji-reala | Reala Ace | 22 | r6-final 原样 |
| 10 | fuji-nn | Nostalgic Neg. | 22 | r6-final 原样 |
| 11 | fuji-acros | Acros | 1 | r6-final 原样 |
| 12 | ricoh-gr-pos | GR Positive Film | 3 | r6-final 原样 |
| 13 | ricoh-gr-neg | GR Negative Film | 3 | r6-final 原样 |
| 14 | leica-m9-standard | Leica M9 Standard | 2 | r6-final 原样 |
| 15 | kodak-portra-400 | Kodak Portra 400 | 2 | r6-final 原样 |
| 16 | kodak-gold-200 | Kodak Gold 200 | 2 | r6-final 原样 |
| 17 | kodak-2383 | Kodak 2383 | 2 | r6-final 原样 |
| 18 | cinestill-800t | CineStill 800T | 2 | r6-final 原样 |

## 2. 改名后的 LookPicker.mod

- 大小: 63044 B (与上游一致)
- 上游 sha256: 632d42c519ba745e2730820804dafed18484539eed554f9cce405d410b3256ff
- 本地 sha256: 6f1ab380885d3adcde569812df5efad3cce1de0ca1242c4f523c3aef15b4f9e3
- SMOD v2 头: magic/ver/flags 正常, code_size=62720
- 代码段 FNV-1a 重算结果 == 头内字段: PASS (与 pack_smod.py 同一算法, 且能精确复现上游 0xccd011b4)
- 与上游逐字节差异: 190 字节, 全部落在 18 个名称槽 (0x6100 + i*24) 与 FNV 字段 (0x30..0x33)
- RLC1 重定位尾部: 未改动 (PASS)

| 槽 | 上游显示名 | 改后显示名 |
|---|---|---|
| 01 | Sony ST | Sony ST |
| 02 | Sony PT | PT |
| 03 | Sony NT | Sony NT |
| 04 | Sony FL | FL |
| 05 | Sony FL2 | FL2 |
| 06 | Sony FL3 | FL3 |
| 07 | Sony IN | IN |
| 08 | Sony SH | Sony SH |
| 09 | 经典正片 CC | Classic Chrome |
| 10 | 经典负片 NC | Classic Neg. |
| 11 | 怀旧负片 NN | Nostalgic Neg. |
| 12 | 柔和 Astia | Astia |
| 13 | 鲜艳 Velvia | Velvia |
| 14 | 高反差人像 Hi | PRO Neg. Hi |
| 15 | 标准人像 Std | PRO Neg. Std |
| 16 | 标准 Provia | Provia |
| 17 | 理光正片 | GR Positive Film |
| 18 | 理光负片 | GR Negative Film |

## 3. 重要边界说明

- 改名只动 18 条显示名的字符串. 已逐字节确认: 上游 LookPicker.mod 内不含任何 ZVLOOK01 配方数据 (全文搜不到 zv1m2- / fuji- / ricoh- 等 id 串, 也搜不到上游 default-18 的 matrix+coef 连续字节), 18 档配方来自机身固件内置表. 因此本次改名不改变任何画面配方.
- 配方层面的 FL2/FL3 替换由第 1 节的 bin 包在 Look Picker 的导入页生效.
- 机内导入页第一项 00 内置 18款默认包 是固件内置的, 无法替换; 我们的包以 SD 滤镜包身份加载.

