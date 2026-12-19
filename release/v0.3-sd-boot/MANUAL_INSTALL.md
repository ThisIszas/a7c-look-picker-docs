# 手动安装与升级全流程指南 — Sony α7C (ILCE-7C FW 2.00) `v0.5.0`

> 💡 **提示**：如果你手头有 AI 编程助手（如 Cursor / Antigravity / Claude Code / Codex 等），我们依然更推荐直接把 [`DEPLOY_FOR_AGENT.md`](DEPLOY_FOR_AGENT.md) 交给 AI Agent，让它按步骤代跑命令并核对输出，最省心也不容易漏步。
> 如果你更喜欢**自己手动操作**（无需借助任何 AI），完全按照本手册从上到下逐项执行即可。

---

## 零、开始前必查的 4 项硬性条件

在插线或拷贝任何文件之前，请先逐条核对以下 4 项：

1. **核对机型与固件版本（唯一锁定）**
   - 仅支持 **Sony α7C 一代（`ILCE-7C`）** + 原厂固件 **`Ver. 2.00`**。
   - 在相机内打开 **`MENU` → 设置（黄色箱子） → 版本**，确认机身版本严格显示 **`Ver. 2.00`**。
   - ⚠️ **不是 `Ver. 2.00`（如 `1.00` / `2.02` / `2.03`）或其它机型（α7C II / α7CR / ZV-E10 / A6400）请勿操作！**（安装器内建双重固件锁，不匹配也会自动中止。）
2. **先确认自己属于「四类用户」中的哪一类**
   - **① 全新用户**（从未装过任何相机插件）：照本手册从头走一遍即可。
   - **② 本项目旧版纯 RAM 用户（`v0.1.x` / `v0.2.x`）**：你电脑的 Zadig 驱动**已经装好了，无需重装**！只需先拔下相机电池等 **30 秒**清空旧内存，再按本手册做「步骤二（写卡）+ 步骤三（免重装驱动直接体检）+ 步骤四（安装）」。卡内原有 `/ZVC/*.bin` 自用滤镜会自动保留。
   - **③ 本项目 `v0.3.x` / `v0.4.0`（已装好 SD 引导壳）用户**：**完全无需连电脑、无需重新绑驱动、也无需重装底座！** 只需用读卡器把新版 `sd_card_files/mods/` 中的 6 个 `.mod` 覆写进 SD 卡 `\mods\`（或跑一次「步骤二」），插回相机**拔电池冷启动一次**即可用上 `ScreenCal`、`AspectCrop` 与 `ShutterSound`。
   - *(早期内测版用户再顺便跑一次「步骤四」覆盖更新机身引导壳即可。)*
   - **④ ⚠️ 曾装过「其它第三方持久开机自启版」的用户**：**必须先按原第三方项目的卸载方法彻底清除其自启钩子，并拔电池 30 秒冷启验证相机菜单回到纯净原厂 6 页签**，然后再开始本手册！本安装器检测到未知钩子残留会自动报错阻止（退出码 `3`），绝不强行叠加导致冲突。
3. **准备硬件与相机设置**
   - 一条能正常传输数据的 **USB-C / Micro-USB 数据线**（不要用纯充电线）；
   - 一个**电脑 SD 卡读卡器**（非常重要：Windows 安装 Zadig 驱动后相机直连电脑时不再当普通 U 盘读写，所以**务必先用读卡器写卡，再连接相机装机身引导**）；
   - 相机电源充足（建议电量 `> 50%`），并在相机菜单预设好以下 3 项：
     - **`MENU` → 网络（地球图标） → 蓝牙设置 → 蓝牙功能 = 开**
     - **`MENU` → 网络 → 飞行模式 = 关**
     - **`MENU` → 设置（黄色箱子） → USB 连接 = 大容量存储器 (Mass Storage)**
4. **准备电脑 Python 环境（Python `3.10`–`3.15` 均可）**
   - **Windows 用户**：前往 [python.org](https://www.python.org/downloads/) 下载安装 Python（建议 3.11 / 3.12 / 3.13 等 3.10+ 任意版本）。**安装界面的最下方务必勾选 `Add python.exe to PATH`**！
   - **macOS 用户**：确保已安装 Python 3 及 Homebrew 下的 `libusb`（`brew install libusb`）。
   - **Linux 用户**：确保已安装 `python3`、`python3-venv` 与 `libusb-1.0`。

---

## 一、下载并解压发行压缩包

1. 前往 [**GitHub Releases**](https://github.com/harrisonzhenghanyu-web/a7c-look-picker/releases) 下载最新版的 **`a7c-open-plugin-v5.0-sd-boot.zip`**。
2. 将压缩包完整解压到一个**短路径、纯英文、无空格的文件夹**，例如：
   - Windows 示例：`C:\a7c-sd-boot\`
   - macOS / Linux 示例：`~/a7c-sd-boot/`
3. 打开解压后的文件夹，确认里面至少包含以下核心文件/目录：
   - `install_windows.bat`（Windows 图形菜单一键入口）
   - `deploy_a7c_sd_boot.py`（主安装/写卡/卸载脚本）
   - `requirements.txt`（仅需 3 个最小依赖：`pyusb`、`libusb-package`、`pycryptodomex`）
   - `a7c_sound_studio.html`（离线浏览器快门音效转换工坊）
   - `payloads/boot_shell/`（共 6 个机身引导文件）
   - `sd_card_files/`（内含 `mods/` **6 个 `.mod` 插件**：`MenuTouchFull`、`LookPicker`、`AspectCrop`、`ShutterSound`、`ScreenCal`、`FocusBracket`，以及 `ZVC/` **10 个 `.bin` 滤镜包 / 98 款**）

---

## 二、Windows 手动安装五步走（使用 `install_windows.bat`）

> 以下全程只需双击 `install_windows.bat` 按数字选单操作，不需要自己背命令行。

### 第 1 步：初始化运行环境并离线自检（此时不要接相机）

1. 进入解压目录 `C:\a7c-sd-boot\`，双击运行 **`install_windows.bat`**。
2. 首次运行时，脚本会自动在当前目录创建 `.venv` 虚拟环境，并联网安装 `requirements.txt` 里的 3 个最小 USB 依赖（如果主源较慢会自动切换清华镜像重试）。
3. 安装完成后会出现交互数字菜单，输入 **`1`** 并按回车（离线 SHA-256 与依赖自检）：
   - 看到 **`[a7c-sd-boot] Local manifest PASS: 6 boot files (64088 B) + 16 SD files (335864 B)`** 与 **`[PASS] Offline payload SHA-256 + Python USB transport check succeeded`** 即表示本地文件与依赖 100% 完整，按任意键返回菜单。

---

### 第 2 步：用读卡器把插件写入 SD 卡

> 💡 也可以用命令行工具或直接手动复制，下面用菜单选 `[2]` 最稳妥（自带写入后逐字节 SHA-256 回读校验）。

1. 把相机准备使用的 SD 卡插进**电脑读卡器**，打开“此电脑”看清它的盘符（假设是 `F:`）。
2. 回到 `install_windows.bat` 菜单，输入 **`2`** 并按回车。
3. 提示 `Enter SD card drive (e.g. F or F:\):` 时输入盘符（如 **`F`**、**`F:`** 或 **`F:\`**，支持各种格式）并按回车。
   - 该操作**不会删除你卡里的照片、已有 `/ZVC/*.bin` 滤镜包或 `/SOUNDS/*.bin` 音效**，只负责把最新的 6 个 `.mod`（`MenuTouchFull.mod`、`LookPicker.mod`、`AspectCrop.mod`、`ShutterSound.mod`、`ScreenCal.mod`、`FocusBracket.mod`）以及 `ZVC/` 下的 10 个滤镜包（共 98 款）复制到 SD 卡根目录并完成校验。
   - 若卡里还留着旧版 `ZVC/a7c_extra_11.bin`，它与新的 `ZVC/索尼理光扩展-11款.bin` 字节完全相同，建议手动删除旧文件避免导入页出现重复项。
   - ⚠️ **机身 `/ZVC/` 最多只认 12 个滤镜包，超出的会被机身静默丢弃**（不报错、不提示，表现就是某些包在相机里根本不出现）。本包自带 10 个包，若你卡里还有自用包，请先清到 12 个以内；写卡完成后工具会打印 `/ZVC/` 现有包数与 12 个上限，超限时给出告警，并按 SHA-256 指出内容重复的旧文件。
   - *(如你是 `v0.3.x` / `v0.4.0` 老用户升级，本步完成后插回相机**拔电池冷启动 30 秒以上**即可直接跳去第 5 步验收，无需连 USB 跑第 3/4 步。)*
   - *(备选：如果你习惯手动拖拽，也可以直接把 `sd_card_files` 里面的 `mods` 和 `ZVC` 两个文件夹手工复制合并到 SD 卡根目录。)*
4. 看到 **`[PASS] SD card prepared ...`** 后，工具会继续打印 `/ZVC/` 包数与 12 包上限、写卡后的下一步指引；在 Windows 右下角“安全删除硬件”弹出读卡器，将 SD 卡**插回相机并盖好卡仓门**。
   - ⚠️ **插回卡后必须做一次冷启动才能在菜单里看到 LookPicker**：关机 → 拔电池 **30 秒以上** → 装回开机 → 等 **10–20 秒** → 按 `MENU`。只正常关机再开机是不够的。

---

### 第 3 步：连接相机 + 两阶段 Zadig 驱动绑定 + 只读体检（最关键一步）

1. 打开相机电源，再次确认：**蓝牙功能 = 开**、**飞行模式 = 关**、**USB 连接 = 大容量存储器**，然后用数据线把相机连上电脑。
2. 回到 `install_windows.bat` 菜单，输入 **`3`** 并按回车（只读体检 `--mode check-only`）。
   - **老用户提示**：如果你是 `v0.1.x` / `v0.2.x` / 早期内测用户，之前已经绑定过驱动，这里大概率会**一次性直接通过**并看到 `Preflight PASS`，可直接跳去第 4 步。
   - **全新用户正常会出现退出码 `2` 提示**（需要两阶段绑定 Zadig `libusb-win32` 驱动）。**强烈建议把管理员运行的 [Zadig](https://zadig.akeo.ie/) 窗口与黑色菜单窗口左右并排开着，从头到尾绝对不要拔 USB 线也不要关相机**，按以下 **A → B → C** 一次性绑定即可永久生效：

#### 阶段 A：绑定第一个设备 `054C:0D29`（大容量存储模式）
1. **右键 Zadig → 「以管理员身份运行」**，点击顶部菜单 **`Options`** → 勾选 **`List All Devices`**。
2. 在最上面一条设备下拉列表里，找到下方 `USB ID` 栏显示为 **`054C` / `0D29`** 的设备：
   - ⚠️ **中文版 Windows 重要提醒**：在安装前，这个设备通常直接显示叫 **`USB 大容量存储设备`**（安装后才会显示为 `ILCE-7C`）；如果电脑连过索尼 PS 手柄（如 `054C:09CC`），**务必核对下面两个方框 `USB ID` 是 `054C` 与 `0D29`**（只用来确认，框内文字不能手动修改）。
3. 将右侧目标驱动（绿色箭头右边）点上下箭头切换为 **`libusb-win32`**（⚠️ 千万不要保持默认的 `WinUSB`）。
4. 点击 **`Replace Driver`**（或 `Install Driver`），等弹出 **`The driver was installed successfully`** 点 `Close`。
   - 💡 **重要提示**：装完后左边 `Driver:` 框显示成 **`libusb0 (v1.x.x.x)`**，**`libusb0` 就是 `libusb-win32` 的内部名称，代表已经绑定成功**！不要因为写着 `libusb0` 就再去点 `Reinstall Driver`。

#### 阶段 B：切换至 Service Mode 并绑定第二个设备 `054C:0336`
1. **保持相机开机且数据线绝对不要拔**，去旁边的黑框菜单再次输入 **`3`** 并按回车。
2. 此时黑框会打印 **`Switching to service mode`**，紧接着相机屏幕会**退出大容量模式、跳到「在该观看模式下没有影像。」（或短暂黑屏）**——
   - ✅ **出现这个画面就是 100% 切入成功了！**因为新的 `054C:0336` 还没装驱动，黑框接着报 `Operation timed out`（退出码 `2`）属于完全正常的等待状态——**千万不要拔线也不要关相机！（一旦拔线重插，相机会立刻退回 `054C:0D29`）**
3. **直接切回旁边的 Zadig 窗口**（如未刷新可重新打开管理员 Zadig 或点 `Options -> List All Devices`）：
   - 点开顶部设备下拉列表，选择 **`Sony USB Device`**，核对下方 `USB ID` 自动变成 **`054C` / `0336`**（此时左边 `Driver:` 应显示为 `(NONE)`）。
   - 将右侧目标驱动用上下箭头切到 **`libusb-win32`**（⚠️ 不要用 `WinUSB`），点击 **`Install Driver`**（如有安全软件拦截弹窗请点允许），等待左下角提示 `SUCCESS`、左边 `Driver:` 变成 **`libusb0`** 后点 `Close`。

#### 阶段 C：确认只读体检最终通过
- **依然不要拔线**，切回黑框菜单再输入一次 **`3`** 并按回车（若第一次因系统驱动加载慢刚好擦边超时，**不要拔线等 5 秒钟**再按一次 `3` 即可）。
- 看到以下关键输出即代表相机连接、固件版本 `2.00`、蓝牙 `/tmp_bt` 内存盘与防冲突检查**全部通过**：
  > `Found a camera in service mode`
  > `[a7c-sd-boot] Preflight PASS: ILCE-7C FW 2.00, Bluetooth /tmp_bt ready, zero third-party conflict.`
- ⚠️ 如果此处提示 `[ACTION_NEEDED] /tmp_bt is NOT mounted`：说明相机蓝牙没开或开着飞行模式，拔线去相机开启蓝牙后重来。
- ⚠️ 如果此处提示 `[CONFLICT_BLOCKED]`（退出码 `3`）：说明机内残存其它第三方持久插件，**务必先卸载第三方插件并拔电池冷启回原厂**，切勿强行安装。

---

### 第 4 步：安装 / 升级机身轻量引导壳

1. 确认上一步体检 `Preflight PASS` 后，在 `install_windows.bat` 菜单输入 **`4`** 并按回车。
2. 看到确认提示后，输入大写的 **`YES`** 并按回车。
3. 等待几秒，终端会逐一上传 6 个引导文件（共计仅 `64,088 B`）并立刻逐字节回读校验 SHA-256。
4. 看到 **`[PASS] install complete.`** 后，这一步就全部完成了！

---

### 第 5 步：拔线、拔电池冷启动并上机验收

1. **安全拔掉 USB 数据线**，把相机电源拨到 `OFF`。
2. **打开电池仓门，拔出电池静置 30 秒以上**（非常重要！用于清除暖启动休眠缓存）。
3. 确认刚写好的 SD 卡已插好、电池装回并开机。
4. 开机后**静等约 10～20 秒**（此时直接拍照完全不受影响），然后按下相机 **`MENU`**：
   - 顶部标签栏最右侧出现第 7 页 **`Mods`**，里面可见 `Menu Touch Full`、`Look Picker`、`Aspect Crop`、`快门音效`、**`屏幕校色`** 与 **`对焦包围`**；
   - 进入 **`屏幕校色`**（`ScreenCal`）默认启用 `01 标准自然`，可在取景或回放画面下用 `上/下`/拨轮切预设（含 `02 苹果通透` 等 5 档）、`左/右` 调 4 轴微调、`OK` 确认收起并保留效果，抬眼进 EVF 自动恢复原厂；
   - 进入 `Aspect Crop` 可体验 9 档自定义遮罩（默认 `65:24`）及可选无损裁切输出至 `SD:/CROP/`（建议搭配 U3/V30+ SD 卡）；
   - 进入 `快门音效` 可用 `◀▶` 切换内置 3 音色或 `SD:/SOUNDS/*.bin`（按 `OK` 试听，可通过随包 `a7c_sound_studio.html` 自制）；
   - 点击或按转盘进入 `Look Picker`，可在主列表切换 18 档专属重调滤镜，切换至右侧 **`[导入]`** 页可加载卡面自带的 **10 个滤镜包 / 98 款**（索尼 / 富士 / 徕卡 / 柯达 / 理光 / 索尼理光扩展 / 我们的混合 / 哈苏 / 阿莱 / 星星推荐）。
   - *小提示：如果刚开机两三秒就心急按了 `MENU`，屏幕上可能暂时还只看到 6 页签；无需关机，退回拍摄取景画面多等几秒再按一次 `MENU`，第 7 页就会刷新出来。*

> *(可选补充)* **安装完成后如何恢复电脑正常读取相机的默认驱动？**
> 日后几乎不再需要连相机了（新增滤镜直接插拔 SD 卡读卡器拷贝即可）。如果你以后还想让同一根 USB 线把 α7C 当普通 U 盘或 MTP 连这台 Windows 电脑：把相机设为 U 盘模式连上电脑，打开 Windows **设备管理器 → `libusb-win32 devices` → 右键 `ILCE-7C` → 卸载设备（勾选“尝试删除此设备的驱动程序”）** 即可恢复系统默认识别（注意：`054C:0336` 建议保留，以免日后升级或卸载还要重新绑定）。

---

## 三、macOS / Linux 手动安装（命令行速查）

macOS 与 Linux 无需安装 Zadig。请逐步执行，**检查通过后再单独运行安装命令**。以下卷名仅为示例。

### 1. 准备环境并写卡

```bash
# macOS 如未安装 libusb，先执行 brew install libusb
cd ~/a7c-sd-boot   # 替换为含 deploy_a7c_sd_boot.py 的解压目录
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -B deploy_a7c_sd_boot.py --mode verify-local
```

看到离线自检 `[PASS]` 后，用读卡器接入 SD 卡，确认挂载路径。Linux 请换成实际挂载点。写卡会覆盖同名插件和滤镜，已有同名自用文件请先备份。

```bash
python -B deploy_a7c_sd_boot.py --mode prepare-sd --sd-dir "/Volumes/Untitled"
```

<a id="macos-sd"></a>

**macOS 写卡后显示 20 包，明明只装了 10 包？** 在 exFAT 卡上，macOS 可能为每个文件生成一个 `._` 开头的 AppleDouble 元数据文件。部署器按扩展名统计，会把 `._索尼-10款.bin` 和 `索尼-10款.bin` 都计入包数，触发 12 包上限告警。先用下面的只读命令核对：

```bash
card="/Volumes/Untitled"  # 替换为读卡器中的 SD 卡挂载点
ls -A "$card/mods" "$card/ZVC"
find "$card/mods" "$card/ZVC" -type f -name '._*' -exec file {} +
```

只处理本次写卡生成、能找到对应原文件且 `file` 确认为 `AppleDouble` 的伴随文件。**不要批量删除卡上的隐藏文件或正常滤镜**。例如，确认 `索尼-10款.bin` 存在后，可单独把它的伴随文件移到 Mac 上暂存。

```bash
mkdir -p "$HOME/a7c-sidecars"
mv -i "$card/ZVC/._索尼-10款.bin" "$HOME/a7c-sidecars/"
```

再次用 `ls -A` 核对，V5.2 新卡应有 6 个 `.mod` 和 10 个 `.bin`。已有自用包请另计，实际滤镜包总数不超过 12 个。

### 2. 连接相机并只读检查

安全弹出读卡器中的 SD 卡，在关机状态下装回相机。开机后确认蓝牙开、飞行模式关、USB 连接为「大容量存储器」，再连接 USB 线。

```bash
python -B deploy_a7c_sd_boot.py --mode check-only --usb-backend auto
```

<a id="macos-usb"></a>

**macOS 能看到相机，但检查报 `Access denied`、`claim_interface` 或 `IOCreatePlugInInterfaceForService: out of resources`**

在 macOS 26.6.2、Apple Silicon、α7C FW 2.00 上，后台进程获得管理员授权后仍遇到上述错误。以下步骤在这台 Mac 上通过了检查和安装，其他环境的报错原因可能不同。

1. 等上一条命令退出，关闭占用相机的导入工具。打开当前登录用户的「终端」，进入解压目录并运行 `source .venv/bin/activate`。若系统询问是否允许「终端」访问可移动卷，请点「允许」。管理员密码仅在本机终端输入。
2. 运行 `diskutil list external`，核对相机卡的容量和卷名。相机可能同时挂载存储卡和只读的 `PMHOME`。**只卸载已确认属于相机且已挂载的卷**，保持 USB 连线。下例假设两个卷都存在，若卷名不同请替换，未挂载的卷跳过。卸载失败时先停止，不要强制卸载。

```bash
ls "/Volumes/Untitled/mods"  # 确认能读到刚写入的插件，再卸载相机卷
diskutil unmount "/Volumes/Untitled"
diskutil unmount "/Volumes/PMHOME"
```

若普通权限仍不足，确认使用可信且校验通过的发行包后，在同一终端指定虚拟环境中的 Python。Linux 遇到 USB 权限不足也可使用这条命令。

```bash
sudo "$PWD/.venv/bin/python" -B deploy_a7c_sd_boot.py --mode check-only --usb-backend auto
```

### 3. 确认检查结果后安装

必须看到 **`Preflight PASS` 和 `[PASS] check-only complete.`**。固件不符、蓝牙未就绪或检测到第三方冲突时，先解决问题再重新检查。

若检查成功退出后相机从 Mac 的 USB 列表消失，确认没有传输任务且卷已卸载，再拔线、关机、开机并重新连接同一台相机。若存储卷重新挂载，重复上面的卷名核对和卸载步骤。**检查或安装仍在运行时不要拔线。**

确认要写入机身引导后执行下方命令。若上一步必须使用管理员权限，请在同一终端把开头的 `python` 换成 `sudo "$PWD/.venv/bin/python"`。

```bash
python -B deploy_a7c_sd_boot.py --mode install --confirm-install --usb-backend auto
```

看到 **`[PASS] install complete.`** 后拔掉 USB，关机并等存储指示灯熄灭，拔电池至少 30 秒。装回电池开机，等 10～20 秒按 `MENU`，确认第 7 页 `Mods` 里有 `Look Picker`。若只看到 6 个页签，先退回取景画面，稍等再按一次 `MENU`。

---

## 四、日常切换、临时跳过与彻底卸载

- **日常插普通卡恢复原厂 6 页签（或从普通卡换回插件卡）**：
  换好卡后**拔插一次电池**再开机，即可 100% 干净在“插件态 ↔ 原厂 6 页签”之间切换。
- **不换卡、临时关闭所有插件以纯原厂开机**：
  在 SD 卡根目录新建一个名叫 **`A7C_OFF`**（或 `A7C_OFF.TXT`）的 0 字节空文件并拔插电池重启，或直接关闭相机蓝牙即可。删除 `A7C_OFF` 冷启即恢复。
- **彻底从机身卸载（抹除一切痕迹）**：
  连接电脑运行 `install_windows.bat` 选 **`[6]`**（或命令行执行 `--mode uninstall --usb-backend auto`），提示 `[PASS] uninstall complete.` 后拔电池 30 秒，即可彻底删除机身 `/setting/a7c_boot/` 与 `/etc/ld.so.preload`。

---

## 五、常见报错速查表

| 看到的提示 / 现象 | 原因与解决办法 |
| --- | --- |
| `Python 3.10+ not found` | 安装 Python 时未勾选 `Add python.exe to PATH`，重新运行官方安装包勾选 `Add to PATH` 或重启终端窗口。 |
| 旧版 `v0.3.0` 曾报缺 `axmlparserpy` / `typeconstants` | 这是早期 `v0.3.0` 的冗余依赖 Bug，已在 **`v0.3.1`** 修复；重新下载新版 `v0.3.1` 后只需 `requirements.txt` 的 3 个包（Python 3.10–3.15 全兼容），无需装那些冗余包。 |
| `pip install` 下载超时 / 很慢 | 挂在海外源慢时，手工执行：`.\.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple` |
| 退出码 `2`：`No Sony camera found` / `[DIAG] ...` | **`v0.3.1` 会在报错末尾附带 `[DIAG]` 精确诊断**：① 看清是 `054C:0D29`（`USB 大容量存储设备`）还是 `054C:0336`（`Sony USB Device`）没装好 **`libusb-win32`**；② **注意 Zadig 装完左边显示 `libusb0` 就是成功**；③ 切出 `0336` 后相机显示**「在该观看模式下没有影像。」**属正常，**切勿拔线**，直接给 `Sony USB Device (054C 0336)` 装 `libusb-win32` 后再按 `3`；④ 若出现其它 PID，检查相机 `USB 连接` 是否为 `大容量存储器`。 |
| `[ACTION_NEEDED] /tmp_bt is NOT mounted as rw tmpfs` | 相机当前没开蓝牙或开着飞行模式。拔线到相机设置：`蓝牙功能 = 开`、`飞行模式 = 关`，等 5 秒后再插线体检。 |
| 退出码 `3`：`[CONFLICT_BLOCKED]` | 机身里留有其它第三方持久插件的自启配置。先按原项目方法彻底卸载并拔电池确认回到原厂 6 页签后再装本版。 |
| 装完开机按 `MENU` 只有 6 页签 | ① 刚通电 10～20 秒内引导还在安全排队加载，退回拍摄界面等几秒再按 `MENU`；② 检查卡根目录是否存在 `/mods/MenuTouchFull.mod`、是否误放了 `A7C_OFF`、或蓝牙是否保持开启；③ 初次安装后是否拔过电池冷启 30 秒。 |

> 仍有疑问？欢迎前往 **[`docs/UPGRADE_AND_FAQ.md`](UPGRADE_AND_FAQ.md)** 或提交 **[GitHub Issues](https://github.com/harrisonzhenghanyu-web/a7c-look-picker/issues)**（提问请附带：所属用户类型、执行的步骤、终端完整报错截图与相机屏幕现象）。
