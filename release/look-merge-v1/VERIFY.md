# 滤镜合并 v3 产物校验报告

生成时间：2026-12-13。覆盖 `release/look-merge-v1/` 下的两个产物。

## 1. 产物清单

| 文件 | 字节 | sha256 | 说明 |
| --- | --- | --- | --- |
| `a7c-look-merged-18.bin` | 38832 | `c2918b7b3a70574ae6f1cffed82ec5b7e9261adbb27af28e0c7b3e1159b6c705` | ZVLOOK01 v1 / 18 槽；配方 = `r6-final`（胶片向 18 条）+ slot1/slot2 换上游 `sony-fl2w/sony-fl3w`（Warm 版）；**显示名 = 我们的通俗简称表** |
| `LookPicker.mod` | 63044 | `35025853d06635bac8f441e28522862b6b3043edf8f7e0c476b32f4b9f3d5eaa` | v3：**内置 18 档整体替换为我们的 18 档**（配方 + 名字 + 顺序），从上游原件重建 |

上游原件参照：`sony-a7c-open-plugin/release/v0.3-sd-boot/sd_card_files/mods/LookPicker.mod`，63044 B，sha256 `632d42c519ba745e2730820804dafed18484539eed554f9cce405d410b3256ff`。
历史版本：v1（仅改名字表）`6f1ab380…`；v2（内置档换我们的配方，名字用正式片名）`ca1c45b8…`。两者都在 git 历史里。

## 2. 命名依据（本轮最关键的一步）

作者 GitHub = `harrisonzhenghanyu-web/a7c-look-picker`（本地 `a7c-look-v3` 是其 clone）。里面有**两套**命名：

- `src/short_names.h`（提交 `d7a27b5`，“V3.2 新增通俗简称表”）——作者给的「原名 / 通俗简称」表，按档 id 查；
  `README.md`「当前机身激活的是 `r6-final.bin`…面板显示中文短名」。
- `packages/names-default-18.tsv`——另一套（`default-18.bin` 内置 18 身份体系的中文名，与胶片向 18 不同源）。

v3 采用前者，顺序 = 胶片向包的槽位顺序：

```
FL / FL2 / FL3 / IN / PT / 富士 Pro（标准）/ 富士 CC / 富士 NC / 富士 RA / 富士 NN /
富士 AC（黑白）/ GR 正片 / GR 负片 / 徕卡 M9 / 柯达 Portra400 / 柯达 Gold200 /
柯达 2383 / CineStill 800T
```

内置 18 档与 `/ZVC/` 合并包**用同一套名字**，两个列表命名一致。

## 3. mod 内置包布局

```
0x656C + i*2048,  i = 0..17
  +0   u32 slot_index
  +4   u32 1
  +8   9 x i16  matrix
  +28  8 x i16  coef
  +44  96 x u32 gamma96
  +428 405 x u32 grid405
```

我们 ZVLOOK01 记录的 `rec[112:2152]` 正好 2040 B，整段写入内置记录的 `[8:2048]`。

## 4. 复验结果

| 检查 | 结果 |
| --- | --- |
| 原始布局自检（slot 头 / gamma 单调 / matrix 量级） | 18/18 PASS |
| 内置记录 `[8:2048]` ≡ 包记录 `[112:2152]` | 18/18 字节级 PASS |
| 18 条显示名 = 简称表 | 18/18 PASS |
| `[slot][1]` 头未动 | PASS |
| SMOD FNV（代码段 `[108, 62828)`）重算与头部字段一致 | PASS（`1813ebd8`） |
| 包 18 条 record CRC32 + 文件 CRC32 | PASS |
| 包的配方字节未变（仅 name/CRC 变） | PASS |
| 与上游原件逐字节差分 | 22276 B，集中在名字表 + 18 条记录 + FNV 字段，**非法差分 0 B** |

## 5. 写卡与上机

卡目前在机身里，需转回读卡器后写：

- `F:/mods/LookPicker.mod` 覆盖为 v3（sha `35025853…`）；
- `F:/ZVC/a7c-look-merged-18.bin` 覆盖为新包（sha `c2918b7b…`）；
- 卡上 `LookPicker.mod.upstream.bak`（上游原件）保留，可一键回滚。

写后从卡上读回重做 FNV + 18 条记录 + 18 条名字 + 包 CRC 复验。
上机验收：拔电池静置 30 s 冷启动 → 开机等 10–20 s → 按 `MENU` → `Mods` 页 → 核对内置 18 档的名字与顺序。

## 6. 残留风险

1. **全角括号字形**：简称里的 `（标准）`、`（黑白）`与 v3 仓 `ISSUES.md` V3-021 同一未结项（机身字体全角括号是否齐全）。若显示为方框/空白，回退方案：去括号（如 `富士 Pro 标准`）。
2. 包的 `name` 字段已改为简称，正式片名不再存在于包内（v2 包在 git 历史里）。
3. 内置记录之前 104 B 的上游 18 项 `u32` 表（疑为每档调参初值）本轮未改。
