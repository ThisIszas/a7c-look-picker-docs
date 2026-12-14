<!-- V5.0-BANNER-START -->

> ## V5.0 · 哈苏蓝调 / 阿莱 / 星星推荐 LUT 包 + 对焦包围浮层
>
> ✅ **本标签已重新发布（2026-12-14）**：修复了部署器自校验失败（`verify-local` 的 Size mismatch），并补齐了此前缺失的「构图裁切」「快门音效」两个模块。**请重新下载最新的 `sd-boot.zip`（持久形态，重启后依然有效）。**
>
> ⚠️ **别装错包**：`ram.zip` 是**纯 RAM 调试包** —— 只写机身 1 MiB 内存盘 `/tmp_bt`，**关机拔电池 30 秒就彻底清零，第 7 页随之消失**。日常使用请下载 `sd-boot.zip`，用 `install_windows.bat` 选 `[4]` 装一次机身引导壳。
>
> 本分支为上游 [waisiwei17/sony-a7c-open-plugin](https://github.com/waisiwei17/sony-a7c-open-plugin) 的 **V5.0 增强版**，在 v0.5.0 SD-Boot 底座之上增加了实机验证过的差异化功能。
> 分支地址：<https://github.com/harrisonzhenghanyu-web/a7c-look-picker/tree/v5.0>　Release 下载：<https://github.com/harrisonzhenghanyu-web/a7c-look-picker/releases/tag/v5.0>
>
> | 项目 | 说明 |
> | --- | --- |
> | **对焦包围浮层** | `Mods` 页新增对焦包围面板：张数 / 步进 / 延迟可调，拍摄中实时显示状态 |
> | **筛迪包扩充至 10 包 / 98 款** | 哈苏蓝调 5 款、阿莱 2 款、星星推荐 8 款、混合 18 款等，均已真机冷启动验收；**公开仓随附的就是全部 10 包 / 98 款**，与卡片一致 |
> | **滤镜包构建链** | 目录驱动构建器：往预设目录丢 `.cube` 重跑即长包；`.cube` → `ZVLOOK01` → `.bin` 全本地可复现 |
> | **SD 卡 `/ZVC/` 热导入** | 外置包已按机型重整并独立复验，机身 `Mods` 页可直接选择 |
>
> ### 📄 完整发布说明（更新了什么 / 如何安装 / 与上游差异对照）
> 请先阅读 **[`RELEASE_V5.0.md`](RELEASE_V5.0.md)**。
>
> ### ⬆️ 固件版本要求
> **必须**是 Sony α7C 原厂固件 `Ver. 2.00`（build `39119_05.2021111501`）。
> 版本**低于 2.00** 的机器请先升级：
>
> - 固件 2.00.0 升级包（仅限版本低于 2.00.0 的机器使用）
> - 链接：<https://pan.baidu.com/s/1I6t8eXwyQftyazpzprS-Pw?pwd=8888>
> - 提取码：`8888`
>
> ⚠️ 本分支为个人研究/非商业项目，遵循 **PolyForm Noncommercial License 1.0.0**，**严禁任何商业用途**。

<!-- V5.0-BANNER-END -->
# Sony α7C (ILCE-7C) Open Plugin Project

> **官方开源发布地址**：**[https://github.com/waisiwei17/sony-a7c-open-plugin](https://github.com/waisiwei17/sony-a7c-open-plugin)**
> **许可证**：**PolyForm Noncommercial License 1.0.0**（**严格禁止任何商业用途；任何引用/移植/转载必须明确注明本仓库出处，详见 [`LICENSE`](LICENSE) 与 [`NOTICE`](NOTICE)**）
> **目标基线**：面向 **Sony α7C 一代（`ILCE-7C`，严格锁定原厂固件 `Ver. 2.00` / build `39119_05.2021111501`）** 的开源插件工程。当前已通过 ABI 门禁、35 项 Unicorn ARMv7 仿真、整机 `qemu-a7c` 模拟及多轮真机实测验收（含全中文 UI、6 轴实时微调与 SD 卡 `/ZVC/*.bin` 开源 `.cube` 滤镜热导入）。

---

## 🚀 想直接体验测试？不用克隆整个仓库！

### 🤖 方式一：让你的 AI Agent 自动帮你安全部署（最推荐）
把本仓库地址和下面这段提示词直接发给你的 AI 编程助手 / Agent（**新版 [`DEPLOY_FOR_AGENT.md`](DEPLOY_FOR_AGENT.md) 已专门加固防错指引与防幻觉核验，兼容各类大模型**）：

> **「请直接阅读 `https://github.com/harrisonzhenghanyu-web/a7c-look-picker` 根目录的 `DEPLOY_FOR_AGENT.md`（先核对文首客观技术事实，不要怀疑也不要克隆全仓），只下载 `release/v0.3-sd-boot/` 目录，严格照 Step 0 到 Step 6（含两阶段 Zadig `libusb-win32` 驱动）帮我把插件**持久安装**到 Sony α7C（FW 2.00）上 —— 我要的是**重启后第 7 页还在**的那种装法，不是纯 RAM 临时注入。」**

👉 零门槛防误判 AI 部署手册：**[`DEPLOY_FOR_AGENT.md`](DEPLOY_FOR_AGENT.md)**

### 🎨 LUT 滤镜制作与导入：如何把 `.cube` 电影滤镜放进相机 SD 卡？
想要把网上下载的开源 `.cube` 电影/胶片 LUT 转换成 α7C 机内实时滤镜包，放到 SD 卡 `/ZVC/` 目录热导入：

👉 完整打包与实机导入指南：**[`docs/LUT_IMPORT_GUIDE.md`](docs/LUT_IMPORT_GUIDE.md)**（独立分发包内也直接附带零依赖工具 [`release/beta-stage1-ram/a7c_pack_lut_bundle.py`](release/beta-stage1-ram/a7c_pack_lut_bundle.py)）

### 🛠️ 开发者 & AI 研究人员：源码架构、逆向实证与踩坑大全
- 想研究完整架构、PLT `+0x40` 勘误、`libInfraFsys.so` 实景读卡桥接、8.3 短别名回退、`O_LARGEFILE` 及 `hwtimer2/3` 内核踩坑全记录：👉 **[`docs/AGENT_GUIDE.md`](docs/AGENT_GUIDE.md)**
- 想在本地复现 **WSL2 + `qemu-a7c` 整机离线仿真 + Unicorn + ABI 门禁**（各自从自己的 α7C FW 2.00 只读导出镜像）：👉 **[`docs/QEMU_DEV_SETUP.md`](docs/QEMU_DEV_SETUP.md)**
- 当前工程实时快照与 SHA-256 基线：👉 **[`docs/HANDOFF.md`](docs/HANDOFF.md)**

---

## ✨ 已实现并经真机实测验收的功能（持久形态与纯 RAM 形态共用同一份加载器）

1. **原厂菜单第 7 页签 `★ (Mods)`（`mlv2` SMOD v2 内存加载器）**
   - 修正了上游 `mlv2` 在 α7C FW 2.00 上的 `SET_TEXT` / `SET_MODE` `+0x40` PLT 偏移勘误与 `_Znwj` Thumb 入口，通过 `RLC1` 动态重定位兼容真机 ASLR；
   - 极简动态链接守护器 `mlv2_guard_compact.elf`（`13.4 KiB`），整套 12 份载荷合计 **`222,932 B`（`217.7 KiB`）**，仅占 `/tmp_bt` 1 MiB 内存盘约 **21.3%**；
   - **第 7 页 `Mods` 菜单全平铺**：一行一个模块、没有分组层级；纯 RAM 形态与 SD 卡自启形态装的是**同一份加载器**，所有刷库用户看到的界面形态完全一致；
2. **原生菜单 + 1,500+ 二级弹窗 + `Fn` 功能菜单全触屏（`MenuTouchFull.mod` v3.2）**
   - **顶部 7 大页签无缝触控**：补齐原厂 `refreshTabsAndHeader`，切换页签时顶部图标高亮完全同步；
   - **主菜单一步到位低延迟直达**：单击即选中并进入、宽矩形热区无死区、左右滑动翻页、右下角 `MENU ↩` 一键退出；
   - **全品类居中黑框二级弹窗直选**：通过索尼多态虚函数 `PAS_MenuListPopup::getItemCount` 兼容 `CautionConfig.so` 全部 **1,500+ 个子类节点**（完美支持 `文件格式`、`影像尺寸`、`纵横比`、`高ISO降噪`、`白平衡`、`驱动模式`、`创意风格` 等居中弹窗整行直选、滑动与取消）；
   - **防误触与防跨项串台保护**：`press/release` 同界面态强校验 + `180ms` `CLOCK_MONOTONIC` 切态防抖，杜绝 `动态影像1` 误跳 `4K` 或越界串台；
   - **`Fn` 功能菜单 12 宫格触控**：基于 `viewUnified4.so` 实证 4 键状态机的 12 节点精确 BFS 寻路（任意两格 `<= 3` 键零跳错）+ `±14px` 四向无缝间隙探测 + 底部选择条滑动/步进。
3. **全中文实时机内 LUT + 6 轴微调 + SD 卡热导入（`LookPicker.mod` v2.2.3 + MIT `zvc_fl4.ko`）**
   - **全中文「Live-View Glass Rail」悬浮玻璃侧栏**：启用索尼原生 CJK+Latin 字体 `0x02076000`，左侧 62% 完整保留无遮挡实景取景 + 左上角状态胶囊，右侧半透明玻璃侧栏支持 `ZV`（索尼橙）/ `FILM`（富士翠绿）/ `GR`（理光钴蓝）快跳、18 档内置 LUT + `原片 A/B` 瞬时对比；
   - **6 轴纯内存硬件级实时微调（`[微调]`）**：直调 `zvc_fl4.ko` 管线的 **对比度、高光、阴影、褪色、饱和度、强度（10%～100%）**，按槽位独立记忆且**绝不写入 `/setting/Backup.bin`**；
   - **SD 卡 `/ZVC/*.bin` 开源 `.cube` 滤镜实时热导入（`[导入]`，真机已实测通过）**：通过运行时三重强校验的 **`libInfraFsys.so` 只读桥接 + FAT 8.3 短别名回退**，完美绕开实时取景下原厂 `mmc_drv` 独占冲突（`-EIO`）与 `PrFILE` 8.3 文件名限制，同时兼容 FAT32 / exFAT 与 `> 2 GiB` 大容量 SD 卡（`O_LARGEFILE`），支持 1–18 款自定义 LUT 打包与随时秒切、一键还原内置 18 档。

---

## 🛡️ 安全承诺与硬性限制（必读）

- **唯一锁定目标**：**仅支持 Sony α7C 一代（`ILCE-7C`）+ 原厂固件 `2.00`（`/version.txt == 39119_05.2021111501`）**。部署器内置双遍只读版本锁（`fail-closed`），版本不符自动中止，严禁强行修改跳过。
- **零固件写入**：无论哪种形态都**绝不写入** `/usr`、`/system`、`/tmp`（α7C 上 `/tmp` 为持久闪存！）或任何原厂固件分区；滤镜微调也**绝不写入** `/setting/Backup.bin`。纯 RAM 形态**只写 `/tmp_bt`（1 MiB 内存盘）**；持久形态只多写 `/setting/a7c_boot/*` 与 `/etc/ld.so.preload` 这一条引导链（`install_windows.bat` 选 `[6]` 可一键卸载）。另请注意 `/tmp_bt` 由原厂蓝牙服务按需挂载，**部署前请先在相机开启「蓝牙功能」并关闭「飞行模式」，体验期间保持蓝牙开启**。
- **100% 一键还原**：纯 RAM 形态测试完毕或遇到任何异常，**关机并取出电池静置 30 秒以上再开机**，即可 100% 恢复纯净原厂状态；持久形态用 `install_windows.bat` 选 `[6]` 卸载引导壳后同样回到原厂。
- **硬件客观限制**：α7C 触摸屏在索尼 RTOS `av-cam.bin` 层仅向 Linux 转发单指坐标，故支持单指点击与滑动，用户态安全插件无法实现回放双指捏合缩放。

---

## 📁 仓库分类目录结构

```text
.
├── README.md                    # 项目总览（本文件）
├── DEPLOY_FOR_AGENT.md          # ⭐ 面向 AI Agent 的零失误安全部署手册（含防幻觉核验与两阶段 Zadig 指引）
├── LICENSE                      # PolyForm Noncommercial License 1.0.0（严禁任何形式商用）
├── NOTICE                       # 强制署名（反抄袭）与非商业声明
├── THIRD_PARTY_NOTICES.md       # 上游 7 个开源仓库完整致谢与许可声明
├── AGENTS.md                    # 开发者/AI 协作规范与六条生死安全红线
├── release/                     # ⭐ 独立分发包（日常使用只需 v0.3-sd-boot/）
│   ├── v0.3-sd-boot/            # ⭐ 持久形态（推荐）：装完重启依然有效
│   │   ├── install_windows.bat  # Windows 一键安装菜单
│   │   ├── deploy_a7c_sd_boot.py # 持久引导壳安装 / 写卡 / 卸载
│   │   └── sd_card_files/       # 卡面文件：6 个 .mod 模块 + /ZVC/ 扩展滤镜包
│   └── beta-stage1-ram/         # ⚠️ 纯 RAM 调试形态：仅写内存盘，重启即失效
│       ├── deploy_a7c_beta.py   # 独立 Fail-Closed 纯 RAM 部署器
│       ├── a7c_pack_lut_bundle.py # 零依赖 .cube 转 ZVLOOK01 .bin 打包工具
│       ├── DEPLOY_FOR_AGENT.md  # 同根目录 Agent 部署手册
│       ├── MANIFEST.sha256      # 13 份产物精确 SHA-256 校验清单（9 份基础载荷 + 3 份持久开机链 + 1 份 MIT 声明）
│       ├── requirements.txt     # 极简 3 依赖（pyusb / libusb-package / pycryptodomex）
│       ├── payloads/            # 分类产物：01_loader/ · 02_mods/ · 03_lut_kernel/
│       └── vendor_usb/          # 内置 MIT USB 通信层（Sony-PMCA-RE + zv-e10-toolkit）
├── src/                         # 开发者源码（Clean-Room MIT：C / ARM Thumb 汇编 / 链接脚本）
│   ├── mlv2/                    # SMOD v2 加载底座与 mlv2_guard_compact
│   ├── boot/                    # 阶段 2.3 -nostdlib 极简引导壳与 SD /mods/ 热加载源码（QEMU 验证完成）
│   └── mods/
│       ├── menu_touch_full/     # MenuTouchFull.mod v3.2 源码
│       └── look_picker/         # LookPicker.mod v2.2.3、zvc_sd.h 3 层 SD 解析器与 zvc_ctl 源码
├── tools/                       # 开发者工具（ELF/ABI 门禁、α7C 2.00 布局锁、打包、引导壳/WBI 工具）
├── tests/                       # 35 项离线 + Unicorn ARMv7 仿真单元测试
├── docs/                        # 深度文档（AGENT_GUIDE / LUT_IMPORT_GUIDE / QEMU_DEV_SETUP / HANDOFF / UPSTREAM_LICENSES）
└── boot/                        # 阶段 2 极简引导壳预留目录
```

> 注：`.lab/`（个人真机备份、提取二进制、构建缓存与审计日志）、`refs/`（上游只读克隆）与 `.venv/` 均已严格写入 `.gitignore`，**本仓库不包含任何个人机身备份、序列号、证书或私有校准数据**。

---

## 🗺️ 开发路线图

- [x] **阶段 0**：环境与 ABI 门禁（`verify_elf_abi.py`）、真机只读体检与全量备份、`qemu-a7c` 离线启动闭环
- [x] **阶段 1（纯 RAM MVP）**：纯 RAM `mlv2` 第 7 页签 + `MenuTouchFull` v3.2 全触控 + `LookPicker` 18 档实时 LUT（真机验收通过）
- [x] **阶段 2.1 & 2.2（实时微调 + SD 热导入 — 当前纯 RAM 版已包含）**：全中文 UI + 6 轴硬件级实时微调（绝不写 `Backup.bin`）+ SD 卡 `/ZVC/*.bin` 只读热导入（`libInfraFsys.so` 桥接 + 8.3 短名回退 + `O_LARGEFILE`）+ `.cube` 转包 CLI（**真机实测通过**）
- [ ] **阶段 2.3（机身引导壳 + SD `/mods/` 热更新）**：`src/boot/`（含无卡跳过、`A7C_OFF` 熔断、`boot.guard`、`CPU 0` 定时器亲和修复与 WBI 检查）已通过 `qemu-a7c` Case A/B/C/D 自动冷启动终验，待补齐真机 `SD_O_LARGEFILE` QEMU 复核与人工双确认验收
- [ ] **阶段 3（扩展 `.mod`）**：独立 `.mod` 扩展（`SilentShutterUnlock`、11-bit LCD 屏显校色、构图遮罩、实验性 `FocusBracket` 等）

---

## 🙏 致谢（Acknowledgements）

本项目站在诸多优秀开源相机研究项目的肩膀上，谨向以下来源及其贡献者致以诚挚谢意（完整快照 Commit 与原始许可文本见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) 与 [`docs/UPSTREAM_LICENSES.md`](docs/UPSTREAM_LICENSES.md)）：

**底座与代码上游**

- **[`waisiwei17/sony-a7c-open-plugin`](https://github.com/waisiwei17/sony-a7c-open-plugin)**（PolyForm NC 1.0.0，v0.5.0 快照 `f67871d`）— **本项目 V5.0 的直接底座**：SD-Boot 引导链、部署工具族、`mlv2` 加载框架与全套工程文档；V5.0 合并其 v0.2.2-beta → v0.5.0 共 13 个提交
- **[`ivica00/bionz-x-research`](https://github.com/ivica00/bionz-x-research)**（MIT / 宿主机 `qemu-a7c` GPL-2.0）— SMOD v2 / `mlv2` 模块化加载架构、`MenuTouchFull`、「MODS」页签图标与 `qemu-a7c` 仿真沙盒
- **[`dino2048/ZV-E10-Custom-LUT`](https://github.com/dino2048/ZV-E10-Custom-LUT)**（GPL-3.0；早期 MIT 分支衍生出 `zvc_fl4.ko`）— `zvc_fl4` 实时色彩管线协议、实时微调、`/ZVC/` 热导入与 WBI 工程文档思路，以及分品牌滤镜包数据来源
- **[`dino2048/zv-e10-toolkit`](https://github.com/dino2048/zv-e10-toolkit)**（MIT）— Windows Sony USB Service Mode 长度分帧修复（`zve10_senser.py`）与单线程安全会话规范
- **[`ma1co/Sony-PMCA-RE`](https://github.com/ma1co/Sony-PMCA-RE)**（MIT）— Sony USB Service Mode 与 `FileControl` 底层通信协议
- **[`nolan2628/ZVE10-Plugin`](https://github.com/nolan2628/ZVE10-Plugin)**（GPL-3.0）— Cortex-A5 `softfp` / `GLIBC` ABI 校验门禁设计参考
- **[`PCIEARIA/A6400-Extra-Menu`](https://github.com/PCIEARIA/A6400-Extra-Menu)**（PolyForm NC 1.0.0，`Required Notice: Copyright 2026 A6400 Extra-Menu contributors.`）— BIONZ X 原生菜单与纯 RAM 注入早期经验参考
- **`a7c-focus-bracket`**（群内分享件，MIT）— α7C FW 2.00 真机验证的机内对焦包围实现，是 V5.0 的差异化功能之一

**滤镜素材来源**

- **[`bheesma/V-Log-Alchemy`](https://github.com/bheesma/V-Log-Alchemy)**（Apache-2.0）— 哈苏包 Phocus 渲染路径、阿莱包 ARRI Classic 709
- **[`Dathinel/rodaje-camaras`](https://github.com/Dathinel/rodaje-camaras)**（CC0-1.0）— ARRI LogC3 / AWG3 公开公式现算
- **GlassMeter by [Glass Works](https://glass-works.ai/)**（CC BY 4.0）— 柯达包风格依据：`Film looks by Glass Works, used under CC BY 4.0`
- [Luttie](https://luttie.app/luts/kodak-2383) / [Erlla/sony-a7m4-custom-firmware](https://github.com/Erlla/sony-a7m4-custom-firmware) / Adobe Camera Matching — 拟合参照，未复制其数据

> ⚠️ **未再分发的第三方素材**：ARRI 官方 LUT、用户自有的 Lightroom Export LUT 预设与其他授权不明的社区 `.cube` 原文 —— 仅本机留存用于写卡，**不进公共仓**。详见 [`release/v5.0-payload/ZVC/CREDITS.txt`](release/v5.0-payload/ZVC/CREDITS.txt)。
## ⚖️ 许可证、严禁商用与防抄袭强制署名要求（必读）

- **严格禁止任何形式商用**：本项目原创代码、逆向结论、文档、UI 设计与分发包依据 **[PolyForm Noncommercial License 1.0.0](LICENSE)** 发布，**明确禁止一切商业用途**（含收费代装/远程付费协助、闲鱼/拼多多/淘宝售卖、付费网盘或付费群分发、有偿课程/软硬件捆绑、商业引流赠品等）。
- **防止抄袭 — 引用与转载必须明确注明本仓库**：依据 [`LICENSE`](LICENSE)（`Notices` 条款）与 [`NOTICE`](NOTICE)，任何个人、媒体、视频博主或开源项目在引用、Fork、移植、二次开发、搬运或使用本项目任何研究成果（包括但不限于 `libInfraFsys.so` 三重校验桥接、`PrFILE` 8.3 短名回退、`O_LARGEFILE` 大卡修复、`SET_TEXT/SET_MODE +0x40` 勘误、`MenuTouchFull` v3.2 弹窗/BFS 机制、`hwtimer2/3` CPU 0 亲和修复、文档及二进制产物）时，**必须在显眼位置注明本仓库出处链接并完整保留 `LICENSE`、`NOTICE` 与 `THIRD_PARTY_NOTICES.md`**，不得隐去或冒充原创。标准引用模板：
  ```text
  基于开源项目：sony-a7c-open-plugin（非商业开源）
  项目地址：https://github.com/waisiwei17/sony-a7c-open-plugin
  许可证：PolyForm Noncommercial 1.0.0（严禁商用，保留原作者署名）
  ```
- **免责声明**：Sony / α7C / ILCE-7C 为 Sony Corporation 注册商标。本项目与索尼公司无关，使用者须自行了解风险并严格遵循安全指引。
