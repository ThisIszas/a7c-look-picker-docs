# 滤镜合并 v2 产物校验报告

生成时间：2026-12-13（本会话）。本报告覆盖 `release/look-merge-v1/` 下的两个产物。

## 1. 产物清单

| 文件 | 字节 | sha256 | 说明 |
| --- | --- | --- | --- |
| `a7c-look-merged-18.bin` | 38832 | `71ed09657eb41d52b07da26e50920c31a8880332023259c3c3e69454220cc948` | ZVLOOK01 v1 / 18 槽；底包 = `r6-final`（胶片向 18 条），slot1/slot2 换为上游 `sony-fl2w/sony-fl3w`（FL2_Warm / FL3_Warm），显示名写回 `FL2` / `FL3` |
| `LookPicker.mod` | 63044 | `ca1c45b86de016337a7625d135fbce60ab63c0c7af143ba49e8475a796d9ea66` | v2：**内置 18 档整体替换为我们的 18 档**（配方 + 名字 + 顺序），从上游原件重建 |

上游原件参照：`sony-a7c-open-plugin/release/v0.3-sd-boot/sd_card_files/mods/LookPicker.mod`，63044 B，sha256 `632d42c519ba745e2730820804dafed18484539eed554f9cce405d410b3256ff`。
上一版（v1，仅改内置名字表）sha256 `6f1ab380885d3adcde569812df5efad3cce1de0ca1242c4f523c3aef15b4f9e3`，已被 v2 取代。

## 2. 合并包 `a7c-look-merged-18.bin`

- 头：`ZVLOOK01` + ver=1 + count=18 + rec_size=2156；文件尾 CRC32 重算 PASS。
- 18 条记录的 record CRC32 逐条重算 PASS；比对底包 `r6-final`：**16 条逐字节 IDENTICAL，仅 slot1/slot2 为 CHANGED**（换成 Warm 版）。
- 槽位顺序 = `r6-final` 原顺序：`FL / FL2 / FL3 / IN / PT / Provia / Classic Chrome / Classic Neg. / Reala Ace / Nostalgic Neg. / Acros / GR Positive Film / GR Negative Film / Leica M9 Standard / Kodak Portra 400 / Kodak Gold 200 / Kodak 2383 / CineStill 800T`。

## 3. `LookPicker.mod` v2

### 3.1 为什么要改 mod

mod 里有两套互不相同的滤镜清单：

1. **内置 18 档**：配方烘在 mod 里（`0x656C` 起 18 条 2048 B 记录），名字在 `0x6100` 起 18 个 24 B 槽（上游名：`Sony ST/PT/NT/FL/FL2/FL3/IN/SH` + 类型子 8 + 理光 2）。
2. **`/ZVC/*.bin` 包**：名字取自包内记录 `name`。

v1 只改了第 1 套的名字表，按「同名身份」与我们包对齐，结果产生 11 个重名且全部错位；且内置 `FL2/FL3` 是日光版、我们包里的是 Warm 版，同名但配方不同。

### 3.2 内置记录布局

```
0x656C + i*2048,  i = 0..17
  +0   u32 slot_index
  +4   u32 1
  +8   9 x i16  matrix
  +28  8 x i16  coef
  +44  96 x u32 gamma96
  +428 405 x u32 grid405
```

我们 ZVLOOK01 记录的 `rec[112:2152]` 正好 2040 B，整段写入内置记录 `[8:2048]`。

### 3.3 复验结果

| 检查 | 结果 |
| --- | --- |
| 原始布局自检（slot 头 / gamma 单调 / matrix 量级） | 18/18 PASS |
| 内置记录 `[8:2048]` ≡ 包记录 `[112:2152]` | 18/18 字节级 PASS |
| 18 条显示名 = 包内 `name` | 18/18 PASS |
| `[slot][1]` 头未动 | PASS |
| SMOD FNV（覆盖代码段 `[108, 62828)`）重算与头部字段一致 | PASS（`e25e8660`） |
| 与上游原件逐字节差分 | 22277 B，集中在名字表 + 18 条记录 + FNV 字段，**非法差分 0 B** |
| 文件长度 / SMOD 头其他字段 | 与上游一致 |

## 4. 写卡与上机

卡目前在机身里，需转回读卡器后写 `F:/mods/LookPicker.mod`（v2），并从卡上读回重做 FNV + 18 条记录 + 18 条名字复验。
卡上 `LookPicker.mod.upstream.bak` 保留上游原件，可一键回滚。
上机验收：拔电池静置 30 s 冷启动 → 开机等 10–20 s → 按 `MENU` → `Mods` 页 → 核对内置 18 档的名字与顺序。

## 5. 残留风险

1. 内置记录之前 104 B 的上游 18 项 `u32` 表（`0x02066025/26/27`）疑为每档调参初值，本轮未改。
2. 记录头部第二个 `u32` 恒为 1，含义未完全定死，本轮未改。
3. `/ZVC/` 上的合并包与内置 18 档内容重复（同为我们的配方），作备用保留。
