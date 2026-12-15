# 上游参考仓库出处与许可证边界（Upstream Provenance & Licenses）

所有上游参考仓库均以只读形式克隆于 `refs/`（已在 `.gitignore` 中忽略，当前精确快照记录于 `refs/UPSTREAM_MANIFEST.json`）。本项目任何引用或封装上游代码/预编译件的产物，必须严格遵守下表各仓库的许可证与兼容性边界。

---

## 一、上游仓库与许可证清单

| 仓库 | 本地克隆 Commit（HEAD） | 许可证 | 本项目参考/复用范围 | 关键合规约束 |
| --- | --- | --- | --- | --- |
| [`ivica00/bionz-x-research`](https://github.com/ivica00/bionz-x-research) | `5fcef14f0c441312f91a66c4a91d5572081e1b00` | **MIT**（`emulators/qemu-a7c`、`a6400`、`a6000` 为 **GPL-2.0**） | SMOD v2 / `mlv2 --target a7c` 加载底座、`a7c_layout.py`、`MenuTouchFull`、阶段 3 `.mod` 扩展、`qemu-a7c` 离线沙盒 | MIT 部分可与本项目自由集成并保留版权声明；`qemu-a7c` 为独立宿主机端 GPL-2.0 仿真器，不链接进相机端产物 |
| [`waisiwei17/sony-a7c-open-plugin`](https://github.com/waisiwei17/sony-a7c-open-plugin) | 底座 `f67871da6ef40f407da8bd3b906baab14d508aa5`（v0.5.0）；增量 `50ff2c5`（v0.5.1，仅 ScreenCal.mod / MenuTouchFull.mod 两个预编译件） | **PolyForm Noncommercial 1.0.0** | **V5.0 的直接底座**：SD-Boot 引导链、部署工具族、`mlv2` 加载框架、`ScreenCal.mod` 等 mod、`release/v0.3-sd-boot/` 完整装机包与工程文档；V5.0 合并其 v0.2.2-beta → v0.5.0 共 13 个提交 `5c06087`；2026-12-16 增量同步其 v0.5.1 的 ScreenCal v2.2.3 与 MenuTouchFull v3.5.4 两个预编译件（SD 卡载荷与纯 RAM 载荷各一份） | **PolyForm NC 1.0.0 严格限非商业用途**；必须保留原 `Required Notice:` 声明原文，且分发时须同时注明本仓地址与上游底座地址 |
| [`dino2048/ZV-E10-Custom-LUT`](https://github.com/dino2048/ZV-E10-Custom-LUT) | `a30b0180b7cffffc8d2d37266976d37e34464729` | **GPL-3.0**（早期历史快照曾为 MIT，`a7c-look-picker/vendor/zvc_fl4.ko` 源自该早期 MIT 分支） | 7 项实时微调（`zvc_pack_adjust`）设计、SD 卡 `/ZVC/` 只读 FAT32/exFAT 热导入方案、`boot.guard` 与 WBI 文档思路 | **GPL-3.0 强传染性**：若直接链接或衍生其当前 HEAD（GPL-3.0）代码，对应产物必须整体采用 GPL-3.0，且**严禁混入** PolyForm NC 1.0.0 代码 |
| [`dino2048/zv-e10-toolkit`](https://github.com/dino2048/zv-e10-toolkit) | `c7dc46e681d6d0d14e4db1b14d59d3611ed04018` | **MIT** | Windows USB / Service Mode 通信规范、单线程持久会话、安全备份与下线流程 | 保留 MIT 版权与许可声明 |
| [`nolan2628/ZVE10-Plugin`](https://github.com/nolan2628/ZVE10-Plugin) | `b5ebe44b5b0c2fb500187f883eaa6e5e5bfea47e` | **GPL-3.0** | 参考其 `tools/verify_elf_abi.py` 的 ELF32/ARM/GLIBC 检查思路（本项目 `tools/verify_elf_abi.py` 为独立零依赖重写实现） | 若直接复用其源码，须遵守 GPL-3.0 约束 |
| [`PCIEARIA/A6400-Extra-Menu`](https://github.com/PCIEARIA/A6400-Extra-Menu) | `542bac010c4e90dd5f01e79ee4e8fe166ae34706` | **PolyForm Noncommercial 1.0.0** | 参考早期原生菜单/RAM 注入经验与反面边界（`Required Notice: Copyright 2026 A6400 Extra-Menu contributors.`） | **严格限非商业用途**；须保留 `Required Notice:`；不得与 GPL-3.0 二进制混编 |
| [`ma1co/Sony-PMCA-RE`](https://github.com/ma1co/Sony-PMCA-RE) | `a82f5baaa8e9c3d9f28f94699e860fb2e48cc8e0` | **MIT** | `pmca.usb.sony` / `pmca.commands.usb` USB 服务模式与只读 `FileControl` 传输层 | 保留 MIT 版权与许可声明 |


> **关于本仓自身**：`harrisonzhenghanyu-web/a7c-look-picker`（快照 `343c6199`）是**本仓的前身**，而非外部上游 —— V5.0 即发布在该仓的 `v5.0` 分支上。其阶段成果（α7C FW 2.00 实机验证的 `zvc_fl4.ko`、`FD_APPLY (0x7E5D)` 寄存器传参协议与 `ux::wgtsys` 触控浮层路径）已并入本仓，其中 `zvc_fl4.ko` 按原 `NOTICE` 以 **MIT** 分发。

### 一之二、滤镜素材来源（V5.0 新增）

| 来源 | 许可证 | 本项目使用范围与边界 |
| --- | --- | --- |
| [`bheesma/V-Log-Alchemy`](https://github.com/bheesma/V-Log-Alchemy) | **Apache-2.0** | 哈苏包（`哈苏-5款.bin`）的 Hasselblad Phocus 渲染路径；阿莱包（`阿莱-2款.bin`）的 ARRI Classic 709。**未 vendor 官方 ARRI 文件** |
| [`Dathinel/rodaje-camaras`](https://github.com/Dathinel/rodaje-cameras) | **CC0-1.0** | ARRI LogC3 EI 800 / AWG3 → Rec.709 渲染，**仅用各厂商公开公式现算**，不含任何第三方 LUT |
| GlassMeter by [Glass Works](https://glass-works.ai/) | **CC BY 4.0** | 柯达包中 13 款与 CineStill 800T 的风格依据。Required credit：`Film looks by Glass Works, used under CC BY 4.0` |
| [Luttie Kodak 2383 Print](https://luttie.app/luts/kodak-2383) | 社区公开参考 | 柯达包中 Kodak 2383 的拟合参照 |
| [Erlla/sony-a7m4-custom-firmware](https://github.com/Erlla/sony-a7m4-custom-firmware) | 社区公开参考 | 徕卡包中 M9 Standard / M9 Embedded / M10-R Standard 的拟合参照 |
| Adobe Camera Matching profiles | 专有，仅作拟合参照 | 理光 GR III 6 款与徕卡 M8 / D-Lux 7 的拟合参照；**未复制其 profile 数据** |

**⚠️ 未再分发的第三方素材**（仅本机留存用于写卡，**不进公共仓**）：ARRI 官方 LogC3/LogC4 LUT Package 与 Look Library（只有下载、无再分发授权）、其他社区 `.cube` 原文（授权不明）。公开仓随附的 10 包 / 98 款与卡片完全一致，逐包出处见 `release/v5.0-payload/ZVC/CREDITS.txt`。
---

## 二、许可证隔离与工程落地原则

1. **禁止 GPL-3.0 与 PolyForm Noncommercial 1.0.0 混编**：
   - PolyForm Noncommercial 1.0.0 附加了“仅限非商业用途”限制，与 GPL-3.0（禁止附加额外商业使用限制）互不兼容。
   - 本项目的 **SMOD v2 加载器底座（`mlv2 --target a7c`）** 与 **扩展 `.mod`（如 `MenuTouchFull`）** 遵循 `bionz-x-research` 的 **MIT** 路线。
   - 阶段 1/2 封装 `zvc_fl4.ko`（MIT 来源）与独立触控浮层 UI 时：
     - 若仅参考协议与独立自研实现（不拷贝 GPL-3.0 源码），可保持模块独立授权；
     - 若需直接基于 `a7c-look-picker` 的 UI 代码衍生，则该独立模块需标注 PolyForm Noncommercial 1.0.0 并与任何 GPL-3.0 源码保持严格二进制与源码边界隔离；
     - 若未来某模块采用 `ZV-E10-Custom-LUT` 当前 HEAD 的 GPL-3.0 代码（如其独立 exFAT 解析器源码），该模块必须独立打包并以 GPL-3.0 发布，不得包含 PolyForm NC 代码。
2. **保留全部原始声明**：
   - 在 `mods/` 中引入或封装任何上游预编译件/代码时，必须在同目录 `README.md` / `NOTICE` 中明确标注上游仓库 URL、Commit SHA 与完整许可文本。
