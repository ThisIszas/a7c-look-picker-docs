# Sony α7C (ILCE-7C) 伪7C 插件 · V5.0 发布说明

> **本发布基于上游** [waisiwei17/sony-a7c-open-plugin](https://github.com/waisiwei17/sony-a7c-open-plugin)
> **许可证**：PolyForm Noncommercial License 1.0.0（严禁任何商业用途）
> **目标机型**：Sony α7C（`ILCE-7C`），原厂固件 **Ver. 2.00**（build `39119_05.2021111501`），**唯一锁定**
> **实测环境**：真机多轮冷启动验收 + 本地 QEMU 仿真 + ARMv7 ABI 门禁 + Unicorn 单测

---

## 〇之先、选哪个包？（**先看这一节，别装错**）

| 你要什么 | 下载哪个包 | 装完重启后还在吗 |
| --- | --- | --- |
| **日常使用（推荐）** | **`a7c-open-plugin-v5.0-sd-boot.zip`** | ✅ **在**。引导壳装在机身 `/setting/a7c_boot/`，每次开机自动生效 |
| 只临时试一下（调试用） | `a7c-open-plugin-v5.0-ram.zip` | ❌ **不在**。纯 RAM 只写 `/tmp_bt` 内存盘，**拔电池 30 秒即彻底清零** |

> ⚠️ **务必先看这条**：`ram.zip` 是**纯 RAM 调试包**，只把载荷写进机身的 1 MiB 内存盘 `/tmp_bt`。
> **关机拔电池 30 秒，这些东西全部消失，第 7 页 `★ (Mods)` 也就没了** —— 这是它的设计（零闪存写入、可 100% 还原原厂），**不是故障**。
> 想让插件**长期留在机身上**（重启后依然有第 7 页），**请下载 `sd-boot.zip`**，用 `install_windows.bat` 选 `[4]` 装一次机身引导壳。
> 引导壳可随时用 `install_windows.bat` 选 `[6]` 彻底卸载回原厂。

---

## 〇、V5.0 重发：修复安装自校验失败

> **本标签已于 2026-12-14 重新发布，包含下述修复。** 如果你手上的 `ram.zip` 是在重发之前下载的，请重新下载并解压到**空目录**再跑 —— 旧包在 `verify-local` 阶段就会中止。

### 症状

下载 `v5.0` 的 `a7c-open-plugin-v5.0-ram.zip` 后执行 `python deploy_a7c_beta.py --mode verify-local`，直接抛异常：

```
RuntimeError: Size mismatch for payloads/02_mods/ScreenCal.mod: got 14056, expected 2308
RuntimeError: Size mismatch for payloads/02_mods/LookPicker.mod: got 63044, expected 64288
```

### 根因

部署器 `deploy_a7c_beta.py` 的 `PayloadSpec` 表钉住了每个载荷的**字节数与 SHA-256**（钉住是故意的：载荷被换掉时要当场发现，而不是悄悄发出去）。但这张表是按**旧构建**同步的，和后来替换进 `payloads/02_mods/` 的新件对不上：

| 文件 | 表里钉的（旧构建） | 包里实际的（当前构建） |
| --- | --- | --- |
| `ScreenCal.mod` | 2,308 B / `04d5867a…` | 14,056 B / `72f8e76f…` |
| `LookPicker.mod` | 64,288 B / `bb96710d…` | 63,044 B / `98f4b473…` |

而 CI 只校验 `MANIFEST.sha256`（它记的是真实文件，所以一直是对的），**没有任何一步把 pin 表和磁盘文件比对**，于是这个坏包一路发到了 Release。

### 这一版改了什么

1. **pin 表按磁盘文件重新同步**（`tools/a7c_sync_payload_hashes.py --apply`），`--mode verify-local` 现在 PASS。
2. **开机链重建**：`a7c-v50.tar` / `a7c-v50-start.sh` / `autoexec.v50.sh` 全部按当前载荷重建（此前 tar 里还是旧件），持久形态装到的也是当前版本。
3. **补齐 RAM 路径缺失的两个模块**：`AspectCrop.mod`（构图裁切）与 `ShutterSound.mod`（快门音效）此前只躺在 `payloads/02_mods/` 和 MANIFEST 里，**从未进部署清单**，纯 RAM 形态下这两项不会出现在机身上。现在两条都进清单，RAM 形态与 SD 卡形态都是完整的 6 个模块。
4. **同步脚本自身修好**：
   - 它重写 MANIFEST 时**先算哈希、后写文件**，所以 MANIFEST 里 `deploy_a7c_beta.py` 自己的哈希永远是旧的；
   - 它的白名单判断用「全文出现过该 sha」，会被 `FLASH_AUTOEXEC_V50_SHA256` 常量行骗过，导致**新开机条目进不了 `FLASH_AUTOEXEC_KNOWN_SHA256`**（持久形态会拒绝覆盖）；
   - 它原本会把 MANIFEST 从 79 条砍到 14 条，现在改成保留原有路径集合、只重算哈希。
5. **新增门禁**：`tests/test_payload_pins.py` 断言「pin 表 ↔ 载荷文件 ↔ tar ↔ loader ↔ 白名单 ↔ MANIFEST」六方一致，并已接进 Release CI；再出现同类不同步会直接让 CI 失败。

### 对使用者的影响

- **持久形态（推荐，日常使用）**：现在会装上全部 6 个模块（此前只有 4 个，构图裁切与快门音效缺失）。
- **纯 RAM 形态（仅调试）**：同样会装上全部 6 个模块，但**重启即失效** —— 它只写 `/tmp_bt` 内存盘，拔电池 30 秒就没了；要长期使用请改用 `sd-boot.zip` 的持久安装。
- **持久形态**：`install-v50-chain` 需要重新执行一次（开机条目变了）。
- 已经在用的老用户不必重装：SD 卡上的 `/ZVC/` 滤镜包保持原样即可。

---

---

## 〇之二、V5.0 二次重发：第 7 页 `Mods` 菜单统一为「全平铺」

> **本标签已再次重新发布，包含下述修复。** 第 7 页 `Mods` 菜单的形态现在**对所有刷库用户完全一致**：一行一个模块、全平铺，没有分组、没有子页。

### 症状

同一个 `v5.0` 发布，有人的第 7 页是**分组的**（顶层是「画面 / 声音 / 操控 / 工具 / 其他」，点进去才看到模块），有人的却是**全平铺**的（顶层直接列出所有模块）。

### 根因：仓库里同时存在**两份第 7 页加载器**

> 下表是**修复前**的状态（已随本版重发消失，保留是为了说明根因）：

| 发布包 | 载荷 | 修复前大小 | 修复前形态 |
| --- | --- | --- | --- |
| `a7c-open-plugin-v5.0-ram.zip` | `payloads/01_loader/core.bin` | 16,080 B | **有分类**（自研框架，带分组） |
| `a7c-open-plugin-v5.0-sd-boot.zip` | `payloads/boot_shell/core.bin` | 13,816 B | **全平铺**（上游 v0.5.0 原件，从未同步我们的框架） |

`core.bin` 就是第 7 页 `Mods` 菜单本体。刷纯 RAM 包的人跑的是我们自研那份（带分组）；走 SD 卡自启链的人跑的是上游原件那份（平铺）——所以两个包的用户看到的界面形态不一样。

### 这一版改了什么

1. **改造 `src/mlv2/core.c`**：删掉分组层级（分组注册、组内子页、`on/total` 计数列、`< Back` 行），第 7 页顶层直接一行一个模块。注册表 `MLV2_REGISTRY[]` 从「分组表」改成「**行顺序 + 中文标签**」两列，仍按文件基名匹配，**不依赖目录布局**。
2. **两个发布包装同一份 loader**：RAM 包与 SD-boot 包的 `core.bin` / `mlv2.req` 现在逐字节相同（`core.bin` 14,964 B，sha256 `95db3be7…`；`mlv2.req` 1,216 B，sha256 `eb695f15…`），无论刷哪个包、无论机身走纯 RAM 还是 SD 卡自启链，第 7 页形态都一致。
3. **规划模块保留占位行**：没装的模块仍然占一行并显示 **`未安装`**，所以整页始终表达 V5.0 的完整规划，而不是「卡上现在有什么」。
4. **模块清单补全**：`AspectCrop.mod`（构图裁切）与 `ShutterSound.mod`（快门音效）此前不在注册表里、会被丢进「其他」组；现在都有独立的中文行标签。
5. **离线验收同步重写**：`tools/test_mods_page.py` 断言改为平铺语义 —— 顶层渲染 `Mods / 滤镜与外观 / 未安装 / 构图裁切 / 未安装 / 对焦包围 / 未安装 / 快门音效 / 未安装 / 屏幕校色 / 未安装 / 菜单触控 / 未安装`，且页面上**不存在**任何分组行、计数列或 `< Back`。

### 对使用者的影响

- **持久形态（推荐）**：请重新下载 `sd-boot.zip`，用 `install_windows.bat` 选 `[4]` 重装一次机身引导壳（新版 loader 与 6 个模块都会写进去），然后**拔电池静置 30 秒以上**冷启动。换 `core.bin` 必须真断电，只拨电源开关不复位 SoC。
  > ⚠️ 有人会问「能不能只把 SD 卡 `/a7c_boot/core.bin` 换掉就行」—— **对绝大多数人不生效**：机身引导壳找 loader 的顺序是「**卡上有 `a7c_boot/` 目录就用卡上的，没有才回退到机身 `/setting/a7c_boot/`**」。普通用户的卡上本来就没有 `a7c_boot/` 目录，所以必须用 `[4]` 装到机身。
- **纯 RAM 形态（仅调试）**：请重新下载 `ram.zip` 并**冷启动**——但请记住它**重启即失效**，只适合一次性验证，不是长期安装。
- 已经在用的老用户**不必重装滤镜包**：`/ZVC/` 滤镜包与 `.mod` 模块都保持原样。

---
## 〇之三、只换加载器：`--mode update-loader` 窄模式（已装引导壳的用户看这里）

> **面向已经装过引导壳、但第 7 页还是旧样式的用户。** 这个模式**只换第 7 页加载器**，不重装、不卸载、不碰 SD 卡。

### 什么时候需要它

| 现象 | 原因 |
| --- | --- |
| 第 7 页 `Mods` 是**分组样式**（顶层是组，点进去才看到模块，底部还有「返回」） | 机身 `/setting/a7c_boot/core.bin` 还是**上游 v0.5.0 那份**（13,816 B），不是 V5.0 的全平铺 loader（14,964 B） |
| 第 7 页和第 6 页**图标长得一样（都是 ★）**、第 6 页图标错乱 | 上游 loader 有「图标自服务」机制，要去 SD 卡找 `ModsTabIcon.rle`，但那个文件从来没人发；找不到图标源就**借第 6 页的图标** |

### 它做什么

- **只写两个文件**：`/setting/a7c_boot/core.bin`（14,964 B）与 `/setting/a7c_boot/mlv2.req`（1,216 B）；
- **不碰** `/etc/ld.so.preload`、**不碰**引导壳其余文件（`a7c_preload.so` / `a7c_bootd.elf` / `mlv2_guard` / `zvc_fl4.ko`）、**不碰** SD 卡、**不加**任何新钩子；
- **写前门禁**：先只读校验机身 `mlv2_guard` 的 SHA-256 必须等于本包那份（`f31dd44b…`），对不上就**中止、一个字节都不写**；
- **写后**逐字节回读校验，并 `chmod` + `sync`。

### 怎么用

```powershell
# install_windows.bat 里选 [7] 也是同一件事
.\.venv\Scripts\python.exe -B deploy_a7c_sd_boot.py --mode update-loader --confirm-install --usb-backend auto
```

> ⚠️ 换 `core.bin` **必须真断电冷启动**：`关机 → 拔电池静置 30 秒以上 → 装回开机`（只拨电源开关不复位 SoC）。开机 10～20 秒后**普通按一下 MENU** 验收第 7 页。

---

## 〇之四、V5.0 三次重发：修好「第 7 页全是『未安装』」

> **本标签已第三次重新发布。** 这一版把**引导壳守护进程也换成了本项目自研那份**，`sd-boot` 包的 6 个模块现在会真的装上。

### 症状

第 7 页 `★ (Mods)` 出来了，形态也对（一行一个模块、没有分组），但 **6 行右边全是「未安装」**，点进去没反应。

### 根因：换了 loader，但没换「搬模块」的那个人

| 组件 | 谁在搬卡上的 `/mods/` |
| --- | --- |
| **上游 v0.5.0 core**（13,816 B） | **core 自己**搬 —— 它走机身 `libInfraFsys.so` 同步（日志 `fsys_sync_ok`） |
| **本项目自研 core**（14,964 B，全平铺） | **不搬** —— 它只扫描 `/mnt/mmca1/mods`、`/media/mmca1/mods`、`/mnt/sd/mods`、`/tmp_bt/mods` 四个挂载点 |
| **上游 bootd**（16,528 B） | **也不搬** —— 机身日志 `A7C_BOOT_OK ... staged=28432` 正好等于 loader 三件套的字节和（13,816 + 1,204 + 13,412），说明它只灌 loader |

⇒ 卡上 `/mods/` 里的 6 个 `.mod` **没有任何组件**把它们搬到 `/tmp_bt/mods`，加载器扫不到 → 6 行全「未安装」。**这与「有没有写卡」无关** —— 卡写了也一样。

### 这一版改了什么

1. **sd-boot 包改发本仓库 clean-room 的引导壳守护进程**（`a7c_bootd.elf` **15,752 B**，sha256 `4266fa63…`；上游原件 16,528 B / `edb3f477…`）。它开机时会把**卡上 `/mods/*.mod` 搬进 `/tmp_bt/mods`** 并写 `sd-managed` 标记，正是自研 core 需要的那条路径（**这一版又修了 exFAT 读卡那一步，见 〇之五**）；
2. **守护进程补了「机身回退」**：优先读卡上 `/a7c_boot/`（上游的热更新通道），**卡上没有就回退机身 `/setting/a7c_boot/`** —— 这样「装在机身」的引导壳也能用（之前 clean-room 版只认卡，必须配卡上 `a7c_boot/` 目录）；
3. **卡读不到时也回退机身载荷**（不再直接放弃）：第 7 页照常出现，只是模块显示「未安装」，不会退化成「第 7 页整个消失」；
4. **新增 `--mode update-bootd` 窄模式**（`install_windows.bat` 选 `[8]`）：**只写** `/setting/a7c_boot/a7c_bootd.elf` 一个文件，写前先只读校验机身 `mlv2_guard` 的 SHA-256（必须 == `f31dd44b…`，不符即中止、一个字节都不写），写后逐字节回读校验。

### 对使用者的影响

- **新装**：照旧用 `install_windows.bat` 选 `[4]` 装引导壳即可 —— 这一版装进去的守护进程就是会搬模块的那份；
- **已经装了旧版引导壳**（第 7 页全是「未安装」）：连电脑后 `install_windows.bat` 选 **`[8]`** 换守护进程，或 `.\.venv\Scripts\python.exe -B deploy_a7c_sd_boot.py --mode update-bootd --confirm-install --usb-backend auto`；**只写一个文件**，不碰 loader、不碰 `/etc/ld.so.preload`、不碰 SD 卡；
- **换完必须真断电冷启动**：`关机 → 拔电池静置 30 秒以上 → 装回开机`，开机 10～20 秒后**普通按一下 MENU** → 第 7 页 6 行应显示模块名而不是「未安装」；
- **卡上仍需有 `mods/`**：6 个 `.mod` 由守护进程从**卡根的 `mods/`** 搬进机身，**没写卡的话守护进程搬不到东西**（`install_windows.bat` 的 `[2]`）；
- **只换 loader 不换守护进程是不行的** —— 两者是一对，缺一不可（这也是为什么第 7 页「形态对了但全未安装」）。

---

## 〇之五、V5.0 四次重发：修好「机身格式化的 SD 卡读不到 `/mods`」

> **本标签已第四次重新发布。** 上一版（〇之四）把「搬模块」的人换成了自研守护进程，但读卡那一步还差一口气：**机身自己格式化的 SD 卡**用的 exFAT 目录项布局和微软标准不同，守护进程认不出来，于是 6 个模块一个也搬不进来。这一版把读卡那一步补上。

### 症状

换完守护进程冷启动，机身日志仍然是：

```
A7C_BOOT_OK mods=0 staged=29592
```

`mods=0` = 守护进程**一个模块都没从卡上读到**。卡是好的 —— 卡上 `mods/` 里 6 个 `.mod` 一个不少；第 7 页形态也对，但 6 行依旧全是「未安装」。

### 根因：exFAT 目录项布局 —— 机身写的那一套和微软标准不是一回事

| 字段 | 微软标准 exFAT | **机身自己写的**（实测） | 上一版解析器取的位置 |
| --- | --- | --- | --- |
| 名字长度 | File 条目 | **Stream 条目 `+0x03`** | `+0x03` ✅ |
| 长度 | Stream 条目 `+0x14`（64 位） | **`+0x08`** | `+0x08`，但**当 64 位读** ❌ |
| 首簇 | Stream 条目 `+0x10` | **`+0x14`** | `+0x14` ✅ |

机身写的目录项在 `+0x0c` 处还有一个非零字（`02 00 00 00`），于是把 `+0x08` 当 64 位读会得到 `0x0000000200080000` 这种巨大数值 → 判定「条目长度非法」→ **把每一个目录条目都丢掉**，连 `/mods` 这个目录都找不到 → `mods=0`。

> **取证（2026-12-15）**：在 PC 侧读卡器上直接抓卡的原始扇区 —— 根目录首扇区在 LBA 33,280（字节 17,039,360），条目序列为 `0x81`（位图集头）/ `0x82`（大小写表）/ `0x85`+`0xC0`+`0xC1`×2（`System Volume Information`）…；`0xC0` 条目确为 `… 19 | b8 ff 00 00 | 00 00 00 00 | 02 00 00 00 | …`。按上面的布局逐条解出的 `/mods/` 里 8 个 `.mod` 的**尺寸与卡上实际文件逐一吻合**（LookPicker 63,044 / AspectCrop 24,336 / FocusBracket 4,064 / ShutterSound 13,732 / ScreenCal 14,056 / MenuTouchFull 5,104 / PsfTable 4,416 / LookPicker.mod.upstream.bak 63,044），每个文件头都是 `SMOD`。

### 这一版改了什么

1. **守护进程的 exFAT 目录项解析器重写**（`src/boot/a7c_sd_fs.h`）：同时认三种布局 —— 微软标准、机身自己写的、以及本项目写卡时用的那套；名字直接从 `0xC1` 条目读到第一个 NUL 为止（不再依赖「名字长度」字段）；长度与首簇按「与 File 条目是否自洽 + 簇号是否落在卷几何范围内」判定，FAT32 分支完全没动；
2. **回归测试**：`tests/test_boot_shell_a7c.py` 新增 `test_unicorn_a7c_bootd_sony_exfat_layout` —— 用「机身同款布局」造一张卡，跑完整条开机链，断言模块被搬进 `/tmp_bt/mods` 且字节数正确；
3. **产物**：`a7c_bootd.elf` 变为 **15,752 B**，sha256 `4266fa63…`（上一版 15,116 B / `e63b470c…`）。**`core.bin` / `mlv2.req` / `mlv2_guard` / `a7c_preload.so` 一个字节都没变** —— 加载器和模块不用重装。

### 对使用者的影响

- **必须再换一次守护进程**：连电脑 → `install_windows.bat` 选 **`[8]`**（或 `--mode update-bootd --confirm-install`），**只写 `/setting/a7c_boot/a7c_bootd.elf` 一个文件**；
- **换完必须真断电冷启动**：`关机 → 拔电池静置 30 秒以上 → 装回开机`，开机 10～20 秒后**普通按一下 MENU** → 第 7 页 6 行应显示模块名；
- **自查**：机身日志 `A7C_BOOT_OK mods=N` 的 N 就是从卡上搬进机身的 `.mod` 个数（写卡写全时是 6）；仍是 `mods=0` 说明卡上确实没有 `/mods/`（回去跑 `[2]` 写卡）。

---

## 一、固件版本要求（先看这条）

本插件**只支持原厂固件 2.00**，版本不匹配时部署器内置的两道版本锁会 **fail-closed 自动中止**，禁止强行修改或跳过。

| 你的机身版本 | 怎么办 |
| --- | --- |
| **2.00**（或已高于 2.00） | 直接用，无需任何操作 |
| **低于 2.00** | **先升级到 2.00**，再安装本插件 |

### 2.00 固件升级包（仅限版本低于 2.00 的机器使用）

- **下载链接**：<https://pan.baidu.com/s/1I6t8eXwyQftyazpzprS-Pw?pwd=8888>
- **提取码**：`8888`
- **说明**：这是 Sony α7C 原厂固件 2.00 的安装包，仅当你机身版本**低于 2.00** 时才需要使用；已经是 2.00 的机器**不要**重复刷写。
- ⚠️ 固件升级会重置相机部分设置，**请先备份个人配置**；升级过程中不要断电、不要拔卡。
- ⚠️ 升级完成后请在机身「关于本机」确认版本号为 **2.00** 再进行插件部署。

---

## 二、V5.0 更新了什么

V5.0 在上游 v0.5.0 的 SD-Boot 底座之上完成。**底座没动，替换的是"内容"**。

### 2.1 ★ 差异化功能：对焦包围浮层（上游没有）

新增独立 SMOD 模块 `FocusBracket.mod`，在原厂菜单第 7 页 `★ (Mods)` 下拉出参数浮层：

| 参数 | 取值 |
| --- | --- |
| 张数 | 1–30 |
| 步进 | 1–30 |
| 延迟 | 毫秒 |
| 拍摄 | 待机 / 拍摄 |

- 真机全流程验收通过：浮层渲染、参数生效、包围序列实际出片。
- 上游 `bionz-x-research` / `a7c-focus-bracket` 均为 MIT，已保留版权声明。
- 模块 sha256 `85bd3001…`，4064 B。

### 2.2 ★ 滤镜包体系：/ZVC/ 从 1 个包扩到 10 个包 / 98 款

这是 V5.0 投入最大的部分。上游只有 1 个扩展包（11 款），我们重建了整条 LUT 流水线。

**卡上最终形态（真机验收通过，导入页顺序 1–10 正确、中文文件名显示正常）**：

> ✅ **公开仓随附的就是全部 10 包 / 98 款**：`release/v5.0-payload/ZVC/` 共 **10 包 / 98 款**，与卡片完全一致，开箱即完整 10 包。

| # | 包名 | 款数 | 来源 |
| --- | --- | --- | --- |
| 1 | 索尼-10款 | 10 | 上游 MIT |
| 2 | 富士-12款 | 12 | 上游 MIT |
| 3 | 徕卡-12款 | 12 | 上游 MIT |
| 4 | 柯达-14款 | 14 | 上游 MIT |
| 5 | 理光-6款 | 6 | 上游 MIT |
| 6 | 索尼理光扩展-11款 | 11 | 上游 open-plugin |
| 7 | 我们的混合-18款 | 18 | 本项目胶片向配方 |
| 8 | **哈苏-5款** | 5 | Phocus 渲染路径（Apache-2.0）+ 蓝调 01/02/03 |
| 9 | **阿莱-2款** | 2 | ARRI Classic 709 + LogC3（社区复刻） |
| 10 | **星星推荐-8款** | 8 | 本项目自建胶片配方 + 阿泰勒709（Apache-2.0） |

**内置 18 档也换成了我们优化过的配方**（`LookPicker.mod` v4，63044 B，sha256 `98f4b473…`），并与 `/ZVC/` 包用同一套简称表。

### 2.3 ★ 新增的三套自建 LUT 包（上游完全没有）

这三套是本项目从零建立的**「显示域创意 LUT」构图方法**，全部经过真机验收：

**① 哈苏包（`hasselblad-5.bin`，5 款）**

来源：`bheesma/V-Log-Alchemy`（Apache-2.0）的 Hasselblad Phocus 渲染路径 + 用户提供的三个 Lightroom Export LUT 蓝调预设。

这一步踩了三个**确定根因**的坑，最终逐一修复：

1. mod 内置区的 2048 B 包**不是** ZVLOOK01 记录体 —— 内核包按 `matrix@8 / coef@26 / pad@42=0 / gamma96@44 / grid405@428` 排布，v3 整段 memcpy 记录体导致 `pad` 与 `coef` 位置对调 → 内核 `zvc_adjust_valid` 失败 → 导入报「内核加载失败」（错误码 -22）。
2. `.cube` 的契约是**显示域创意 LUT**；Phocus 的 V-Log→显示变换不能直接当创意 LUT 用（色调作用两次）。
3. 漏了 Rec.709→V-Gamut 原色变换 → 饱和色被削到 0（1331 采样点中 1032 个变黑）。

**② 阿莱包（`arri-2.bin`，2 款）**

- `阿莱-经典709`：显示→线性→V-Gamut→V-Log→Classic 709→Rec.709→sRGB
- `阿莱-标准LogC3`：显示→线性→AWG3→LogC3(EI800)→ARRI 色调曲线→BT.1886→sRGB（用 ARRI《ALEXA Log C Curve: Usage in VFX》2017 公式现算）

**授权处置**：ARRI 官方 LogC3/LogC4 LUT Package 与 Look Library **只有下载、无再分发授权**，因此**不 vendor 官方文件**；改用 Apache-2.0 的 V-Log-Alchemy ARRI Classic 709 + CC0 的 Dathinel/rodaje-camaras（只用公开公式现算）。

**③ 星星推荐包（`star-8.bin`，8 款）**

富士CC1 / 富士CC2 / 富士NC1 / 富士NC2 / 富士NC3 / 阿泰勒709 / 青橙 / 柯达蓝白。

构建器是**目录驱动**的：往预设目录丢新的 `.cube` 重跑就长包。

### 2.4 ★ 三个工程方法论（写进了构建器，可复用）

| 方法 | 作用 |
| --- | --- |
| **内容等价去重** | 同一预设的 25³ / 33³ 两份导出**内容一致但字节不同** → sha256 去重失效。改为采样 11³ 格点逐点比对，差异 < 0.004 归为一组，组内取分辨率最高者 |
| **log 域探测** | 用「中性轴 f(0.15) < 0.01 且 f(0.18) < 0.02」判 log 域并拒绝打包（比中段偏差阈值可靠得多，后者会误杀强 S 曲线的显示域 LUT） |
| **反解定域** | 对可疑 `.cube` 做「输出反解 ÷ 输入解码」比值分析，确认输入到底是不是 V-Log / S-Log3 |

### 2.5 ★ 部署与诊断工具增强

`deploy_a7c_beta.py` 扩到 **15 个模式**（原 10 个），全部走严格白名单：

`verify-local` · `check-only` · `deploy` · `status` · `inspect-bootchain` · `clean-tmp-stale` · `clean-tmp-prebackup` · `install-v50-chain` · `enable-boot-hook` · `disable-boot-hook` · `remove-v50-chain` · `install-beep-list` · `remove-beep-list` · `install-sound-custom` · `pull-color-libs`

新增能力：`clean-tmp-prebackup` 清理机身持久闪存上的历史备份；`remove-v50-chain` 一键拆链回原厂；`inspect-bootchain` 增加 bundle/loader/ScreenCal.mod 的只读拉取。

**零固件写入保证**：`deploy` 模式全程不写闪存；持久写入只能通过显式命名模式发生，且每次都要单独确认。

### 2.6 ★ 一批实测修复（真机暴露的问题）

- **`sd_scan e4000009`** —— 根因查明：USB service mode 下机身把 SD 卡让给 PC，`/proc/mounts` 必然没有 mmc/sd 行 → 该错误码在此状态下**是正常现象**，与包格式无关（早期误判为"卡没挂上"）。
- **导入页热切换 8 次上限** —— 补上「已满 / 次上限 / 需重启」提示。
- **`/tmp_bt` 需要蓝牙开启** —— 部署前置检查补 actionable 报错。

---

## 三、和上游 v0.5.0 的差异对照

| 维度 | 上游 v0.5.0 | 本项目 V5.0 |
| --- | --- | --- |
| **底座形态** | SD-Boot（闪存 6 文件 + 卡上 5 mod） | **完全沿用**，底座未改 |
| **模块数** | 5 个 mod | 6 个 mod（+ **FocusBracket 对焦包围**） |
| **内置 LUT** | 上游 18 档 | **我们优化过的 18 档**（同简称表） |
| **/ZVC/ 包** | 1 个扩展包 / 11 款 | **10 个包 / 98 款**（含 3 套自建） |
| **包名** | 英文原名 | **中文品牌名**，顺序固定 |
| **LUT 构建器** | 只提供 `a7c_pack_lut_bundle.py`（格式转换） | 追加**三套自建构图流水线** + 去重/定域方法论 |
| **部署模式** | 10 个 | **15 个**，含拆链与 /tmp 清理 |
| **ARRI 授权** | 无 | 官方 LUT **不 vendor**，用 Apache-2.0/CC0 公开公式复刻 |
| **固件升级包** | 无 | 提供 2.00 固件网盘链接（低于 2.00 的机器用） |
| **真机验收** | 上游自述验收 | **额外完成**：10 包写卡 + 独立复验 + 冷启动导入页全流程 |

**本项目明确不做**：不修改机身固件分区、不写 `/usr`、不做 `Backup.bin` 持久化调参、不引入 GPL-3.0 代码、不把授权不明的第三方 LUT 原文放进公共仓。

---

## 四、如何安装

### 4.1 前置条件

- 机身：**Sony α7C（ILCE-7C）**，原厂固件 **2.00**（低于 2.00 请先按第一节升级）
- 一张 **FAT32 或 exFAT** 的 SD 卡（容量不限；`>2 GiB` 的卡已实测支持）
- Windows：Python 3.8+；macOS/Linux 同样可用

### 4.2 两种安装形态，请选一种

#### 形态 A：持久开机链（**推荐** —— 装完重启依然有效）

**这是日常使用该装的形态。** 引导壳装在机身 `/setting/a7c_boot/`（外加 `/etc/ld.so.preload` 一行），**每次开机自动出现第 7 页 `★ (Mods)`**，不需要每次连电脑。

1. 下载 **`a7c-open-plugin-v5.0-sd-boot.zip`**（或本仓库的 `release/v0.3-sd-boot/` 目录）。
2. 先用读卡器把 `sd_card_files/` 里的 `mods/` 与 `ZVC/` 写进 SD 卡根目录（`install_windows.bat` 选 `[2]`，或手动复制）。
3. Windows 跑 `install_windows.bat` 选 `[4]` 装机身引导壳（会先向你确认）；macOS/Linux 用 `deploy_a7c_sd_boot.py --mode install --confirm-install`。
4. **冷启动**：关机 → **拔电池静置 30 秒以上** → 装回开机 → 等 10–20 秒 → **普通按一下 MENU** → 第 7 页 `★ (Mods)`。

> **会写机身 eMMC 闪存**（`/setting/a7c_boot/*` 与 `/etc/ld.so.preload`），但**不碰 `/usr`、`/system`、任何原厂固件分区**，随时可用 `install_windows.bat` 选 `[6]` 彻底卸载回原厂。
> Windows 需要两阶段 Zadig 绑驱动：`054C:0D29` 与 `054C:0D36` / `054C:0336` 都绑到 `libusb-win32`；USB 一次插线只够一个会话，中途不要强杀进程（`mlv2_guard install` 需 30–120 秒，终端超时设 ≥180 秒）。

#### 形态 B：纯 RAM（**仅调试 / 一次性体验** —— 重启即失效）

> ⚠️ **不要把这一形态当成日常安装。** 它只把载荷写进机身 1 MiB 内存盘 `/tmp_bt`，**关机拔电池 30 秒就彻底清零**，第 7 页随之消失 —— 这是「零闪存写入、可 100% 还原原厂」的设计代价，**不是故障**。

1. 下载本仓库的 `release/beta-stage1-ram/` 目录（`a7c-open-plugin-v5.0-ram.zip`）。
2. Windows 用户直接跑 `install_windows.bat`，或手动：

   ```bash
   python deploy_a7c_beta.py --mode verify-local
   python deploy_a7c_beta.py --mode check-only
   python deploy_a7c_beta.py --mode deploy
   ```

   > 三步必须按顺序跑。`check-only` 与 `deploy` 之前会先向你确认；USB 一次插线只够一个会话，中途不要强杀进程（`mlv2_guard install` 需 30–120 秒，终端超时设 ≥180 秒）。

3. **Windows 需要两阶段 Zadig 绑驱动**：`054C:0D29` 与 `054C:0D36` / `054C:0336` 都绑到 `libusb-win32`。
4. 冷启动：关机 → **拔电池静置 30 秒以上** → 装回开机 → 等 10–20 秒 → **普通按一下 MENU** → 第 7 页 `★ (Mods)`。
5. **验证完就结束** —— 下次关机拔电池后一切归零；要长期用请回到形态 A。

> 固件锁白名单机制：`/etc/autoexec.sh` 的 sha256 不在 `FLASH_AUTOEXEC_KNOWN_SHA256` 里就拒写。`deploy` 模式**永不**触碰闪存。

### 4.3 装滤镜包（SD 卡）

1. SD 卡根目录建 `/ZVC/` 目录。
2. 把 `.bin` 滤镜包放进 `/ZVC/`（**顶层**，不支持子目录；只认 `.bin`）。
3. 机身冷启动 → `Mods` → `Look Picker` → `[导入]` 页 → 选包 → `OK` 载入。

**自己制作滤镜包**（零依赖，MIT）：

```bash
# .cube -> 单款
python a7c_pack_lut_bundle.py convert-cube -i my.cube -o my.zvelook --id my-01 --name "我的滤镜"
# 打包成 1-18 款
python a7c_pack_lut_bundle.py pack -o pack.bin my.zvelook:显示名
# 查看包内容
python a7c_pack_lut_bundle.py inspect pack.bin
```

**硬约束**：机身外置包上限 **12 个**（超限**静默丢弃**），单包 **1–18 款**，单包字节 2180–38832。

### 4.4 首次使用流程（冷启动后）

1. 确认机身**蓝牙是开的**（`/tmp_bt` 由原厂蓝牙服务按需挂载）。
2. 开机等 10–20 秒 → **普通按一下 MENU** → 第 7 页 `★ (Mods)`。
3. 进入 `Look Picker`：左侧 62% 是完整取景（**实时色彩**），右侧玻璃侧栏是滤镜列表。
4. `[微调]` 页可做 6 轴纯内存实时微调（对比度/高光/阴影/褪色/饱和度/强度），按槽位独立记忆，**绝不写 `Backup.bin`**。
5. 拍完照按 `MENU` 收起侧栏 —— 当前滤镜继续在取景、JPG 拍照、录像中实时生效（RAW 保持原始底片）。

### 4.5 第 7 页全是「未安装」怎么办？（最常见的一次性故障）

**现象**：第 7 页出来了，形态也对（一行一个模块、无分组），但 6 行右边**全是「未安装」**。

**这说明引导壳与加载器都装好了**（第 7 页能出现就是证明），**只有 `.mod` 模块文件没到位**。

引导壳每次开机都把 **SD 卡上的 `/mods/`** 拷进机身 `/tmp_bt/mods`，加载器只从那里找模块 —— 卡上没有 `/mods/`，6 行就全是「未安装」。

| # | 原因 | 解决 |
| --- | --- | --- |
| 1 | **只装了引导壳，没写卡**（最常见） | 用读卡器跑一次 `install_windows.bat` 的 `[2]`，或手动把 6 个 `.mod` 放进**卡根的 `mods/`** |
| 2 | **写卡路径错了** | 别把整个 zip 解到卡根（会变成 `v0.3-sd-boot/sd_card_files/mods/`）；用 `[2]` 写卡 |
| 3 | **开机时卡没插 / 读卡失败** | 确认卡插到位、格式 FAT32/exFAT，再冷启动一次 |

**一条日志定案**（只读，不碰相机）：

```bash
python deploy_a7c_sd_boot.py --mode status
```

看 `A7C_BOOT_OK mods=N`：`mods=0` = 卡上一个模块都没读到 → 回去写卡；`mods=6` 仍全「未安装」 = 加载器侧问题。

**修复**：写卡 → 卡插回相机 → **关机拔电池静置 30 秒以上**再开机 → 10–20 秒后普通按一下 `MENU`。

---

## 五、已知限制与安全边界

| 项 | 说明 |
| --- | --- |
| **机型锁定** | 仅 ILCE-7C + FW 2.00；部署器内置版本锁 fail-closed |
| **写卡时看不到画面** | 插着 USB 时相机处于 service mode，取景被挂起，**看不到颜色变化** |
| **触摸层限制** | a7C 触摸屏在索尼 RTOS `av-cam.bin` 层仅单点坐标转发，故为单指针点击 + 滑杆，无法实现双指缩放 |
| **SD 卡位** | USB service mode 下机身 SD 卡不可见；读卡走读卡器，MTP 模式 PC 侧可见为 WPD 盘 |
| **/ZVC/ 上限** | 12 个包 / 单包 18 款，超限静默丢弃 |
| **还原原厂** | 纯 RAM 形态：关机拔电池静置 30 秒以上再装回 |

---

## 六、第三方组件与致谢

完整清单见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) 与 [`docs/UPSTREAM_LICENSES.md`](docs/UPSTREAM_LICENSES.md)。主要来源：

| 来源 | 用途 | 许可证 |
| --- | --- | --- |
| [`waisiwei17/sony-a7c-open-plugin`](https://github.com/waisiwei17/sony-a7c-open-plugin) | **V5.0 直接底座**（v0.5.0 快照 `f67871d`，已合并 13 个提交） | PolyForm NC 1.0.0 |
| [`ivica00/bionz-x-research`](https://github.com/ivica00/bionz-x-research) | SMOD v2 架构参考、「MODS」页签图标 | MIT |
| [`dino2048/ZV-E10-Custom-LUT`](https://github.com/dino2048/ZV-E10-Custom-LUT) | 分品牌 LUT 包数据来源、`zvc_fl4` 协议思路 | GPL-3.0（仅早期 MIT 分支移植件） |
| [`dino2048/zv-e10-toolkit`](https://github.com/dino2048/zv-e10-toolkit) | Windows USB 长度分帧修复 | MIT |
| [`ma1co/Sony-PMCA-RE`](https://github.com/ma1co/Sony-PMCA-RE) | USB 传输底层 | MIT |
| [`nolan2628/ZVE10-Plugin`](https://github.com/nolan2628/ZVE10-Plugin) | softfp ABI 规范参考 | GPL-3.0（仅参考，未混编） |
| `a7c-focus-bracket`（群内分享件） | α7C FW 2.00 真机验证的机内对焦包围 | MIT |
| [`bheesma/V-Log-Alchemy`](https://github.com/bheesma/V-Log-Alchemy) | Hasselblad Phocus 渲染路径、ARRI Classic 709 | Apache-2.0 |
| [`Dathinel/rodaje-camaras`](https://github.com/Dathinel/rodaje-cameras) | ARRI LogC3/AWG3 公式 | CC0-1.0 |
| GlassMeter by [Glass Works](https://glass-works.ai/) | 柯达包风格依据 | CC BY 4.0 |

> **本仓前身**：`harrisonzhenghanyu-web/a7c-look-picker`（快照 `343c6199`）是本仓的前身阶段成果（`zvc_fl4.ko`、`FD_APPLY (0x7E5D)` 协议、`ux::wgtsys` 触控浮层路径），已并入 V5.0；其中 `zvc_fl4.ko` 按原 `NOTICE` 以 **MIT** 分发。

**⚠️ 未 vendor 的第三方素材**：ARRI 官方 LogC3/LogC4 LUT Package 与 Look Library（只有下载、无再分发授权）、其他社区 `.cube` 原文（授权不明）—— 这些只在本机留存用于写卡，**不进公共仓**。公开仓随附的 10 包 / 98 款与卡片完全一致。

## 七、文档索引

| 文档 | 内容 |
| --- | --- |
| [`DEPLOY_FOR_AGENT.md`](DEPLOY_FOR_AGENT.md) | 面向 AI Agent 的零失误安全部署手册 |
| [`docs/LUT_IMPORT_GUIDE.md`](docs/LUT_IMPORT_GUIDE.md) | 把 `.cube` 滤镜做进 SD 卡 |
| [`docs/AGENT_GUIDE.md`](docs/AGENT_GUIDE.md) | 架构总览、命名约定 |
| [`docs/HANDOFF.md`](docs/HANDOFF.md) | 工程实时快照 |
| [`docs/V5.0-立项调查.md`](docs/V5.0-立项调查.md) | V5.0 完整调查与验收记录（42 章，2567 行） |
| [`docs/QEMU_DEV_SETUP.md`](docs/QEMU_DEV_SETUP.md) | WSL2 + `qemu-a7c` 仿真环境 |

---

> 基于上游项目：[sony-a7c-open-plugin](https://github.com/waisiwei17/sony-a7c-open-plugin)（非商业开源）
> V5.0 分支地址：<https://github.com/harrisonzhenghanyu-web/a7c-look-picker/tree/v5.0>
> Release 下载：<https://github.com/harrisonzhenghanyu-web/a7c-look-picker/releases/tag/v5.0>
> 许可证：PolyForm Noncommercial 1.0.0（严禁商业用途，保留原作者署名）
