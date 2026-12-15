# Sony α7C (ILCE-7C) V5.0 发布说明

> **本发布基于上游** [waisiwei17/sony-a7c-open-plugin](https://github.com/waisiwei17/sony-a7c-open-plugin)
> **许可证**：PolyForm Noncommercial License 1.0.0（严禁任何商业用途）
> **目标机型**：Sony α7C（`ILCE-7C`），原厂固件 **Ver. 2.00**（build `39119_05.2021111501`），**唯一锁定**
> **实测环境**：真机多轮冷启动验收 + 本地 QEMU 仿真 + ARMv7 ABI 门禁 + Unicorn 单测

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

> ✅ **装完即完整**：`a7c-open-plugin-v5.0-sd-boot.zip` 的 `sd_card_files/ZVC/` 已自带全部 **10 包 / 98 款**，无需另外下载；`a7c-open-plugin-v5.0-card-overlay.zip` 是同一批包的独立副本，供只换卡 / 只补滤镜的人使用。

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
| **底座形态** | SD-Boot（闪存 6 文件 + 卡上 5 mod） | **完全沿用**底座，卡面扩到 6 mod + 10 个滤镜包 |
| **模块数** | 5 个 mod | 6 个 mod（+ **FocusBracket 对焦包围**） |
| **内置 LUT** | 上游 18 档 | **我们优化过的 18 档**（同简称表） |
| **/ZVC/ 包** | 1 个扩展包 / 11 款 | **10 个包 / 98 款**（含 3 套自建），随 sd-boot 包一起下发 |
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
- **相机设置（必做）**：`MENU → 网络 → 蓝牙设置 → 蓝牙功能 = 开`、`飞行模式 = 关`、`MENU → 设置 → USB 连接 = 大容量存储器`
  - ⚠️ `/tmp_bt`（1 MiB 内存盘）由原厂蓝牙服务**按需挂载**：蓝牙没开或开着飞行模式时它根本不存在，部署器会报 `[ACTION_NEEDED] /tmp_bt is NOT mounted` 并中止。使用期间请保持蓝牙开启。
- 一个**电脑 SD 卡读卡器**：装完 Zadig 驱动后相机直连电脑不再当 U 盘，**必须先写卡、再装机身引导**
- 电脑：Windows + Python 3.10+（macOS / Linux 同样可用，命令行路径见包内 `MANUAL_INSTALL.md`）

### 4.2 两种安装形态，请选一种

#### 形态 A：持久开机链（**推荐**，开机自动出现 `Mods` 页，重启不失效）

下载 **`a7c-open-plugin-v5.0-sd-boot.zip`** 并解压。卡面自带 **6 个模块 + 10 个滤镜包 / 98 款**，装完即完整。

```bash
python -B deploy_a7c_sd_boot.py --mode verify-local                # 离线自检，不接相机
python -B deploy_a7c_sd_boot.py --mode prepare-sd --sd-dir F:      # 用读卡器写卡
python -B deploy_a7c_sd_boot.py --mode check-only --usb-backend auto
python -B deploy_a7c_sd_boot.py --mode install --confirm-install --usb-backend auto
```

- Windows 可直接双击包内的 **`install_windows.bat`**，按数字菜单走 `[1] → [2] → [3] → [4]`。
- **会写入机身 eMMC 闪存**：仅 `/setting/a7c_boot/` 下 6 个引导文件（`64,088 B`）与 `/etc/ld.so.preload` 一行，逐个回读校验 SHA-256；不碰 `/usr`、`/system` 或任何固件分区，随时 `--mode uninstall` 彻底还原。
- 装完冷启动：关机 → **拔电池静置 30 秒以上** → 装回开机 → 等 10–20 秒 → **普通按一下 MENU** → 第 7 页 `★ (Mods)`。
- 完整步骤（含两阶段 Zadig 驱动）见包内 `DEPLOY_FOR_AGENT.md` / `MANUAL_INSTALL.md`。

#### 形态 B：纯 RAM（**仅试玩 / 调试，关机或拔电池即失效**）

**全程不写机身闪存**，但也**不会持久**：`/tmp_bt` 是内存盘，**关机、拔电池或重启之后，第 7 页 `Mods` 与全部模块都会消失**，必须重新连电脑再部署一次。

1. 下载 **`a7c-open-plugin-v5.0-ram.zip`** 并解压（⚠️ 该包**不含任何滤镜包**）。
2. 手动依次执行（该包内**没有** `install_windows.bat`）：

   ```bash
   python deploy_a7c_beta.py --mode verify-local
   python deploy_a7c_beta.py --mode check-only
   python deploy_a7c_beta.py --mode deploy
   ```

   > 三步必须按顺序跑。`check-only` 与 `deploy` 之前会先向你确认；USB 一次插线只够一个会话，中途不要强杀进程（`mlv2_guard install` 需 30–120 秒，终端超时设 ≥180 秒）。

3. **Windows 需要两阶段 Zadig 绑驱动**：`054C:0D29` 与 `054C:0336` 都绑到 `libusb-win32`。
4. 想要滤镜包得另下 `a7c-open-plugin-v5.0-card-overlay.zip`，把 `ZVC/*.bin` 手动拷到 SD 卡根目录的 `/ZVC/`。

> **不要再用 `install-v50-chain` / `enable-boot-hook` 这条自研持久链**：本项目已回滚到上游 SD-Boot 底座，该链不在本次发布的验收范围内，发布说明不再把它列为安装形态。

### 4.3 滤镜包（SD 卡 `/ZVC/`）

**装形态 A 的人不用管这一步**：`sd-boot.zip` 的 `sd_card_files/ZVC/` 已自带全部 10 包 / 98 款，`--mode prepare-sd` 会一并写进卡里。

需要手动放包时（形态 B，或只想换卡补滤镜）：

1. 下载 **`a7c-open-plugin-v5.0-card-overlay.zip`**，解压后把 `ZVC/*.bin` 拷到 SD 卡根目录的 `/ZVC/`（**顶层**，不支持子目录；只认 `.bin`）。
2. 机身冷启动 → `Mods` → `Look Picker` → `[导入]` 页 → 选包 → `OK` 载入。
3. 旧卡上若还留着 `ZVC/a7c_extra_11.bin`，它与新的 `ZVC/索尼理光扩展-11款.bin` **字节完全相同**，建议删掉旧的，避免导入页出现重复项。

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

### 4.5 四个发布资产各装什么（下载前先看这张表）

| 资产 | 装到哪 | 内容 | 谁该下 |
| --- | --- | --- | --- |
| `a7c-open-plugin-v5.0-sd-boot.zip` | 机身 6 文件 + SD 卡 | 上游 SD-Boot 引导壳 + 卡面 **6 个 `.mod`** + **`ZVC/` 10 包 / 98 款** | **绝大多数人（推荐）** |
| `a7c-open-plugin-v5.0-ram.zip` | 只写内存盘 `/tmp_bt` | 6 个 `.mod` + 自带 loader，**0 个滤镜包**，**重启即失效** | 只想临时试玩 / 调试 |
| `a7c-open-plugin-v5.0-card-overlay.zip` | SD 卡 `/ZVC/` | 10 个 `.bin` 滤镜包 / 98 款 + `FocusBracket.mod` + `LookPicker.mod` | 只换卡、只补滤镜 |
| `a7c-open-plugin-v5.0-optional-soft-skin.zip` | SD 卡 `/mods/` | `SoftSkinMenu.mod`（288 B，社区实验件） | 需要「柔肤效果」菜单项 |

> 每个 zip 的 SHA-256 见同一 Release 页的 `SHA256SUMS.txt`。

---

## 五、已知限制与安全边界

| 项 | 说明 |
| --- | --- |
| **机型锁定** | 仅 ILCE-7C + FW 2.00；部署器内置版本锁 fail-closed |
| **写卡时看不到画面** | 插着 USB 时相机处于 service mode，取景被挂起，**看不到颜色变化** |
| **触摸层限制** | a7C 触摸屏在索尼 RTOS `av-cam.bin` 层仅单点坐标转发，故为单指针点击 + 滑杆，无法实现双指缩放 |
| **SD 卡位** | USB service mode 下机身 SD 卡不可见；读卡走读卡器，MTP 模式 PC 侧可见为 WPD 盘 |
| **/ZVC/ 上限** | 12 个包 / 单包 18 款，超限静默丢弃 |
| **还原原厂** | 纯 RAM 形态：关机拔电池静置 30 秒以上再装回；持久形态：`--mode uninstall` 后拔电池 30 秒，或在卡根放 0 字节 `A7C_OFF` 临时跳过 |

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
