# DCV PSF 柔化（黑柔）路线 — 决策记录

> 状态：**设计阶段，未写闪存，未改机身**。本文记录截至 2026-12-15 的全部实证结论与待决项。
> 配套工具：`tools/a7c_dcv_psf.py`（表生成器/检查器，15 项单测全绿）、
> `tools/a7c_psf_probe.py`（只读真机探针）。

## 1. 结论摘要

- α7C FW 2.00 成像管线从 `/usr/sabin/dcv_psf_table_still.bin` 读一张点扩散函数（PSF）查找表；
  换掉这张表就能换掉机身对每一张照片做的去卷积/柔化。
- **固件原生就有「柔焦」Picture Effect（低/中/高）**：`cmnViewSettingNodeRootPictureEffect`、
  `picEffectSoftfocusOpt`、`pictureeffectSoftFocusLevel`、`PARAMID_SOFT_FOCUS_EFFECT_LEVEL`、
  `VALUEID_SOFT_FOCUS_EFFECT_LOW/MID/HIGH`、`SetPictureEffectForLiro`。
  → 「柔焦观感」机身自带，先在真机确认；「黑柔」固件没有，才是增量。
- 表路径只出现在 `av-cam.bin` 里，且该镜像是 **ORIL 自定义镜像、不走 libc 动态链接**，
  所以 preload / PLT 拦截这条路**已排除**。

## 2. 表格式（从机身 flash 转储逆向得出）

| 项 | 值 |
| --- | --- |
| 路径 | `/usr/sabin/dcv_psf_table_still.bin`（分区 nflasha15，ext2，挂载为 `/usr`） |
| 大小 | **57,848 B** = 248 B 头 + 360 槽 × 80 × int16-LE |
| 表头 | magic `IMX157`、`20130308_130626`、@0x30=57848、@0x4C=11、@0x4E=7、@0xA0=248 |
| 槽结构 | 每槽一个 7×11 空间核（11 列 × 7 行，中心 index 38 = 3×11+5） |
| 分组 | **6 组 × 60 槽**，中心增益 2644 / 1552 / 3228 / 4000 / 5700 / 7488，各组核强度不同 |
| 原厂核 | 反锐化掩模：中心 +2644，轴向 −668 / −628，对角 −20 |
| sha256 | `77c918e79530f330ec46783af1fcd5ed5d849555e0aa7e244728cc8ce6c0f6b9` |

**推论**：参考实现「一个核写满 360 槽」的做法在 α7C 上会抹平 6 组结构，
所以本项目的生成器按槽保留各组增益（`blend` 模式），`uniform` 仅作对照。

## 3. 符号约定（最大的未知）

原厂核是**反锐化掩模**（正中心 + 负旁瓣）。按此约定：

- 「柔」= 把负旁瓣推向 0 / 转正 → 本项目 `lowpass` 模型；
- 参考实现的「黑柔」核是**负中心 + 正环**（模糊的逆），方向相反 → 本项目 `ring` 模型。

α7C 的管线把表当「去卷积核直接卷」还是「取逆再用」，只能靠真机 A/B 判定。
生成器同时提供 `lowpass` / `ring` / `sharp`（正向对照）/ `custom` 四个模型，一次实拍即可分辨。

## 4. 注入层：四条路

| 路线 | 状态 | 未知 / 前置条件 |
| --- | --- | --- |
| A. bind mount 覆盖 `/usr/sabin/...` | 未验证 | `/usr` 是 ro 挂载；内核对「locked ro 挂载内做 bind mount」通常返回 EPERM。需 CAP_SYS_ADMIN |
| B. 路径重定向（preload / PLT interpose） | **已排除** | 只有 ORIL 镜像持有该路径字符串，且它不走 libc；`libObj.so`/`viewUnified2.so` 均无该字符串 |
| C. 进程内改表 / 改 SA 寄存器 | **主线** | 需定位 ORIL 镜像中的加载点与 SA 寄存器；α7C 有原生 `liro.ko`（65 KB，已在 `.lab/bins`） |
| D. 走机身原生柔焦 | **待确认** | 柔焦项是否已露在菜单里 |

C 路线已知锚点（α7C `av-cam.bin` 文件偏移）：

| 字符串 | 偏移 |
| --- | --- |
| `/usr/sabin/dcv_psf_table_still.bin`（出现两次） | `0x009f3176`、`0x009f31d6` |
| 其余 dcv_psf_table_* 路径 | `0x009f3240` … `0x009f3480`（步长 0x60） |
| `Stage_LoadDeconvPsfTbl` | `0x009e24b0` |
| `PSF ODL_LoadBinary` / `ODL_GetBinaryData` | `0x009d1228` / `0x009d10db` |
| `Deconv PSF Table AllocNewWait` | `0x009d10b3` |

7 条 dcv_psf 路径以 **0x60 固定步长**排布在同一张表里，且 `dcv_psf_table_still.bin` 出现两次
（不同管线阶段共用同一张表）→ 改表项或改指针都比「逐个字符串改」更干净。

## 5. SD 卡分发层（与注入层解耦，可先行）

- `SD:/mods/PsfTable.mod`：开关与参数（形态同 `SoftSkinMenu.mod`）
- `SD:/ZVC/psf/dcv_psf_table_still.bin`：自定义表（57,848 B）
- 开机链路：bootd/preload 扫卡 → 校验（大小 + 表头指纹 + sha256）→ 拷入 `/tmp_bt`
  （1 MiB tmpfs 足够）→ 按开关生效；第 7 页 Mods 菜单加一行「柔化 PSF」。
- **不写闪存、拔电池即清零、随卡走**，与红线 1 不冲突。
- 注入层无论最终选 A 还是 C，这层都不用重写。

## 6. 三道关卡（顺序不可乱）

1. **零风险**：真机 `Picture Effect → 柔焦` 三档实拍，确认原生效果与可见性。
2. **决定性**：`tools/a7c_psf_probe.py`（纯只读）一次问完——
   ① 机身上的表是否与转储一致（sha256）；② `/usr` 当前挂载选项；③ 哪个进程映射 av-cam、
   该映射是否可写（决定 C 路线能否改 RAM 里的路径串）。
3. **最小写入实验**：先用**逐字节相同**的原厂表做 bind mount（画面零变化）验证路线 A；
   成功后再挂载改过的表实拍，观察是否生效（同时回答「表是否每次拍摄重读」）。

## 7. 许可与来源

- 本仓库工具为 MIT，独立 clean-room：核形状来自教科书模型（2-D 高斯、DoG）与机身自身原厂核，
  **未搬运任何第三方系数表**（参考实现为 GPLv3）。
- 固件派生的表属索尼专有数据，`.gitignore` 已拦截 `dcv_psf_table*.bin` / `*.zpsf`。
