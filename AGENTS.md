# AGENTS.md — Sony α7C (ILCE-7C) 开源插件项目工程规范与生死安全红线

> **执行原则**：本文件对所有协作者与 AI Agent 具有最高强制约束力。每一轮设计、编译、仿真与真机操作前，必须逐条核对以下基线与红线；任何一项未满足或校验失败，必须**当场中止（fail-closed）**。

---

## 一、项目定位与唯一目标基线

| 维度 | 唯一锁定基线 |
| --- | --- |
| **目标机型** | Sony α7C 一代（`ILCE-7C`） |
| **固件版本锁** | **FW `2.00`**（机身 `/version.txt` 必须精确等于 `39119_05.2021111501`） |
| **SoC / 架构** | `CXD90045`（BIONZ X），4 × ARMv7 Cortex-A5 r0p1（`CPU part 0xc05`，`vfpv3-d16`，**无 NEON**） |
| **内核与用户态 ABI** | Linux `3.0.27_nl-rt106+`；动态链接器 `/lib/ld-linux.so.3`（`libc-2.11.2.so`，ARM EABI5 `softfp`） |

---

## 二、目标架构与四阶段边界（严禁擅自更改路线）

1. **底层框架**：采用 `ivica00/bionz-x-research` 的 **SMOD v2 / `mlv2 --target a7c`** 模块化纯 RAM 加载底座，以及 `qemu-a7c`（`-M sony-a7c`）作为离线仿真与回归沙盒。
2. **分阶段落地路线**：
   - **阶段 0**：宿主机环境补齐（WSL2 + ARMv7 工具链 + `qemu-a7c`）、真机只读体检与全量备份、核心二进制样本提取、本地跑通 `qemu-a7c` 离线启动。
   - **阶段 1（MVP）**：纯 RAM 模式跑通 `mlv2 --target a7c` + `MenuTouchFull`（原生菜单全触屏）+ 封装 `a7c-look-picker` 已实机验证的 α7C 2.00 `zvc_fl4.ko` 实现 18 档实时机内 LUT 与基础触控选单。
   - **阶段 2（完整体）**：为触控 LUT 面板补齐 `ZV-E10-Custom-LUT` 同款的 7 项实时微调（`zvc_pack_adjust`）与 SD 卡 `/ZVC/` 只读 FAT32/exFAT 热导入；最终设计并验收「极简机身引导壳 + SD 卡热更新 `/mods/`」两层架构（含无卡跳过、`A7C_OFF` 熔断空文件、`boot.guard` 连续失败保护与 WBI 处理）。
   - **阶段 3（扩展 `.mod`）**：以独立 SMOD v2 模块推进 `SilentShutterUnlock`、11-bit LCD 屏显校色、构图遮罩，以及实验性的 `FocusBracket.mod` 和 `Rear LCD 60 fps`。
3. **明确不做的事（Non-Goals）**：
   - **绝不**修改、重挂载为读写或刷写 `/usr` 及任何原厂固件分区。
   - **绝不**尝试跨代移植 BIONZ XR 五代菜单。
   - **绝不**在原生 `viewUnified2.so` 中硬写复杂的 LUT 调参原生页（原厂菜单页容量在布局阶段算死且打开菜单会挂起实时取景；复杂 LUT UI 一律走独立 `ux::wgtsys` 触控浮层，通过 `Mods` 的 `SMOD_V2_FLAG_ACTION` 或长按快捷键呼出）。

---

## 三、六条生死安全红线（每一轮严格执行）

### 红线 1：α7C 无已验证的硬件救砖通道（零固件写操作 & 阶段 0/1 纯 RAM 铁律）
- 严禁修改、差量烧录、`mount -o remount,rw` 或触碰 `/usr`、`/system`、`nflashaB0`、`nflashaB1` 及任何原厂固件分区。
- 在 **阶段 0 和阶段 1 全程**，**绝对禁止创建或修改 `/etc/ld.so.preload`、`/setting/zvc/zvc-boot.sh` 或任何开机自启脚本与持久钩子**。
- **分区陷阱警告**：在 α7C 上 `/tmp` 位于持久 eMMC 分区（`nflasha10`，跨重启保留），**不是内存盘**！实机实测 `/tmp_bt` 仅为 **1024 KiB（1 MiB）RAM tmpfs**，且由原厂 `libBTUtils.so` 在**蓝牙功能开启（且飞行模式关闭）时动态挂载**（关闭蓝牙后可能被卸载）；阶段 0/1 的所有临时运行文件必须严格限制在 `/tmp_bt` 且严控体积（远小于 1 MiB），部署前须确认蓝牙开启，所有真机注入一律使用纯 RAM 模式（`--no-autostart`），确保拔电池冷启动可 100% 恢复原厂态。

### 红线 2：禁止盲用跨机型地址与跨版本偏移（双重版本锁 & Fail-Closed 校验）
- 严禁把 ZV-E10、A6400（例如上游 `install_mlv2.py` 中硬编码的 A6400 `PID 149` 与 `0x15B91654` 钩子地址）或 α7C 2.02/2.03 的硬编码地址直接套用到 α7C 2.00。α7C 上 `im.elf` 的 PID 动态变化（实测如 `162`），必须通过 `pidof im.elf` 与 `/proc/<pid>/maps` 动态重定位，并先核对 `libtestcmd.so` 代码洞、钩子窗口与第 7 页签矩形槽位。
- **上游 `mlv2` PLT 偏移勘误（重要）**：实机解包校验发现上游 `bionz-x-research` 的 `a7c_layout.py` 与 `mlv2.h` 将 `SET_TEXT`（误写 `0x181c44`）与 `SET_MODE`（误写 `0x188b3c`）各少算了 `0x40` 字节；经 `.rel.plt` + `.plt` 反汇编实证，α7C 2.00 真实 Thumb PLT 入口为 `SET_TEXT = 0x181c84`、`SET_MODE = 0x188b7c`。阶段 1 起所有编译与校验**必须以 [`tools/a7c_fw200_layout.py`](tools/a7c_fw200_layout.py) 为唯一准绳**。
- 每次连接真机前，必须连续两次以只读方式核对 `/version.txt` 确认为 `39119_05.2021111501`，并对照 `tools/a7c_fw200_layout.py` 锚定的原始二进制 SHA-256 与原始字节执行只读 `--check`（`fail-closed`）：
  - `viewUnified2.so`：`1e524d4e97e6f0a1fc45e45dbbabec2f5d1a84d59d27e2d22e76f5fad73e2abe`
  - `libObj.so`：`ac07a5dfb140381bf95813a76794d83437726231a740928e590be8d4ea5dfdbd`
  - `im.elf`：`fca372d437333271f5d21c880768c02a99509bcc2629e3ba00122fb7a9f716af`
  - `libtestcmd.so`：`ebd2afaab57d26a2e3d93637768a8bb2e0fd2467f4ccbcf27707b53a64545ad5`
- 任何一项哈希、字节或版本不匹配，必须当场中止并输出诊断报告，禁止强行写入或静默刷新哈希。

### 红线 3：严禁并发执行 USB / PMCA 命令、严禁高危探测 & 人工确认门禁
- 所有通过 USB / `zv-e10-toolkit` / `camtool` / `camera_debugger` 与相机的通信，必须严格复用**单一持久单线程会话**串行执行；禁止并发启动多个连接或抢占 USB 会话。
- **严禁以下高危读取/操作**：
  - 严禁大范围 `/dev/mem` 物理内存扫描（`E0314`：导致 USB 掉线并触发整机重启）。
  - 严禁未经验证的单页 `/dev/mem` 读取（`E0647`：未映射洞区会触发 Sony 异常监视器热重启）以及对 `/dev/mem` 调用 `read()`。
  - 严禁通过读取 `/dev/stream` 抓屏（`E0297`：导致相机重启）。
  - **严禁对 SD 卡块设备做任何操作**（2026-12-15 实机事故，见 `docs/PSF_SDCARD_PLAN.md` §7）：`/proc/partitions` 里能看到 `250 10 mmca10` / `250 11 mmca10p1`，但它们只是 Sony 私有 `mmc_hwip` 硬件 IP 的 Linux 侧外壳，真实卡 I/O 由机身自己的栈完成；用 `mknod` 建节点再 `mount -o ro` 去读它，会在 dmesg 打出 `mmc_hwip_system_off` 与 `end_request: I/O error, dev mmca10`，随后相机报「无法使用此存储卡，请取出并重新插入存储卡」。SD 卡内容只允许经机身 Fsys / 引导壳 `src/boot/a7c_sd_fs.h` 路径访问。
  - 严禁在同一请求或连续无间隔脚本内执行 `ptrace` `remove` + `install`（`resume` 耗时波动可达 12 ms ~ 74 s 且必定掉 USB）。
- **相机 Shell 裁剪限制**：机内 BusyBox 没有 `sha256sum`、`xxd`、`tail`、`head`、`stat`、`df`、`ps`、`wc`、`printf`、`tr`，且 `dd` 不支持 `conv=notrunc`；所有哈希校验必须拉回宿主机计算。
- **强制人工确认门禁**：凡涉及插拔 USB、切换相机设置/USB 模式、拔电池冷启动、或首次向真机写入任何文件（含 `/tmp_bt` RAM 写入），必须先停下来向用户说明操作内容、预期效果、风险与回退方案，获得明确确认后再执行。

### 红线 4：先离线仿真与 ABI 校验，后真机验证
- 目标 CPU 为 ARMv7 Cortex-A5（`-mcpu=cortex-a5 -mfpu=vfpv3-d16 -mfloat-abi=softfp`，**严禁生成 NEON 指令**，**严禁 `EF_ARM_ABI_FLOAT_HARD (0x400)`**）。
- 用户态共享库与可执行文件默认必须兼容旧版 `GLIBC <= 2.4`（绝对上限不得超过机身 `libc-2.11.2.so`，且严禁引入 `libstdc++.so` / `libgcc_s.so` 与 RWX `PT_LOAD` 段）；裸二进制 payload 必须使用 `-Wl,--build-id=none`；Linux 3.0 内核模块 `.ko` 必须使用 ARM 模式编译，禁止生成内核加载器不支持的 Thumb `MOVW/MOVT`（reloc 47/48）。
- 所有交叉编译产物必须先通过 `python tools/verify_elf_abi.py` 自动校验和 `qemu-a7c` / Unicorn 离线回归测试；未通过离线验证的代码禁止上真机。

### 红线 5：WBI 暖启动快照与 `Backup.bin` 色彩残留约束
- 涉及色彩矩阵或曲线修改的功能，必须优先走 `zvc_fl4.ko` 纯内存管线挂钩路径，禁止污染会被 `Backup_write` / `Backup_write_multi` 写入原厂 `/setting/Backup.bin`（如单元 `0x30001`）的静态源表；若存在写入风险，必须在退出/关机流程中强制先关闭并还原参数并读回校验。
- 向 `zvc_fl4.ko` 发起 `FD_APPLY (0x7E5D)` 时，内核将 `r1`（打包调整字，要求 `packed >> 28 == 0` 且 `strength10` 位于 `1..10`）与 `r2`（槽号 `0..18`）直接当作整数值而非缓冲区指针，必须通过内联 `svc #0` 寄存器传参；且 USB Service Mode 会挂起实时取景，验证画面变更需按规范安全断开 USB 后在实景下观察。
- 阶段 0/1 对 `nflasha5`（60 MiB `WBI1` 暖启动休眠镜像）仅限只读分析与提取 `submicro_frames.bin`，严禁写入；阶段 2 凡涉及自启或加载状态变更的验收步骤，必须明确提示处理 WBI 暖启动镜像并执行拔电池 30 秒以上冷启动。

### 红线 6：数据隐私与开源许可证卫生
- 相机备份（含 `/setting`、`/cert` 私人证书与校准数据）、原始二进制、QEMU 磁盘镜像、编译中间文件和日志统一放入 `.lab/`，上游参考仓库统一放入 `refs/`，均在 `.gitignore` 中严格忽略，严禁提交到版本库。
- 严格记录上游代码出处与许可证边界（详见 [docs/UPSTREAM_LICENSES.md](docs/UPSTREAM_LICENSES.md)）：
  - `a7c-look-picker`（UI 浮层与 guard）及 `A6400-Extra-Menu` 为 **PolyForm Noncommercial 1.0.0**，**严格限非商业用途**，且不得与 GPL-3.0 代码直接混编为同一二进制产物。
  - `ZV-E10-Custom-LUT`（当前 HEAD）及 `ZVE10-Plugin` 为 **GPL-3.0**；`bionz-x-research` 与 `zv-e10-toolkit` 为 **MIT**（其中 `bionz-x-research/emulators/qemu-a7c` 为宿主机端 GPL-2.0 QEMU 仿真器，不链接进相机产物）。
  - 复用任何上游源码或预编译件时，必须完整保留原始版权声明与 `Required Notice:`。
