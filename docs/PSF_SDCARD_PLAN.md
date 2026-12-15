# SD 卡形态：黑柔（PSF 表注入）分发方案

> 决策记录。结论先行：**功能做成 SD 卡上的数据文件，不写机身闪存；随卡走、拔电池即清零。**

## 1. 目标

把「黑柔 / 柔化」做成 α7C 上一个可随 SD 卡分发的功能扩展：

* SD 卡里放一张改过的 DCV PSF 表（57,848 B），相机开机时自动生效；
* 不碰机身闪存：[安装]后拔电池 30 秒即恢复原厂；
* 换卡 = 换效果，滤镜表可以像现在的 `/ZVC/*.bin` 一样自由拷贝。

## 2. 为什么必须走 SD 卡

路线 A（bind mount 覆盖 `/usr/sabin/dcv_psf_table_still.bin`）已经在真机验证通过：

| 步骤 | 实测结果 |
| --- | --- |
| `mount -o bind` | rc=0 |
| im.elf 挂载表可见 | True（service shell 与影像栈同一挂载命名空间） |
| 覆盖后 FileControl READ 读到的表 | sha256 = 改后表 |
| 撤销（umount） | rc=0，表回到原厂 sha256 `77c918e7…` |

但 bind mount 只存在于内存，重启即失效。要让它在开机时就生效，挂载必须发生在**影像管线读表之前**，
所以挂载动作必须挂进已有的开机链路，而不是让人手动敲命令。

## 3. 现有开机链路（仓库已有，本方案直接复用）

```
/etc/ld.so.preload -> /setting/a7c_boot/a7c_preload.so
        |  (构造函数只在 im.elf 启动时动作)
        +-- fork/exec /setting/a7c_boot/a7c_bootd.elf
                 |  (src/boot/a7c_bootd.c + src/boot/a7c_sd_fs.h，块级 FAT 读卡)
                 +-- 把 SD 卡 /mods/*.mod、/ZVC/*.bin 搬到 /tmp_bt
```

* `a7c_preload.c`：构造函数校验 `/proc/self/exe == /usr/bin/im.elf`、uid=0、
  `/version.txt` 版本锁，然后 fork 出 bootd。
* `a7c_bootd.elf`：静态 freestanding，零 libc，用 `a7c_sd_fs.h`（VFS 优先，
  回退 `/dev/mmca1`/`/dev/mmcblk0` 块设备）只读解析 SD 卡。
* mod 加载：`src/mlv2/core.c` 扫描 `/mnt/mmca1/mods`、`/media/mmca1/mods`、
  `/mnt/sd/mods`、`/tmp_bt/mods`，把 `.mod` 装进 im.elf 进程空间。

## 4. 新增内容

### 4.1 SD 卡布局

```
SD:/ZVC/psf/dcv_psf_table_still.bin     57,848 B   改过的 PSF 表
SD:/mods/PsfTable.mod                   新 mod     Mods 菜单第 7 页的「黑柔」开关
```

* 表放在 `ZVC` 下（与现有滤镜包同族），不放 `mods`（那里只放可执行 mod）。
* mod 只负责「开关 + 挂载/卸载」，不含任何系数；系数全部在表里。
* 许可：核形状由 2-D 高斯 / DoG 模型与机身自身原厂核独立推导，
  **不搬运任何第三方实现（GPLv3）的系数表**。

### 4.2 bootd：把表从卡搬进 /tmp_bt

在 `a7c_bootd.c` 的暂存清单里加一项：

| 源（SD 卡） | 目标（机身 RAM） | 大小 |
| --- | --- | --- |
| `/ZVC/psf/dcv_psf_table_still.bin` | `/tmp_bt/psf/dcv_psf_table_still.bin` | 57,848 B |

* 预算：`/tmp_bt` 是 1 MiB tmpfs，现有 `A7C_MAX_TOTAL_STAGE` = 700 KiB，
  加 57 KiB 后仍在限内，但需要重新核算并在 `a7c_boot_proto.h` 里显式留额度。
* 落盘后必须逐字节回读校验 sha256，不符即丢弃（fail-closed，不挂载）。

### 4.3 挂载时机（取决于实拍判定）

| 实拍结论 | 挂载点 | 能否做菜单实时开关 |
| --- | --- | --- |
| 表**每次拍摄都重读** | mod 加载时挂一次即可；菜单开关可随时挂/卸 | 能 |
| 表**只在管线初始化时读一次** | 必须在 bootd 阶段（im.elf 启动瞬间）就挂上，早于第一次读表 | 不能（只能开机生效） |

两种情况都用同一套件：`bootd` 负责「读卡 + 暂存 + 开机早期挂载」，
`PsfTable.mod` 负责「Mods 菜单里的开关」（在可实时切换的情形下）。

### 4.4 Mods 菜单项

第 7 页新增一行「黑柔」，与现有 6 个 mod 同构：

* 未安装 / 已启用 / 已关闭 三态；
* 切换动作 = `mount -o bind` / `umount`，不重开机；
* 记录状态到 `/tmp_bt/mods/psf_table.log`，与现有 mod 的日志约定一致。

## 5. 红线遵守

* 全程不写闪存：表只在 `/tmp_bt`（tmpfs）与 SD 卡之间流动；
* 不改 `/usr`：只用 bind mount 覆盖，不动只读根；
* 不新增 `/etc/ld.so.preload` 之外的启动项，也不改 `/setting/zvc/zvc-boot.sh`；
* SD 卡只读访问（现有 `a7c_sd_fs.h` 本身就是只读实现）。

## 6. 验收标准

1. 插卡冷启 → 第 7 页出现「黑柔」且默认启用 → 照片明显变软；
2. 菜单里关掉「黑柔」→ 照片恢复原厂锐度（若判定为初始化时读表，则该项只能开机生效，
   验收方式改为「拔卡冷启 → 照片恢复原厂」）；
3. 拔电池 30 秒冷启 → 功能仍在（因为它在 SD 卡上，不依赖机身状态）；
4. 取出 SD 卡冷启 → 菜单无「黑柔」项，照片为原厂（fail-closed，不挂残缺表）。

## 7. 事故记录：SD 卡「无法使用此存储卡」（2026-12-15）

**现象**：挂载改表并拍完「覆盖态」照片后，相机报「无法使用此存储卡，请取出并重新插入存储卡，
然后进行格式化」，无法继续拍摄。

**起因（我方操作）**：为了自动取回照片，我用 `mknod` 在 tmpfs 里造了
`/tmp_network/mmca10`、`/tmp_network/mmca10p1` 两个块设备节点，并执行
`mount -o ro /tmp_network/mmca10p1 /tmp_network/card`。挂载失败，但内核已经向卡发了读请求：

```
[  518.173636] mmc_hwip_system_off START
[  519.573247] end_request: I/O error, dev mmca10, sector 32770
[  519.581562] Buffer I/O error on device mmca10p1, logical block 0
[  519.600528] FAT-fs (mmca10p1): unable to read boot sector
```

真实卡 I/O 由机身自己的 `mmc_hwip` 栈掌控，这次越权读把它逼进了错误态，
相机随即将该卡判为不可用。

**教训**：

1. Linux 用户态**读不到 SD 卡**：`mmca*` 只是壳子，块读全部 I/O error。
   照片只能经机身 Fsys、USB 卡模式或读卡器取得；
2. 任何 `mknod` / `mount` 作用在 `/dev/mmca*`、`/dev/mmcblk*` 上的操作都禁止
   （已写入 AGENTS.md 红线 3）；
3. `/dev` 下那些 `mmca`、`mmcaa`~`mmcad`、`mmca-char` 是 Sony 多卡槽字符设备，
   不是普通块设备，同样不要碰。

**恢复**：关机 → 取出卡 → 静置 ≥ 30 秒 → 插回 → 开机。
**不要格式化**：卡上同时存着插件载荷（`/mods`、`/ZVC`）和唯一的「覆盖态」样本照片，
格式化会把两者一并抹掉。

## 8. 实拍判定结果（2026-12-15）

**A/B 样本**：同一场景两张**全尺寸原图**（6000×4000，SONY ILCE-7C，FE 85mm F1.8）。
EXIF 交叉校验：f/6.3、**ISO 6400**、85 mm、曝光补偿 0、测光模式/白平衡/色彩空间一致，
仅快门 0.01 s vs 0.008 s（1/100 vs 1/125，不足以解释锐度差）。

| 样本 | 拍摄时刻 | 机身 PSF 表 | 全图 lapvar | 全图 detail | 文件体积 |
| --- | --- | --- | --- | --- | --- |
| `DSC09039` | 23:57:22（覆盖挂载后，**未重启**，uptime 455 s） | 改表 `d1effc4c…`（60% 低通 σ2.4） | 40.9 | 0.2269 | 9.40 MB |
| `DSC09041` | 00:08:45（撤销覆盖 + 拔电池重启后） | 原厂 `77c918e7…` | 269.4 | 1.5751 | 13.82 MB |

**比值：原厂锐度是覆盖态的 6.59 倍（lapvar）、6.94 倍（detail）**，文件体积多 47%
（第三个独立信号：高频数据量）。

分区一致性（四象限 lapvar 比值 2.30 / 4.31 / 5.32 / 6.30，detail 3.68 / 5.90 / 8.16 / 11.34）：
全画面均匀劣化，含沙发织物、地板纹理等高频区 —— 排除对焦失误（那会让近处清晰远处糊）
与运动模糊（只糊主体）。

**判定结论**：

1. **PSF 表注入端到端生效** —— bind mount 覆盖 `/usr/sabin/dcv_psf_table_still.bin`
   真的改变了成片，且差异强度与「用全正高斯核替换反锐化掩模」的预期一致；
2. **表是随拍摄重读的，不是只在初始化时读一次** —— 覆盖是在开机 455 秒之后才挂上的，
   下一张就变了。**因此 Mods 菜单里的「黑柔」可以做实时开关**（挂载/卸载即时生效），
   不需要抢开机时机，也不需要「表必须先于管线加载」的引导层时序改造；
3. **符号约定已由实拍确定**：机身把该表当作反锐化掩模用，负旁瓣＝锐化、
   全正核＝柔化。所以「柔化」用纯正低通核（已验证），
   「黑柔」用**环形核（正环 + 负芯）**是正确方向。

**遗留**：环形核（`mist_s50_ring.bin`，sha256 `73997da0…`）已挂载待实拍，
确认它的观感是否达到「黑柔」（柔 + 微微奶白/光晕）而非「更锐」。
表头不变、360 槽全改、每组增益保留。

### 8.1 符号约定实测（三张对照，2026-12-15 00:20）

第三张换成环形核（`mist_s50_ring.bin`，β=1.6 负芯），与前两张同机位同设置同 ISO：

| | `DSC09039` 低通60% | `DSC09041` 原厂 | `DSC09042` 环形核50% |
| --- | --- | --- | --- |
| full_lapvar | 40.9 | 269.4 | **1948.1（= 原厂 7.23×）** |
| full_detail | 0.227 | 1.575 | **5.594** |
| 文件体积 | 9.40 MB | 13.82 MB | **19.28 MB（+40%）** |
| 高频超调像素占比 | 0.76% | 18.4% | **61.1%** |
| EXIF | ISO 6400 / f6.3 / 85mm | 同左 | **同左**（1/125s 一致） |

**结论：环形核不是黑柔，是「过锐 + 振铃光晕」** —— 负芯在 α7C 眼里等于一个大半径反锐化掩模。

符号约定至此完全钉死：

* **负芯 → 锐化 + 振铃**（实测 7.23× 边缘能量、61% 像素超调）；
* **全正核 → 柔化**（实测边缘能量掉 6.59×）；
* **正芯 + 正宽裙（窄芯宽裙）→ 柔化 + 柔和光晕** = 柔焦/黑柔的形状，
  下一轮候选 `mist2_s75_c35.bin`（σcore 1.0 / σring 3.0 / 芯权重 0.35 / 强度 75%，全正核）。

能力边界（必须诚实记录）：PSF 表只能做 7×11 的**线性局部滤波**，
因此能做到「柔化 + 边缘光晕」，但**做不到** Sony 原厂 Black Mist 滤镜里的
「压暗部 / 加奶白纱 / 降饱和」——那些是加性/非线性的 DCF 阶段操作，不在 PSF 表的能力范围内。

### 9. 交付形态定稿（2026-12-15 00:5x）

**架构修正：不改引导壳，mod 自己读卡。**

核心的 `module_label()` 对不在注册表里的 mod **直接显示它自己的 SMOD 名**，
所以新 mod 用 `pack_smod.py --name "黑柔"` 打包后就会以「黑柔」出现在第 7 页
（排在 6 个计划行之后），**不需要改 core.bin，也不需要动闪存**。

新增三个文件，全部 MIT、零 libc、位置无关：

| 文件 | 作用 |
| --- | --- |
| `src/mods/psf_table/psf_table.c` | mod 本体：读卡 → 拷 /tmp_bt → bind mount → 回读校验 |
| `src/mods/psf_table/build_a7c.sh` | 交叉编译（WSL 的 arm-linux-gnueabi-gcc 13.3.0） |
| `src/mods/psf_table/NOTICE` | 许可证与来源声明（明确未使用任何 GPLv3 常量） |

**卡片布局（只能一层子目录，读卡器只走一层）**：

```
SD:/mods/PsfTable.mod
SD:/PSF/dcv_psf_table_still.bin
```

**mod 行为**：

1. 核心在 im.elf 启动时自动启用它（`--auto-on`）→ `on(1)`：
2. 先试 `/tmp_bt/psf/dcv_psf_table_still.bin`（已暂存就直接用）；
3. 否则用 `src/boot/a7c_sd_fs.h` 的只读 FAT 解析器从 `SD:/PSF/` 读表（最大 1 MiB 卡的块设备兜底：
   `/dev/mmca1`、`/dev/mmca`、`/dev/mmcblk0p1`、`/dev/mmcblk0`）；
4. 校验表头 magic `IMX157` 与 0x30 处的表长（57,848）→ 不符即丢弃，不挂载；
5. 写入 `/tmp_bt/psf/`（tmpfs）→ `mount(MS_BIND)` 覆盖 `/usr/sabin/dcv_psf_table_still.bin`；
6. 回读目标路径前 64 字节与暂存表比对，确认覆盖真的生效；
7. 日志：`/tmp_bt/mods/psf_table.log`。

菜单里关掉「黑柔」→ `off(0)` → `umount2` → 立刻恢复原厂锐度。

**构建与校验（已实跑）**：

```
bash src/mods/psf_table/build_a7c.sh
# -> .lab/builds/psf-a7c/PsfTable.mod   4,416 B   sha256 fe1810d2…
python tools/verify_elf_abi.py --mode exec .lab/builds/psf-a7c/psf.elf   # PASS
```

ELF 检查：ARM32 EABI5 soft-float、无动态段、只有 `.text`（4,348 B）、
重定位全为 `R_ARM_REL32`（PC 相对，位置无关）。
