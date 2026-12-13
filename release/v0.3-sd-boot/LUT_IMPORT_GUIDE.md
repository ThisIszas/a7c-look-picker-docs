# SD 卡自定义 LUT 滤镜打包与机内热导入指南（`LookPicker.mod` v2.2.3）

> 仓库主页：**[https://github.com/waisiwei17/sony-a7c-open-plugin](https://github.com/waisiwei17/sony-a7c-open-plugin)**
> 适用固件：**Sony α7C 一代（`ILCE-7C`）原厂 FW `2.00`**（`39119_05.2021111501`）
> 当前状态：**已完成实机真机实测验证**（支持 FAT32 / exFAT 大容量 SD 卡、`libInfraFsys.so` 实时取景只读热导入 + 6 轴硬件级实时微调）

---

## 一、功能特性与原理说明

- **实时取景 + JPG / 视频直出所见即所得**：基于纯 RAM 内核模块 `zvc_fl4.ko` 在 BIONZ X ISP 色彩管线实时生效；**不会写入 `/setting/Backup.bin`**，拔电池 30 秒冷启动即可 100% 恢复原厂态。
- **RAW 保持纯净底片**：导入滤镜仅作用于取景画面、直出 JPG 与视频，同步拍摄的 RAW 仍保留原始传感器数据。
- **支持单包 1～18 款、最多 12 个合集包热切换**：每个 `.bin` 滤镜包可包含 **1 到 18 款**自定义 LUT（文件体积约 `2.1 KiB ～ 38 KiB`），SD 卡 `/ZVC/` 目录最多可扫描显示 **12 个 `.bin` 包**，拍摄中随时秒切或一键还原内置 18 款默认滤镜。

---

## 二、把 `.cube` 3D LUT 转换为 α7C `.bin` 滤镜包

本仓库提供的打包工具 [`tools/a7c_pack_lut_bundle.py`](../tools/a7c_pack_lut_bundle.py)（在独立分发包 `release/beta-stage1-ram/a7c_pack_lut_bundle.py` 内也有同款副本）使用 **Python 3.10+ 纯标准库，零额外依赖**，可把网上下载或自制的开源 `.cube` 3D LUT（常见 17³/33³/64³/65³）转换成 α7C `ZVLOOK01` `.bin` 包。

### 方式 1：一条命令直接打包多个 `.cube`（最常用）

支持通过 `文件路径:机内显示名称` 为每款滤镜设置中文或英文显示名称（最多建议 1–18 款/包）：

```powershell
# 假设你的 .cube 文件在 .\my_luts\ 下，SD 卡在电脑上是 F: 盘
python tools/a7c_pack_lut_bundle.py pack `
  --output F:\ZVC\cinema_pack.bin `
  ".\my_luts\kodak_2383.cube:柯达电影 2383" `
  ".\my_luts\fuji_3513.cube:富士电影 3513" `
  ".\my_luts\amber_teal.cube:琥珀青橙"
```

### 方式 2：从已有 `.bin` 包中挑选混编，或分步微调 `.zvelook` 中间配方

```powershell
# A. 把单个 .cube 先转成可编辑的 JSON 配方 (.zvelook)
python tools/a7c_pack_lut_bundle.py convert-cube `
  --input .\my_luts\portra400.cube `
  --output .\my_luts\portra400.zvelook `
  --id portra400 `
  --name "柯达 Portra 400"

# B. 混合打包：.cube + .zvelook + 已有包中的指定槽位 (#1..#18)
python tools/a7c_pack_lut_bundle.py pack `
  --output F:\ZVC\daily_mix.bin `
  ".\my_luts\portra400.zvelook" `
  ".\my_luts\amber_teal.cube:琥珀日常" `
  ".\other_pack.bin#3:经典正片 CC"
```

### 校验生成的 `.bin` 包（复制上卡前必做）

```powershell
python tools/a7c_pack_lut_bundle.py inspect F:\ZVC\cinema_pack.bin
```

正常会打印类似：
```text
ZVLOOK01 v1 count=3 file_crc32=0x...
  01  id=kodak_2383         grid=1 name=柯达电影 2383
  02  id=fuji_3513          grid=1 name=富士电影 3513
  03  id=amber_teal         grid=1 name=琥珀青橙
```

> **提示**：如使用他人开源发布的 `.cube` LUT（常见 MIT / CC-BY-4.0），分享滤镜包时请在 `/ZVC/CREDITS.txt` 中保留原 LUT 作者署名与许可证。

---

## 三、SD 卡目录结构与命名规则

1. **存放位置**：必须在 SD 卡根目录新建 **`ZVC`** 文件夹，把 `.bin` 包放在其中：
   ```text
   F:\
   ├── DCIM\
   ├── PRIVATE\
   └── ZVC\
       ├── cinema_09.bin
       ├── film_12.bin
       └── CREDITS.txt      （可选，仅记录开源 LUT 出处）
   ```
2. **卡格式与容量兼容**：
   - 同时支持 **FAT32**（含长文件名 LFN）与 **exFAT**（`> 4 GiB` 偏移安全）；
   - 已修复 Linux 3.0.27 `O_LARGEFILE (0x20000)` 大容量卡寻址限制（实机已验证 `32 GB` 以上 SD 卡完全兼容）。
3. **文件名建议**：
   - 文件后缀必须是 **`.bin`**（大小写不敏感，单文件大小须在 `2,180 B ～ 38,832 B` 即 1～18 档范围内）；
   - 同时支持标准 8.3 短文件名（如 `cinema09.bin`）和更长的文件名（如 `cinema_09.bin`）——实机引擎会自动通过索尼 `PrFILE` 返回的 8.3 别名（如 `CINEMA~1.BIN`）回退读取；
   - 如果需要极致兼容各种读卡器与系统，推荐控制在 **8.3 英文数字短名**（如 `film12.bin`、`cine09.bin`），并将中文展示名称写在打包时的 `:显示名称` 参数里。

---

## 四、相机内操作步骤（实时预览 + 导入 + 6 轴微调）

1. 将拷好 `ZVC\*.bin` 的 SD 卡插回 α7C，按教程完成纯 RAM 部署并**拔掉 USB 线**（USB 连接期间实时取景会被原厂挂起）。
2. 按实体 **`MENU`** 键 → 切换到最右侧第 7 页签 **`★ (Mods)`** → 点击或按 `OK` 启动 **`Look Picker`**。
3. 顶部 3 个功能标签切换方式（**触控与物理按键均全支持**）：
   - **`[滤镜]` 页（Live Preview on Scroll）**：
     - `UP` / `DOWN` / 拨轮 / 触控列表行：实时切换滤镜并即时在左侧 62% 取景画面生效；
     - `LEFT` / `RIGHT` / 触控下方滑条：10% ～ 100% 调节强度；
     - 点 **`原片 A/B`**：瞬时按住/切换对比未加滤镜的原厂效果；
     - 在 `[滤镜]`（选中非 `00 关闭` 项）按 **`OK`** 可进入 `[微调]`（在 `[微调]` 按 **`OK`** 确认并收起侧栏）；选中 `00 关闭` 按 `OK` 可直达 `[导入]`，或直接**触控顶部 `[导入]` 标签**。
   - **`[导入]` 页（SD 卡 `/ZVC/` 热导入）**：
     - 第一项固定为 **`00 内置 18款默认包`**（随时可一键还原系统默认 18 档）；
     - 下方列出 SD 卡 `/ZVC/` 中扫描到的所有合法 `ZVLOOK01` `.bin` 包（最多 12 个）；
     - `UP` / `DOWN` / 拨轮 / 点击选中目标包，按 **`OK`**（或再次点击已高亮包）立即校验整包 + 逐条 `CRC32` 并热刷入 `zvc_fl4.ko`；
     - 若刚热插拔 SD 卡需要刷新，在 `[导入]` 页按 **`RIGHT`** 或点击顶部再点一次可触发重扫；
     - 导入完成后自动跳回 `[滤镜]`，顶栏胶囊会显示 `SD 滤镜包` 与实时档位名。
   - **`[微调]` 页（6 轴纯内存硬件调参）**：
     - 实机支持 6 项独立按槽位记忆的硬件调参：**`对比度`**（`-9..+9`）、**`高光`**（`-9..+9`）、**`阴影`**（`-9..+9`）、**`褪色`**（`0..9`）、**`饱和度`**（`-9..+9`）、**`强度`**（`10%..100%`）；
     - 实用技巧：如果开源电影 LUT（例如 **柯达 2383 / 富士 3513**）直出对比度偏浓、暗部死黑，直接在 `[微调]` 把 **`强度` 降到 `60%～80%`**，或把 **`阴影` 提到 `+2～+4`、`对比度` 调到 `-1～-2`**，通常就能得到极其自然的高级电影感。

---

## 五、`ZVLOOK01` 二进制格式规范（开发者参考）

- **文件头（20 字节，小端）**：`magic = "ZVLOOK01"`（8 B）+ `version = 1`（4 B）+ `count = 1..18`（4 B）+ `reserved = 0`（4 B）
- **单条 LUT 记录（`count` × 2,156 字节）**：
  - `look_id[16]`（ASCII 唯一标识）+ `name[24]`（UTF-8 显示名）
  - 2,048 B `zvc_fl4.ko` 4 级硬件管线包：3×3 色彩矩阵 `int16[9]`、8 系数 `coef[8]`、96 点 `gamma96[96]`（10-bit 0..1023）、`5×9×9` Y/Cb/Cr 残差网格 `grid405[405]`（7-bit 有符号偏移）
  - `rec_crc32`（4 B）：本记录前 2,152 字节的标准 IEEE CRC32
- **文件尾（4 字节，小端）**：`file_crc32`，对除最后 4 字节以外的全文件计算标准 CRC32。

---

## 六、屏幕诊断码（`无包 XXXXXXXX`）排错速查

正常在 `[导入]` 页看到你的 `.bin` 包时，不会显示 `无包`。如果因为卡槽未插好或文件夹位置不对出现 `无包 XXXXXXXX`（8 位十六进制），可对照下表一秒定位：

| 屏幕显示诊断码 | 含义 | 排查方法 |
| --- | --- | --- |
| `E10000xx` | 索尼 `Fsys_GetMountDrives()` 掩码 `xx` 无已挂载存储卡 | 确认 SD 卡已正确插入并识别（相机右上角未显示 `NO CARD`），等待 1～2 秒后按 `RIGHT` 重扫 |
| `E2xxxxxx` | `Fsys_FindFirst("A:/ZVC/*")` 返回索尼错误码 `0x80xxxxxx` | SD 卡根目录缺少 **`ZVC`** 文件夹，或文件夹名小写拼写错误 |
| `E3000000` | `/ZVC/` 文件夹存在，但里面没有合法 `.bin` 文件 | 确认里面放的是 `.bin`（且不是空文件或超 38,832 B 的非 `ZVLOOK01` 文件） |
| `D0000001`～`D0000005` | `libInfraFsys.so` 三重指纹校验未匹配 | 固件非 α7C FW `2.00` 或系统库被修改，请核对 `/version.txt == 39119_05.2021111501` |
| `00021005`（旧版） | 早期仅用裸块设备 `/dev/mmca1` 时被 `mmc_drv` 独占返回 `-EIO` (`5`) | 请升级至当前 `LookPicker.mod` v2.2.3（已内置 `libInfraFsys.so` 桥接，彻底解决） |
| `已满8次上限,需重启`（`pack_rst_err`/`pack_swp_err ffffffe4`，即 `-28 / -ENOSPC`） | 预编译 MIT `zvc_fl4.ko` 为防实时取景释放正在读取的 3D 网格内存引发崩溃，内核内硬限制单次开机最多热切换 `hot_grid_banks` **8 次**（见 GitHub Issue #2） | 自 `LookPicker.mod` v2.2.3+ 起重复点击当前已载入的同包不再扣减次数；若已切满 8 次不同包，保留当前包正常拍摄，**关机拔电池重启**即可重置 8 次计数 |

---

> **非商业与署名声明**：本指南及配套工具归属于 **[sony-a7c-open-plugin](https://github.com/waisiwei17/sony-a7c-open-plugin)**（PolyForm Noncommercial License 1.0.0），**严禁任何商业用途**（含打包售卖、收费代装）；引用或二次分发请保留本仓库地址与 `NOTICE`。
