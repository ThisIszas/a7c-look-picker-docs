# 致谢与第三方上游许可声明（Acknowledgements & Third-Party Notices）

本项目得以落地，离不开开源相机逆向与微单插件社区诸多先行者的研究、工具与公开文档。
以下完整列出本项目参考、研究或按原许可证封装调用的**全部上游来源**，致以诚挚感谢，并严格保留其原始版权与许可声明。

> **V5.0 说明**：本文件已于 V5.0 重写。自 V5.0 起，本项目以
> [`waisiwei17/sony-a7c-open-plugin`](https://github.com/waisiwei17/sony-a7c-open-plugin)
> **v0.5.0**（快照 `f67871d`）为底座，合并其 **13 个提交**（v0.2.2-beta → v0.5.0）后叠加本项目的差异化功能。
> 此前版本沿用的「7 个 / 8 个上游仓库」表述已作废，以本文件为准。
> **V5.1 增量**：`payloads/02_mods/ScreenCal.mod`（v2.2.3）与
> `payloads/02_mods/MenuTouchFull.mod`（v3.5.4）两个预编译件已于 2026-12-16 增量同步自
> 同仓 **v0.5.1**（快照 `50ff2c5`），许可同为 PolyForm Noncommercial 1.0.0，
> 本文件与 NOTICE 的 Required Notice 原文继续适用。

---

## 一、底座与代码上游

### 1.1 直接底座

| 上游仓库 | 快照 Commit | 原始许可证 | 本项目致谢与使用范围 |
| --- | --- | --- | --- |
| [`waisiwei17/sony-a7c-open-plugin`](https://github.com/waisiwei17/sony-a7c-open-plugin) | `f67871d`（v0.5.0） | **PolyForm Noncommercial 1.0.0** | **本项目 V5.0 的直接底座**。致谢其 SD-Boot 引导链、`deploy_a7c_beta.py` 部署工具族、`mlv2` 加载框架、`ScreenCal.mod` / `AspectCrop.mod` / `ShutterSound.mod` 等 mod、`release/v0.3-sd-boot/` 完整装机包与全套工程文档。本项目合并其 v0.2.2-beta → v0.5.0 共 **13 个提交**（`5c06087`），按语义解决 25 处冲突，并保留上游全部 `Required Notice:` 与 `LICENSE` 原文；2026-12-16 增量同步其 v0.5.1（快照 `50ff2c5`）的 `ScreenCal.mod` v2.2.3 与 `MenuTouchFull.mod` v3.5.4 两个预编译件（纯 RAM 载荷 `payloads/02_mods/`）。 |

### 1.2 加载框架与协议

| 上游仓库 | 快照 Commit | 原始许可证 | 本项目致谢与使用范围 |
| --- | --- | --- | --- |
| [`ivica00/bionz-x-research`](https://github.com/ivica00/bionz-x-research) | `5fcef14f` | **MIT**（宿主机 `emulators/qemu-a7c` 等为 **GPL-2.0**） | 致谢其开创性的 SMOD v2 / `mlv2` 模块加载架构、`MenuTouchFull` 思路、`qemu-a7c` 离线仿真器，以及 `mods/mods_tab_look/mods_tab_icon.rle` 的「MODS」页签图标（96×66 RGBA4444，三状态）——本项目 `src/mlv2/mtl_icon_rle.h` 直接使用该图标数据（MIT）。本项目在 `src/mlv2/` 与 `src/mods/menu_touch_full/` 中保留完整 MIT 声明，并独立完成 α7C FW 2.00 PLT `+0x40` 偏移勘误、精简动态链接 `mlv2_guard_compact`、1,500+ 子类弹窗与 `Fn` 精确触控重写；α7C 的 alcor 钩子（`src/mlv2/mlv2_mtl.S`）为按本机固件实测布局重写的独立实现。 |
| [`dino2048/ZV-E10-Custom-LUT`](https://github.com/dino2048/ZV-E10-Custom-LUT) | `a30b0180` | **GPL-3.0**（早期 MIT 分支衍生出 `zvc_fl4.ko`） | 致谢其开创性的 `zvc_fl4` 实时 LUT 管线、`FD_*` 协议与 7 项微调 / `/ZVC/` 热导入 / WBI 工程文档思路，以及 v0.3.2 分支的**分品牌滤镜包数据**（本项目 `/ZVC/` 的索尼 / 富士 / 徕卡 / 柯达 / 理光 5 个品牌包由其数据转换而来）。本项目未拷贝其当前 HEAD 的 GPL-3.0 源码，仅按 MIT 许可调用早期 MIT 分支移植件 `zvc_fl4.ko`，并参考公开文档设计独立路线。 |
| [`dino2048/zv-e10-toolkit`](https://github.com/dino2048/zv-e10-toolkit) | `c7dc46e6` | **MIT** | 致谢其 Windows 下 Sony USB Service Mode 长度分帧修复（`zve10_senser.py`）与单线程安全会话规范。`release/beta-stage1-ram/vendor_usb/zve10_senser.py` 完整保留其 MIT 许可。 |
| [`ma1co/Sony-PMCA-RE`](https://github.com/ma1co/Sony-PMCA-RE) | `a82f5baa` | **MIT** | 致谢开源索尼相机 USB 逆向基石项目 `Sony-PMCA-RE`。`release/beta-stage1-ram/vendor_usb/pmca/` 仅封装其纯 Python MIT USB 传输层并完整保留原许可。 |
| [`nolan2628/ZVE10-Plugin`](https://github.com/nolan2628/ZVE10-Plugin) | `b5ebe44b` | **GPL-3.0** | 致谢其在 Cortex-A5 `softfp` / `GLIBC` ABI 门禁方面的工程经验参考（本项目的 `tools/verify_elf_abi.py` 为零依赖独立重写实现，未拷贝其 GPL-3.0 源码）。 |
| [`PCIEARIA/A6400-Extra-Menu`](https://github.com/PCIEARIA/A6400-Extra-Menu) | `542bac01` | **PolyForm Noncommercial 1.0.0** | 致谢其在 BIONZ X 原生菜单与纯 RAM 注入领域的早期探索与经验总结。`Required Notice: Copyright 2026 A6400 Extra-Menu contributors.` |

### 1.3 社区分享件

| 来源 | 许可证 | 本项目致谢与使用范围 |
| --- | --- | --- |
| `a7c-focus-bracket`（群内分享件，无公开仓库地址） | **MIT** | 致谢其 **α7C FW 2.00 真机验证**的机内对焦包围实现：InfraInput 按键注入（S1/S2 快门 + `FOCUS_DRIVE_NEAR_FAR` 带符号步进）、拍摄完成事件 `0x202D0006` 判定、5–30 张无人值守包围。本项目按 MIT 封装其状态机与后端（`src/mods/focus_bracket/`，含原 LICENSE 与 MIT 原件），并为 mlv2 框架重编为 softfp、无 libc、GOT 走 RLC1 重定位。 |

---

## 二、滤镜素材来源（V5.0 新增）

以下为 V5.0 新增滤镜包所依据的公开渲染路径与参考素材出处：

| 来源 | 许可证 | 用途与边界 |
| --- | --- | --- |
| [`bheesma/V-Log-Alchemy`](https://github.com/bheesma/V-Log-Alchemy) | **Apache-2.0** | 哈苏包（`哈苏-5款.bin`）的 Hasselblad Phocus 渲染路径；阿莱包（`阿莱-2款.bin`）的 ARRI Classic 709。**未 vendor 官方 ARRI 文件** |
| [`Dathinel/rodaje-camaras`](https://github.com/Dathinel/rodaje-camaras) | **CC0-1.0** | ARRI LogC3 EI 800 / AWG3 → Rec.709 渲染，**仅用各厂商公开公式现算**，不含任何第三方 LUT |
| GlassMeter by [Glass Works](https://glass-works.ai/) | **CC BY 4.0** | 柯达包中 13 款与 CineStill 800T 的风格依据。Required credit：`Film looks by Glass Works, used under CC BY 4.0` |
| [Luttie Kodak 2383 Print](https://luttie.app/luts/kodak-2383) | 社区公开参考 | 柯达包中 Kodak 2383 的拟合参照 |
| [Erlla/sony-a7m4-custom-firmware](https://github.com/Erlla/sony-a7m4-custom-firmware) | 社区公开参考 | 徕卡包中 M9 Standard / M9 Embedded / M10-R Standard 的拟合参照 |
| Adobe Camera Matching profiles | 专有，仅作拟合参照 | 理光 GR III 6 款与徕卡 M8 / D-Lux 7 的拟合参照；**未复制其 profile 数据** |

**⚠️ 未再分发的第三方素材**（仅本机留存用于写卡，**不进公共仓**，见 `release/v5.0-payload/ZVC/CREDITS.txt`）：

- ARRI 官方 LogC3/LogC4 LUT Package 与 Look Library —— 只有下载、无再分发授权
- 哈苏蓝调 01/02/03 三款 Lightroom Export LUT 预设 —— 授权不明
- 星星推荐 8 款用户预设 —— 授权不明
- 其他社区 `.cube` 原文 —— 授权不明

**⚠️ 未再分发的第三方素材**（仅本机留存用于写卡，**不进公共仓**）：ARRI 官方 LogC3/LogC4 LUT Package 与 Look Library（只有下载、无再分发授权）、其他社区 `.cube` 原文（授权不明）。公开仓随附的 10 包 / 98 款与卡片完全一致，逐包出处见 `release/v5.0-payload/ZVC/CREDITS.txt`。

---

## 三、随 Beta 包分发的上游 MIT 组件完整许可声明

以下 MIT 版权与许可声明适用于随本仓库及 `release/beta-stage1-ram/` 一同分发的上游 MIT 组件：

1. **`bionz-x-research` (`mlv2` / SMOD v2 架构参考与衍生)**：`Copyright (c) 2026 ivica00` (MIT License)
2. **`zvc_fl4.ko`（源自早期 MIT `ZV-E10-Custom-LUT` α7C 移植件）与 `zve10_senser.py` (`zv-e10-toolkit`)**：`Copyright (c) 2026 dino2048` (MIT License)
3. **`Sony-PMCA-RE` (`pmca/` USB 通信层)**：`Copyright (c) 2015 ma1co` (MIT License)
4. **`a7c-focus-bracket`（机内对焦包围状态机与 Sony FW 2.00 后端）**：`Copyright (c) 2026 a7c-focus-bracket contributors`、`Copyright (c) 2026 DevCrashDay` (MIT License)

```text
Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## 四、本仓库原创成果的署名、非商业与社区 `.cube` LUT 引用规范

1. **本仓库原创产出（[`LICENSE`](https://github.com/harrisonzhenghanyu-web/a7c-look-picker/blob/v5.0/LICENSE) + [`NOTICE`](https://github.com/harrisonzhenghanyu-web/a7c-look-picker/blob/v5.0/NOTICE)）**：
   - 本仓库汇总发布页面、文档、工具、UI 设计及编译分发包采用 **PolyForm Noncommercial License 1.0.0**，**严禁任何商业用途**。
   - **底座署名**：V5.0 建立在 `waisiwei17/sony-a7c-open-plugin` v0.5.0 之上，任何引用、移植、二次开发或分发**必须同时**注明本仓地址 <https://github.com/harrisonzhenghanyu-web/a7c-look-picker/tree/v5.0> **与**上游底座地址 <https://github.com/waisiwei17/sony-a7c-open-plugin>，并保留上游 `Required Notice:` 声明原文。
   - 任何引用、移植、二次开发或分发，均必须在显眼位置注明本仓库来源 <https://github.com/harrisonzhenghanyu-web/a7c-look-picker> 并保留 `LICENSE`、`NOTICE` 与根目录 `THIRD_PARTY_NOTICES.md`。
2. **第三方开源 `.cube` 3D LUT 素材说明**：
   - 用户如自行使用 `tools/a7c_pack_lut_bundle.py` 将社区开源 `.cube` LUT（例如采用 MIT 或 CC-BY-4.0 许可的公开胶片/电影模拟 LUT）打包进 SD 卡 `/ZVC/*.bin` 分享给他人进行非商业测试，请务必遵循原 `.cube` 作者的许可证要求，在旁附带 `CREDITS.txt` 注明原 LUT 仓库、作者姓名与许可证类型，切勿将他人的开源 LUT 当作自有商业素材售卖。
