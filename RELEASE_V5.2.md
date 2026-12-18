# Sony α7C (ILCE-7C) V5.2 发布说明

> **本发布基于上游** [waisiwei17/sony-a7c-open-plugin](https://github.com/waisiwei17/sony-a7c-open-plugin) **v0.5.1**（快照 `50ff2c5`）
> **许可证**：PolyForm Noncommercial License 1.0.0（严禁任何商业用途）
> **目标机型**：Sony α7C（`ILCE-7C`），原厂固件 **Ver. 2.00**（build `39119_05.2021111501`），**唯一锁定**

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

## 二、V5.2 更新了什么

### 2.1 ★ 下线「黑柔」模块（PSF 注入）

V5.1 曾随 SD 卡载荷提供一个「黑柔」模块（第 7 页 `★ (Mods)` → 弱 / 中 / 高 三档柔化）。
**V5.2 起该模块连同它的源码、离线工具、单测与增量包一并从本项目整体下线，不再随任何包分发。**

| 项 | 变化 |
| --- | --- |
| 卡面 `/mods/` | 7 个 `.mod` → **6 个 `.mod`** |
| 增量包 | `mist-overlay.zip` **不再产出** |
| 第 7 页菜单 | 不再出现「黑柔」行 |
| 已装机的机器 | 删掉卡上 `/mods/PsfTable.mod` 即可；不删也只是多一行无效菜单项，**不会改变画面** |

**下线说明**：该功能依赖在运行时覆盖机身的 `/usr/sabin/dcv_psf_table_still.bin`，能力边界在开发期已实测确认 —— 只能做 **7×11 的线性局部滤波**（柔化 + 边缘光晕），实现不了原厂 Black Mist 的**压暗部 / 奶白纱 / 降饱和**；真机上的柔化量也比离线仿真保守约 1.5–2 倍。按项目决定整体下线，不再维护。

> 该模块本来就是纯 RAM（tmpfs + bind mount）运行，不写闪存、不改 `/usr`。拔电池即还原，机身侧无残留。

### 2.2 ★ 同步上游 v0.5.1 的两个插件

| 插件 | V5.0 | V5.2 |
| --- | --- | --- |
| `ScreenCal.mod` | 14056 B | **16516 B（v2.2.3）** |
| `MenuTouchFull.mod` | 5104 B | **11568 B（v3.5.4）** |

两个二进制取自上游 v0.5.1（`50ff2c5`），仓库里的 `MANIFEST.sha256` 与部署器 pin 表同步更新，CI 清单自检逐条核对。

**两条安装路径都换成了这两个二进制**：SD 卡载荷（`release/v0.3-sd-boot/sd_card_files/mods/`）与纯 RAM 体验包（`release/beta-stage1-ram/payloads/02_mods/`）各一份。

### 2.3 ★ 载荷现状

| 包 | 内容 |
| --- | --- |
| `ram.zip` | 纯 RAM 体验包：6 个 `.mod` + 引导壳，**不需要 SD 卡底座** |
| `sd-boot.zip` | SD 卡底座 + **6 个 `.mod`** + **10 个滤镜包 / 98 款** |
| `card-overlay.zip` | 只含 `/ZVC/` 的 10 个滤镜包 / 98 款（叠加到已有卡面） |
| `optional-soft-skin.zip` | 可选的 `SoftSkinMenu.mod`（实验性，默认不装） |

---

## 三、如何安装 / 从 V5.0 升级

完整步骤见包内 `DEPLOY_FOR_AGENT.md` / `MANUAL_INSTALL.md`；下面是从 V5.0 升到 V5.2 的最短路径。

### 3.1 前置条件

- 机身 **Sony α7C（ILCE-7C）**，原厂固件 **2.00**
- 一张 **FAT32 或 exFAT** 的 SD 卡
- **相机设置（必做）**：`MENU → 网络 → 蓝牙设置 → 蓝牙功能 = 开`、飞行模式 = 关、`MENU → 设置 → USB 连接 = 大容量存储器`
  - ⚠️ `/tmp_bt`（1 MiB 内存盘）由原厂蓝牙服务按需挂载，蓝牙没开时它根本不存在，部署器会报 `[ACTION_NEEDED] /tmp_bt is NOT mounted` 并中止。
- 一个**电脑 SD 卡读卡器**（装完 Zadig 后相机直连电脑不再当 U 盘，**必须先写卡、再装机身引导**）
- 电脑：Windows + Python 3.10+（macOS / Linux 同样可用）

### 3.2 写卡 + 装机身引导

1. 下载新的 `a7c-open-plugin-v5.2-sd-boot.zip` 并解压；
2. 用读卡器把卡接上电脑，重新写卡（这一步会带上更新后的 ScreenCal / MenuTouchFull）：

   ```bash
   python -B deploy_a7c_sd_boot.py --mode verify-local                # 离线自检，不接相机
   python -B deploy_a7c_sd_boot.py --mode prepare-sd --sd-dir F:      # 用读卡器写卡
   python -B deploy_a7c_sd_boot.py --mode check-only --usb-backend auto
   python -B deploy_a7c_sd_boot.py --mode install --confirm-install --usb-backend auto
   ```

   Windows 可直接双击包内的 `install_windows.bat`。
3. **冷启动**：关机 → **拔电池静置 30 秒以上** → 装回开机；
4. **拔掉 USB 线，在机身里普通按一下 MENU** → 第 7 页 `★ (Mods)` 出现，进去能看到 **6 个模块**。

> ⚠️ 第 4 步别省。卡上 `/mods` → `/tmp_bt/mods` 的同步是 **core 被菜单触发**时才做的；USB 插着时机身把卡让给 PC，自身不挂载（`/proc/mounts` 里没有 mmc/sd 行是**正常状态**，不是故障）。

### 3.3 只换滤镜包

只要滤镜包：`a7c-open-plugin-v5.2-card-overlay.zip` → 解压后把 `ZVC/*.bin` 拷到卡根的 `/ZVC/`。

**自己制作滤镜包**（零依赖，MIT）：

```bash
python a7c_pack_lut_bundle.py convert-cube -i my.cube -o my.zvelook --id my-01 --name "我的滤镜"
python a7c_pack_lut_bundle.py pack -o pack.bin my.zvelook:显示名
python a7c_pack_lut_bundle.py inspect pack.bin
```

**硬约束**：机身外置包上限 **12 个**（超限静默丢弃），单包 **1–18 款**。

### 3.4 只用纯 RAM 体验包（`ram.zip`）

`a7c-open-plugin-v5.2-ram.zip` 是**不需要 SD 卡底座**的纯内存方案，`ScreenCal` / `MenuTouchFull` 已同步到上游 v0.5.1 版本。请注意一点：

- 它的开机自启 tar（`a7c-v50.tar`）仍是 **V5.0 验收过的构件**，相机单独重启会回到 tar 内的旧版 `ScreenCal` / `MenuTouchFull`；需要上游 v0.5.1 版本时，重新连电脑跑一次 `deploy_a7c_beta.py --mode deploy` 即可覆盖回去。

---

## 四、已知限制与尚未验证项

- **纯 RAM 路径的 `a7c-v50.tar` 开机链仍是 V5.0 构件**，不是本次更新的上游 v0.5.1 二进制（见 3.4）。
- 机身侧第 7 页的逐项实机复核（6 个模块逐个点开）在本版本随载荷更新一并复验。

---

## 五、许可与出处

- **上游底座**：[waisiwei17/sony-a7c-open-plugin](https://github.com/waisiwei17/sony-a7c-open-plugin) **v0.5.1**（`50ff2c5`）— PolyForm Noncommercial 1.0.0。
- 全部第三方与上游的出处、快照 Commit 与原始许可证见 `THIRD_PARTY_NOTICES.md` 与 `docs/UPSTREAM_LICENSES.md`。
- ⚠️ 本项目与所有上游内容**严禁任何商业用途**（PolyForm NC 1.0.0）。
