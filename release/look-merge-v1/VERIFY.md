# 滤镜合并 v4 产物校验报告

生成时间：2026-12-13。覆盖 `release/look-merge-v1/` 下的两个产物。

## 1. 产物清单

| 文件 | 字节 | sha256 | 说明 |
| --- | --- | --- | --- |
| `a7c-look-merged-18.bin` | 38832 | `c2918b7b3a70574ae6f1cffed82ec5b7e9261adbb27af28e0c7b3e1159b6c705` | ZVLOOK01 v1 / 18 槽；配方 = `r6-final`（胶片向 18 条）+ slot1/slot2 换上游 `sony-fl2w/sony-fl3w`（Warm 版）；**显示名 = 通俗简称表**。v3→v4 未改动本文件 |
| `LookPicker.mod` | 63044 | `98f4b4738c35ee5670efc8a13a83bb19b6dbbbaa4444913f24b1c48087ed14de` | **v4：内置 18 档按内核包布局逐字段重建**（配方 + 名字 + 顺序），FNV `da75eef5` |

上游原件参照：`sony-a7c-open-plugin/release/v0.3-sd-boot/sd_card_files/mods/LookPicker.mod`，63044 B，sha256 `632d42c519ba745e2730820804dafed18484539eed554f9cce405d410b3256ff`。

版本谱系：v1（仅改名字表）`6f1ab380…`；v2（内置档换我们的配方，名字用正式片名）`ca1c45b8…`；v3（改用简称表）`35025853…` —— **v3 是缺陷版**，内置区字段排布错误，已被真机日志证伪；**v4 = 修正版**。

## 2. v4 修的是什么（根因）

真机日志（`release/beta-stage1-ram/beta_logs/a7c-beta-status-20261213-113834.json` 的 `look_picker.log`）给出的证据链：

```
fd_load_err ffffffea   → -22 EINVAL，内核拒绝内置目录
lp_on 00000000         → 目录为空
fd_beg_err fffffff0    → -16 EBUSY，内核进入 busy 态
sd_scan e4000009       → E1 系列，扫描路径无可用存储卡
```

根因：mod 内置区存的是**内核 2048 B 包**，而 v3 整段搬的是 **ZVLOOK01 记录体**，两者**填充位与系数块位置不同**——记录体是 `matrix / pad2 / coef / gamma / grid`，内核包是 `matrix / coef / pad2 / gamma / grid`。v3 把 16 B 的 coef 写进了 pad 位、把 pad 写进了 coef 位，于是内核 `zvc_adjust_valid` / `zvc_unpack_adjust` 校验失败 → `-22`。

后果链：内置 18 档一条都灌不进内核目录 → 取景没有任何实时色彩变化；目录灌不进去 → 内核转 busy → 导入页报「内核加载失败」。

**v4 的修法**：逐字段搬（不再整段 memcpy），18/18 槽 `pad = 0000`、`coef` 全部落在内核允许值域、gamma 单调不减。配方数值本身没问题（见第 4 节最后一行）。

## 3. mod 内置包布局（v4 依据，内核包格式）

```
0x656C + i*2048,  i = 0..17，结束于 0xF56C（紧接 RLC1）
  +0   u32 slot_index (0..17)
  +4   u32 flags（bit0 = grid_enabled）
  +8   9 x i16  matrix        (±4096)
  +26  8 x i16  coef          (前 4 个 -256..255，后 4 个 0..255)
  +42  2 B    pad = 0x0000    ← 必须为 0
  +44  96 x u32 gamma96       (≤1023，必须单调不减)
  +428 405 x u32 grid1620
```

对照 ZVLOOK01 记录体（2156 B）：`id[0:32] name[32:96] rev[96:100] flags[100:104] pad[104:108] u108[108:112] matrix@112 coef@132 gamma96@148 grid405@532 crc32@2152`。**记录体 ≠ 内核包**，只能逐字段搬（作者 V2 `tools/build_look_elf.py` 与 V3 `docs/02-package-format.md` 均有明文）。

## 4. 复验结果

| 检查 | 结果 |
| --- | --- |
| 18/18 槽 `pad42 = 0000` | PASS |
| 18/18 槽 `coef` 在内核值域 | PASS |
| 18/18 槽 `gamma` ≤1023 且单调不减 | PASS |
| 内置 18 槽 ≡ 独立构建的内核包 | 18/18 字节级 PASS |
| 18 条显示名 = 简称表 = 包内 name | 18/18 PASS |
| SMOD FNV 重算与头部字段一致 | PASS（`da75eef5`） |
| 包 18 条 record CRC32 + 文件 CRC32 | PASS |
| 与上游原件逐字节差分 | 22231 B，集中在名字表 + 18 槽 + FNV 字段，**非法差分 0 B** |
| 配方数值域（我们包 / 上游 `a7c_extra_11.bin` / `default-18-film.bin`） | 三者均 ALL OK → 配方本身无问题，纯属排布问题 |

## 5. 写卡与上机

- `F:/mods/LookPicker.mod` 覆盖为 v4（sha `98f4b473…`）；
- `F:/ZVC/a7c-look-merged-18.bin` 保持原内容（sha `c2918b7b…`，v3/v4 同内容）；
- 卡上 `LookPicker.mod.upstream.bak`（上游原件）保留，可一键回滚。

写后从卡上读回，用 `verify_card_v4.py`（独立于写入脚本）重做：FNV + 18 槽内核包比对 + coef/gamma 值域 + 18 条名字 + 上游差分白名单。

上机验收：拔电池静置 30 s 冷启动 → 开机等 10–20 s → 按 `MENU` → `Mods` → `Look Picker`：核对 18 档名字/顺序 + 取景实时色彩 + FL2/FL3 为 Warm 暖调；再进 `[导入]` 页看能否扫到 `/ZVC/` 包并导入成功。

## 6. 残留风险

1. `sd_scan e4000009`：机身 `/proc/mounts` 无任何 mmc/sd 挂载点（E1 = 无已挂载存储卡），导入页可能仍扫不到包；需真机复测确认是否与 USB service mode 有关。
2. 全角括号字形：简称里的 `（标准）`、`（黑白）`与 v3 仓 `ISSUES.md` V3-021 同一未结项。若显示为方框/空白，回退方案：去括号（如 `富士 Pro 标准`）。
3. mod 内置 18 槽之前 104 B 的上游 `u32` 表（疑为每档调参初值）本轮未改。
4. 内核符号表另有 `staged_catalog` / `hot_grid_banks` / `hot_prepared` 等机制，本轮只保证「用户态灌目录」这条主路走通。
