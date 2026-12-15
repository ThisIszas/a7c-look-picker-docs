# Sony α7C (ILCE-7C FW 2.00) 纯 RAM 安全体验包（MenuTouchFull v3.5.4 + LookPicker v2.2.3）

> 仓库主页：**https://github.com/waisiwei17/sony-a7c-open-plugin**

本目录是一个**开箱即用的独立纯 RAM 部署分发包**（无需下载整个源码仓库、无需 WSL2 / ARM 编译器 / QEMU）。

## 目录结构（已分类打包）

- `DEPLOY_FOR_AGENT.md` — **面向 AI Agent 的一键安全部署手册**（可直接交给任意 AI Agent 照步骤帮你部署）
- `LUT_IMPORT_GUIDE.md` — **SD 卡 `/ZVC/` LUT 打包、导入与 `无包` 诊断码说明手册**
- `deploy_a7c_beta.py` — 独立纯 RAM 部署器（仅写 `/tmp_bt` 内存盘，含双遍 FW `2.00` 版本锁与逐字节读回校验）
- `a7c_pack_lut_bundle.py` — 零额外依赖 `.cube` 3D LUT 转包与拼包工具（支持将开源 `.cube` 转为 SD 卡 `/ZVC/*.bin` 滤镜合集包）
- `requirements.txt` — 仅 3 个 Python 依赖（`pyusb`、`libusb-package`、`pycryptodomex`）
- `MANIFEST.sha256` — 相机端产物的精确 SHA-256 清单（基础载荷 10 份 `194,904 B ≈ 190.3 KiB` + 持久开机链 3 份 `180,437 B`）
- `LICENSE` / `NOTICE` / `THIRD_PARTY_NOTICES.md` — **PolyForm Noncommercial 1.0.0** 授权、严禁商用与防抄袭强制署名声明及上游开源致谢
- `payloads/` — 分类后的相机端产物：
  - `01_loader/`：`mlv2_guard_compact.elf`、`core.bin`、`mlv2.req`（SMOD v2 加载底座）
  - `02_mods/`：`MenuTouchFull.mod`（v3.5.4 原生菜单 + 1,500+ 子类居中弹窗 + `Fn` 12 宫格触控）、`LookPicker.mod`（v4 全中文玻璃侧栏：18 档内置 LUT + 6 轴纯内存实时微调 + SD 卡 `/ZVC/` 热导入）、`AspectCrop.mod`、`ShutterSound.mod`、`ScreenCal.mod`（v2.2.3）、`FocusBracket.mod`
  - `03_lut_kernel/`：`zvc_fl4.ko`（MIT 实时色彩管线内核模块）、`zvc_ctl.elf`（18 档目录加载器）、`NOTICE_MIT.txt`
- ⚠️ **V5.1 范围说明**：本纯 RAM 包里的 `ScreenCal.mod`（v2.2.3）与 `MenuTouchFull.mod`（v3.5.4）已同步自上游 **v0.5.1**（快照 `50ff2c5`）；但**不含「黑柔」模块**（`PsfTable.mod`）—— 黑柔随 SD 卡载荷（`release/v0.3-sd-boot`）与 `mist-overlay` 增量包交付。`a7c-v50.tar` 开机链仍是 V5.0 验收过的构件，相机单独重启会回到 tar 内的旧版模块，需要上游 v0.5.1 版本请重新连电脑跑一次 `--mode deploy`。
- `vendor_usb/` — 内置精简 MIT USB 通信层（源自 `Sony-PMCA-RE` 与 `zv-e10-toolkit`，附完整 MIT 许可）

## 3 步快速上手（人类手动 / Agent 自动皆可）

```powershell
# 1. 安装极简依赖并离线校验 9 份产物 SHA-256
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B deploy_a7c_beta.py --mode verify-local

# 2. 相机设为「USB 大容量存储」、开机连线（Windows 首次需用 Zadig 为 054C:0D29 与 054C:0336 绑定 libusb-win32）
.\.venv\Scripts\python.exe -B deploy_a7c_beta.py --mode check-only

# 3. 确认体检通过后，执行纯 RAM 部署（零固件写入，拔电池 30 秒 100% 还原）
.\.venv\Scripts\python.exe -B deploy_a7c_beta.py --mode deploy
```

## 快速将开源 `.cube` 电影滤镜打包到 SD 卡 `/ZVC/`

```powershell
# 例：把本地几份开源 .cube LUT 打包为 SD 卡 F:\ZVC\my_film.bin（单包 1～18 档）
python a7c_pack_lut_bundle.py pack --output F:\ZVC\my_film.bin "lut1.cube:柯达电影 2383" "lut2.cube:经典正片 CC"
python a7c_pack_lut_bundle.py inspect F:\ZVC\my_film.bin
```

将 SD 卡插回相机并完成纯 RAM 部署后，进入 `MENU → ★ (Mods) → Look Picker → [导入]` 即可选中热切换，详细说明见同目录 [LUT_IMPORT_GUIDE.md](LUT_IMPORT_GUIDE.md) 与 [DEPLOY_FOR_AGENT.md](DEPLOY_FOR_AGENT.md)。

---

> **严禁商用与强制署名声明**：本项目原创源码、文档、UI 设计与分发包基于 **PolyForm Noncommercial License 1.0.0** 发布，**严格禁止任何形式商用**（含收费代装、付费群/网盘分发、商业捆绑销售等）。任何引用、转载、二次开发或分发，必须在显眼位置注明来源仓库 **[https://github.com/waisiwei17/sony-a7c-open-plugin](https://github.com/waisiwei17/sony-a7c-open-plugin)** 并完整保留 `LICENSE`、`NOTICE` 与 `THIRD_PARTY_NOTICES.md`。
