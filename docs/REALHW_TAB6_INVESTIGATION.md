# 真机验证记录：第 6 栏错乱（Sony α7C / ILCE-7C / FW 2.00）

> 日期：2026-12-09
> 仓库：a7c-emulator-lab（mlv2 底座）
> 证据照片：`docs/a7c-tabbar-duplicate-star.jpg`（用户实拍机身屏幕）
> 装机审计日志：`D:/Minimax/_scratch/a7c-beta-logs/{deploy-1,status-1,check-only-2}.json`
> 机身 V3 现状备份：`D:/Minimax/_scratch/v3-pulback/`（36 个文件 + manifest.json 带 sha256）

---

## 0. 结论速览

| 问题 | 结论 |
| --- | --- |
| 第 6 栏为什么错乱 | **第 7 页签（Mods）借用了第 6 栏的页签图标资源 ID**（29/30/31），固件按资源 ID 复用贴图，于是两个页签共用一张 ★，第 6 栏被第 7 页签的状态重绘 |
| 上一版修复（prop 2）为什么没用 | **前提被真机证伪**：α7C 的第 6 栏 `tab6_prop2 = 0`，根本没有 property-2 资源，那个转发在 α7C 上是空操作 |
| 本轮修复 | Mods 页签对 prop 2 / 29 / 30 / 31 一律回答「无此属性」，不再借用第 6 栏任何资源 |
| 第 7 页签自己的图标 | **第一版装机后仍是空格子**（用户实拍确认）。原因是钩子的「一次性容器发现」：固件第一次查表若落在别的图像块，发现就永久失败。第 7 页签的资源 ID 改成固定槽位 + 发现改为逐块重试，并加了逐环节自诊断日志，**待第二次真机验收** |
| 机身是否被写坏 | 没有。机身闪存只被动了一处：`/etc/ld.so.preload` 由 23 B 清成 0 B（V3 持久钩子拆除）；`/setting/zvc`（社区插件目录）已删，原厂文件完好 |

---

## 1. 真机流程（一次会话内的实际顺序）

1. `deploy_a7c_beta.py --mode check-only` → **被预检拦下**：
   `Unexpected persistent hook present before pure-RAM deploy`
   机身闪存里还留着 V3 的持久化安装（`/etc/ld.so.preload` 23 B + `/setting/zvc/` 50 余个文件）。
   固件锁本身是过的：`/version.txt verified twice == 39119_05.2021111501`。
2. 只读取证：36 个文件拉到 PC（16 个 LUT 包、`look-package.bin`、`look-strength.txt`、
   `v3/touch.log` 121 KB、4 份 boot 脚本、`cave_orig.bin`/`site_orig.bin` 等原厂字节备份）。
3. 拆 V3：`remove_hook_fileonly.py` 清空 `/etc/ld.so.preload`；`body_shell.py "rm -rf /setting/zvc"` 删目录。
   复核：`ls -la /setting` 里原厂文件（`Backup.bin`、`DmmConfig.bin`、`psd.bin`、`facedmy.bin`、
   `ulogio.bin`、`appfw_infra`、`gps`、`mode`、`updater`）一个不少，`/tmp_bt` 仍是 rw tmpfs。
4. 冷启动（拔电池 10 s）→ `check-only` **PASS** → `deploy` **PASS**：
   `INSTALLED shim=045c9800..045c9c48 hooks=045c9b3d,045c9b8d,045c9b9d` /
   `RESUME count=194 result=0` / `MLV2_RESULT=0 changed=1` / `im.elf PID=162 alive & unchanged`。
5. 拔线开菜单 → 第 7 页签出现、Mods 页列出 LOOK PICKER 与触摸屏开启两项（= core 加载成功、mod 列表正常）。
6. 插线 `--mode status` → 拿到 `mod_loader.log`（见下）。

## 2. 机身日志（决定性证据）

```
core_init 00000004
core_view_bias 00a77000
tab_icon_tab6 002fd000
core_load bb6f035a
tab6_prop2       00000000      ← 第 6 栏没有 property-2 资源
tab6_icon        020cc117      ← 第 6 栏的「未选中」页签图标资源
tab6_icon_cur    020cc12f      ← 「当前」
tab6_icon_focus  020cc100      ← 「页签栏焦点」
mod_on 1421b000
action_close 1421b000
mod_on 04857000
```

### 2.1 资源 ID 的编码

`0x020cc117` 的低 12 位 = `0x117`、`0x020cc12f` → `0x12f`、`0x020cc100` → `0x100`。
也就是说 **资源 ID = 0x020cc000 | 索引**，索引就是 alcor 容器里的条目号：

| 页签 | 未选中 | 当前 | 焦点 |
| --- | --- | --- | --- |
| 第 6 栏（我的菜单） | 0x117 | 0x12f | 0x100 |
| 上游 ModsTabLook 专用 | 0x012 | 0x019 | 0x01a |

**两组索引在 α7C 上不冲突**，所以 α7C 完全有能力让第 7 页签用自己的图。

### 2.2 归因

`node_resid_prop()` 原来把 Mods 页签的 29/30/31 转发给第 6 栏 →
Mods 页签拿到的是 **第 6 栏自己的资源 ID** → 固件按资源 ID 复用同一张贴图 →
两个页签共用一张 ★，且第 6 栏会被 Mods 页签的状态重绘。
照片里第 6 个 ★ 带「当前页」灰色圆角底、第 7 个 ★ 是同一个 ★，就是这个机制。

而 prop 2 那条转发**在 α7C 上根本没有作用**（`tab6_prop2 = 0`），
所以上一版修复（只堵 prop 2）在真机上是空操作——这一条是被硬件数据否掉的，不是推演。

## 3. 本轮修复

`src/mlv2/core.c` `node_resid_prop()`：Mods 页签对 prop 2 / 29 / 30 / 31 一律返回「无此属性」，
固件改用自身默认值，第 6 栏保住自己的资源与状态。

副作用（已知、可接受）：第 7 页签在 alcor 钩子落地前**没有自己的图标**，
页签栏第 7 格会是空的。这比「两个 ★ 互相重绘」干净，且是上游 6400 在没有
ModsTabLook 时的同一状态。

产物：`core.bin` 11004 B（code 10984 B），fnv1a(code) `0xb05425bc`，
sha256 `ffaeace431ad13b3174910f9b58f8cb369fd019f8f39fa0468fcc3e24b52da7c`。
ABI 门禁：core.elf `0x5000200`(exec) / core.o `0x5000000`(reloc) / guard `0x5000200` /
shim `0x5000200`，glibc 依赖仅 `GLIBC_2.4`。release 载荷同步为 147,444 B（144.0 KiB）。

### 3.1 真机验收结果（已通过）

冷启动 → `check-only` PASS → `deploy` PASS：

```
STATE hooks=stock v1_build=-1 shim=zero      ← 冷启动确认上一轮 hook 已清干净
INSTALLED shim=045c9800..045c9c48 hooks=045c9b3d,045c9b8d,045c9b9d
RESUME count=194 result=0
MLV2_RESULT=0 changed=1 / INSTALL_RC=0
im.elf PID=162 alive & unchanged
```

机身 `/tmp_bt/mlv2/core.bin` 回读 sha256 = `ffaeace4…52da7c`（= 本轮新编译那份，逐字节一致）。

**用户现场确认：第 6 栏恢复正常，第 7 格为空（预期，第 7 页签尚无自己的图标）。**
第 6 栏正文（我的菜单设置 + 6 个 LookPicker 档位）不受影响。

> 注：core 必须在冷启动后重装。α7C 的 `core_init` 遇到已有 ctx（`mod_count != 0`）直接
> `core_refuse` 返回 -1，core 不能在运行中热替换；不冷启动时 deploy 会打印
> `ALREADY_INSTALLED` 并跳过装机，机身跑的还是旧 core。

## 4. 第 7 页签自己的图标（alcor 钩子移植，已实现，待真机验收）

上游 MIT 的 ModsTabLook（`refs/bionz-x-research/tools/native_camera/mods_tab_look.c`）
做法是**劫持 alcor 索引查找函数**，把索引 0x012/0x019/0x01a 指向自造的
RGBA4444 96×66 图（3 个状态）。本轮按 α7C 的实际布局重写：钩子在
`src/mlv2/mlv2_mtl.S`，容器自发现与图像构建在 `src/mlv2/core.c`，
图标数据是上游 `mods/mods_tab_look/mods_tab_icon.rle`（MIT，见 `src/mlv2/NOTICE`）。

### 4.1 α7C 的 alcor 查找全貌（反汇编 `.lab/bins/libObj.so` 0x7f05f6–0x7f06f2）

```
0x7f05f6  header_size = u8[db] & 0x7c
0x7f0602  mode        = u8[db] & 3        （0=16 位索引表, 1=32 位, 3=两段式）
0x7f0616  data_offset = (u32[db+4] >> 11) & 0x7ffc
0x7f0626  entry_count = u32[db+4] & 0x1fff
0x7f0632  table_base  = db + header_size
0x7f0640  table       = table_base + data_offset
0x7f0656  ★索引查找：push {r3-r7,lr}; add r7,sp,#0; mov r5,r1; mov r4,r0; bl 0x7f0626
0x7f0662  cmp r5,r0  → 索引超出索引表返回 -1；否则按 mode 取槽位
0x7f0680  mode 0：v = u16[table_base + 2*k]；v == 0xffff → -1，否则返回 v*4
0x7f06d4  调用者：record = table + 返回值（返回值就是相对 table 的字节偏移）
```

**结论**：容器完全不需要离线解析文件。固件把「块数据库」`db` 直接传给查找函数，
钩子当场就能读到索引表与记录表——这也是本轮不做 `.uxc` 离线解析的原因。

### 4.2 钩子方案（与上游的差异）

上游把代码塞进 `libptp.so` 的 RX 空洞并**回放原指令**。α7C 的 `libObj.so` 没有
可用的代码空洞（`.text` 内零填充 < 32 B，`.rodata` 里的零区是查找表），所以改成：

* **改函数入口 12 字节**：`movw ip,#lo ; movt ip,#hi ; bx ip ; nop`。
  目标地址是指令里的字面量，**没有距离限制，不需要任何代码洞**。
* **处理函数住在 core 自己的 RWX 映射里**（随 core 一起由 shim 载入）。
* **非 Mods 索引回放原前言**：处理函数重建
  `push {r3-r7,lr}; add r7,sp,#0; mov r5,r1; mov r4,r0; blx <0x7f0626>`
  再跳到 `0x7f0662` 继续原函数主体，**原函数主体一字节不动**。
  回放时必须把 `r0` 恢复成 `db`：C 处理函数会改写 r0。

### 4.3 容器自发现与「不抢占在用资源」

`db` 运行时才拿得到，于是让固件自己告诉我们这是哪一块：

1. 钩子每次被调用都检查 `u16[db+2] == 0x66`（图标块）与 `u8[db]&3 == 0`（索引表是 16 位）。
2. **用 α7C 第 6 栏的真实资源 ID 反证布局**：0x020cc117 / 0x020cc12f / 0x020cc100
   三个索引必须解析到 `res_id = 0x1a0cc117 / 0x1a0cc12f / 0x1a0cc100` 的记录。
   对不上就**放弃装钩子**（宁可第 7 格空白，也绝不画错图）。
3. 在索引表里挑三个 `0xffff` 空槽（优先 0x012/0x019/0x01a）。
4. 处理函数每次仍会复查该槽位是否还是 `0xffff`：一旦被别的资源占用，自动让位给原函数。

### 4.4 离线验收（Unicorn 端到端，`tools/test_mtl_hook.py`）

`tools/test_mtl_hook.py` 在 Unicorn 里跑**真实的 `core_init()`**（用假的
`/proc/self/maps` 让它找到 libObj.so），再用合成容器调用被钩住的查找：

```
PASS  original lookup returns -1 for an empty slot
PASS  original lookup returns the record offset of a used slot
PASS  core_init returns 0              （机身日志 tab_icon_hook 00000001）
PASS  the lookup entry carries our jump
PASS  stock index 0x117 / 0x12f / 0x100 still resolve to the original record
PASS  index past the table still resolves to -1
PASS  an occupied foreign slot is not hijacked
PASS  our index 0x012 / 0x019 / 0x01a is served by the hook
PASS  record has the container layout (0x1a0cc012, 0x80000000, 96x66, 12672, off 28)
PASS  the pixels of state 0 match the upstream image   ← 12672 B 逐字节一致
```

这套仿真在真机之前就抓出了四个致命缺陷（都已修）：

1. `bx ip` 的编码是 `0x4760`（寄存器在 bit 6..3），误写成 `0x4700` 会跳去 `r0`；
2. 12 字节补丁的半字数组互相覆盖，`movw`/`movt` 的高半字丢失；
3. 原序言字节抄成 `e2 ff f7 f7`，实际是 `ff f7 e2 ff`（BL 的半字序），
   导致「原字节比对」永远失败、钩子永远装不上；
4. 回放路径没把 `r0` 恢复成 `db`，辅助函数会读到地址 0（真机上就是崩机）。

### 4.5 第一轮真机验收（失败）与归因

冷启动 → 装机（`tab_icon_hook 00000001`）→ 轻触屏幕 → 半按快门 → 长按 MENU 2 s：
**第 7 格仍然是空的**（用户实拍照片 `docs/a7c-tabbar-duplicate-star.jpg` 的同机对照），
第 6 格 ★ 正常。仿真全绿而真机失败，说明问题出在仿真器覆盖不到的地方。
逐条复核反汇编与代码后定位到两个真机独有的缺陷：

1. **一次性容器发现（致命）**
   `mtl_lookup()` 里有个 `mtl_tried` 标志：第一次调用没发现对容器，就**永远不再尝试**。
   但固件查表时会把**每一个图像块**的数据库都传进来，第一次几乎必然不是 0x66 块
   （字体、背景、菜单都在别的块里）。于是发现永久失败 → `mtl_ready` 永远为 0 →
   页签节点永远回答「无此属性」→ 第 7 格空白。
   Unicorn 自测查不出这一点，因为合成容器只有一个块。
   **修复**：去掉一次性标志，发现失败就下一次再试；只有真正落到 0x66 块时才做校验。
2. **页签资源 ID 与容器发现耦合**
   第一版里页签节点只有在 `mtl_ready` 之后才给出自己的资源 ID，于是「先问属性、后查表」
   的顺序会让第一帧永远拿不到图标。
   **修复**：页签节点固定回答自己的三个槽位（0x012 / 0x019 / 0x01a，与上游 ModsTabLook 相同），
   钩子在**服务这次查表的同时**完成容器校验；槽位若被固件占用就自动让位并退回空白。

另外把「资源 ID 前缀必须是 0x1a」的硬校验放宽为「记录属于 0x66 块且索引一致」
（这才是真正的不变量），并把每一步都写进机身日志：
`mtl_orig`（原字节不符）/ `mtl_prot`（mprotect 失败）/ `mtl_geom`（表几何）/
`mtl_k_rid`（第 6 栏资源反证失败）/ `mtl_o_busy`（我们的槽位被占）/ `mtl_ok` / `mtl_serve`。

### 4.6 第二轮真机验收（通过）

用户实机确认（2026-12-10）：

| 验收项 | 结果 |
| --- | --- |
| 第 7 格（Mods）图标 | ✅ 出现专属的 MODS 图标（青色渐变带 + 白字） |
| 第 6 格（Look）图标 | ✅ 仍是原来的 ★，没有被 Mods 页签重绘 |
| 长按 MENU 2 s | ✅ 弹出 Look Picker 浮窗 |
| 机身稳定性 | ✅ 全程正常，无卡死 / 黑屏 |

装机审计：`check-only-5.json` / `deploy-4.json`（7 个载荷全部上传并回读一致，
`FREEZE threads=194` → `RESUME count=194 result=0`，`INSTALL_RC=0`，
`im.elf PID=162 alive & unchanged`）。

> 顺带修的：`--mode status` 之前必须先跑 7 条 framed shell 预检。机身一旦因为
> 上一个会话中断而停在 service mode，shell 就不再回帧，日志也就读不到
> （本轮连续三次卡在认证握手）。现在 status **先用 FileControl 直读两个日志文件**
> （与载荷回读同一条协议，不经过 shell），shell 那部分改为尽力而为。

> 注：**没有**采用「让第 7 格复用第 6 栏的 ★」这条退路。那正是本轮第 6 栏错乱的
> 根因（两个页签共用同一张贴图，固件按资源 ID 复用，第 6 栏被第 7 页签的状态重绘），
> 等于把刚修好的第 6 栏重新弄坏。

### 4.7 长按 MENU 2 s 进不去浮窗（已修）

现象：长按 MENU 2 s 不弹浮窗，但从 Mods 页里点「Look Picker」能进。
根因在 `src/mods/look_picker/look_picker.c` 的长按状态机：`hold_released`
**只被置 1、从来不清零**，而武装长按的条件恰恰是 `hold_released == 0`。
第一次采样时 MENU 当然是松开的 → `hold_released = 1` → 长按被永久锁死。
（V3 的 `look_v3_hold()` 是同一段逻辑，所以 V3 的长按入口其实也从未验证过。）

修复：改成标准的「上升沿武装」——只有「刚按下」那一刻才武装 2 s 计时；
采样中断超过 250 ms（原生屏吞掉一次采样）就重新武装。
同时把 InfraInput 轮询到的原始状态值写进 `look_picker.log`（`menu_poll`），
用来确认机身到底返回什么（1 = 按下，0 = 松开）。

### 4.8 V5.0：Mods 页功能框架（第七栏按分类承载五个功能模块）

**目标**：第七栏不再是「文件列表」，而是一个由 core 内置注册表驱动的功能入口页：
顶层按分组列出 V5.0 五个规划模块所在的组，进组后列出该组的模块；
尚未安装的规划模块以「未安装」占位显示，整页因此能表达完整规划，而不只是「卡上现在有什么」。

**设计**（`src/mlv2/core.c`）

| 项 | 做法 |
| --- | --- |
| 分组来源 | core 内置静态注册表 `MLV2_REGISTRY[]`（文件基名 → 中文标签 → 组 id），**不依赖目录布局**，部署仍是 `/tmp_bt/mods` 平铺 |
| 组 id | `image` / `sound` / `input` / `tool` / `misc`，固定顺序（画面 → 声音 → 操控 → 工具 → 其他） |
| 组内条目 | 已安装模块 + 该组**未安装**的规划模块（占位行，值为「未安装」） |
| 计数列 | `on/total >`：`on` = 该组已启用数，`total` = 已装 + 规划 |
| 新增模块 | 放一个 `.mod` 文件 + 注册表加一行，无需改其他代码 |

注册表（5 条）：

| 文件基名 | 标签 | 组 |
| --- | --- | --- |
| `LookPicker.mod` | 滤镜与外观 | image |
| `FocusBracket.mod` | 对焦包围 | image |
| `ScreenCal.mod` | 屏幕校色 | image |
| `ShutterSound.mod` | 快门声 | sound |
| `MenuTouchFull.mod` | 菜单触控 | input |

**离线验收**（`tools/test_mods_page.py`，Unicorn 端到端，跑真实的 `core_init` / `rebuild_view` / `refresh_rows`）：
顶层渲染 `Mods / 画面 / 0/3 > / 声音 / 0/1 > / 操控 / 0/1 >`；画面组渲染
`画面 / < Back / 滤镜与外观 / 未安装 / 对焦包围 / 未安装 / 屏幕校色 / 未安装`。

**过程中修掉的两个坑**

1. **测试读到了别人的字符串（假失败 `0/1 >`）**：分组计数列的文本原本是 `refresh_rows()`
   的**栈上临时变量**，而测试是在函数返回之后才按指针去读——此时栈帧已被下一行覆盖，
   于是三行都读到了最后一行（操控组）的 `0/1 >`。反汇编逐条核对（`ml_strcmp`、
   `fmt_u32`、注册表指针 `MLV2_REGISTRY+48`、步长 56）加指令级跟踪，证明 core 的
   计数循环是对的（`sl` 确实累到 3，缓冲区里确实是 `0/3 >`）。
   **修复**：测试改为在 `set_text` 被调用的**当场**把文本拷出来。
2. **计数列不能是栈上临时变量**：固件的 `set_text` 是否当场拷贝字符串无法离线证实；
   若它持有指针，栈变量在函数返回后就是野指针，而且下一行会覆盖前一行。
   **修复**：计数列文本改放 `Ctx` 里的常驻缓冲 `group_val[6][16]`
   （`Ctx` 由 `mmap` 分配并清零，随会话常驻）。
   附带一条硬约束：`core.bin` 只含 `.text`（`extract_elf_text`），
   **文件级静态数组会落在 `.bss`、根本不在镜像里**，这类缓冲只能放进 `Ctx`
   或模块自己的内存。

本轮 core.bin：15,408 B（其中 `core` 段 15,388 B），
sha256 `59564c59e495fcc4291e6830b4aa5d611a24f58acbacb48e05b486796e006d0e`；
release 载荷同步为 151,992 B（148.4 KiB），`--mode verify-local` 通过。

### 4.9 回放（相册）模式卡死：alcor 钩子缺少容器身份校验（已修，待真机复验）

现象：Mods 页框架真机验收全绿（2026-12-10，第 7 格、三个分组、计数、占位行、第 6 格 ★ 回归、长按 MENU 浮窗全对），
但**一进相册整机就卡死**，只能拔电池。

**根因**：alcor 图标钩子装在 **libObj.so** 里，而 libObj 是**所有界面共用**的资源库——菜单、回放、任何界面取图标都要走它。
钩子被问到 `(容器数据库, 索引)`，我们回给固件的是**相对于我们自己那张记录表的偏移**（`buf - mtl_record_base`），
而固件会把它**加到它自己那张记录表上**再取记录：

    record = table_caller + (buf - mtl_record_base)

只有当调用方问的**正是我们发现的那个容器**时，这个式子才等于 `buf`（我们自己的记录）。
一旦是**别的容器**（回放界面自己的图标容器），`table_caller - mtl_record_base` 是一个巨大的差值，
固件就从**野地址**读记录头（宽、高、像素偏移），按垃圾尺寸去画图 → 卡死。

之前没有容器身份校验：`mtl_lookup()` 只看索引是不是我们那三个（0x012 / 0x019 / 0x01a），**不看数据库是不是我们的**。
回放界面恰好也用 0x66 block，而这三个索引在它的容器里同样存在 → 必然命中。

这条路径从 595b9da（图标钩子首版）就存在。上一轮真机验收只测了页签图标和长按 MENU，没开过相册，所以一直没暴露。

**修复**（`src/mlv2/core.c` + `src/mlv2/shim.c`）

1. `mtl_container_is_ours()`：应答前校验调用方的容器与我们发现的是同一个（block id、索引表基址、记录表基址三者全对）。
   不是我们的容器 → 一律交回原厂代码，并记 `mtl_foreign`。
2. `core_before_set_root()`：只接管**一棵**树（菜单页签栏）。别的视图（回放）也会建同样形状的树，接管它等于把它的
   孩子换成我们的菜单页签，固件随后会去渲染一棵不属于它的树。现在只有「孩子指针与我们记录的那六个完全一致」的根才认
   （菜单重建时会重新认），否则记 `root_foreign` 并拒绝。
3. 第六页签取属性的函数指针加了范围校验：外来树的 `vtable[32]` 未必是取属性的函数，硬调会直接整机崩。
4. `core_after_refresh()`：只有「当前这棵菜单」能写。菜单对象在 +0x186ac 存着它正在显示的那棵树，而那棵树只有我们的被改过，
   别的菜单（回放）一律不碰。同时把 v1 的 `SET_MODE(menu+0x97c, 3)` 从 shim 挪进 core，由 core 决定写不写。

**离线验收**：`tools/test_mtl_hook.py` 新增一条回归——**同 block 的第二个容器必须交回原厂代码**。A/B 实测：

| core | 同 block 第二个容器的应答 | 含义 |
| --- | --- | --- |
| 修复前 | `0x20016bf8`（我们的偏移） | 固件会算出野地址 → 卡死机制离线复现 |
| 修复后 | `0xffffffff`（原厂代码） | 不再越界 |

本轮 core.bin：15,656 B，sha256 `be818ead81c56f53ad56ae6235e15eeb51340825c82e5b0c84dd54e56166742a`；
shim 也改了，`mlv2.req` 随之变为 1,216 B、sha256 `eb695f15331cedb0bb83944df8ce5edb05a8b2aa5d634ef0c4bd4e29778ff83c`；
release 载荷 152,240 B（148.7 KiB）。


### 4.10 第 7 格消失 + 一按 MENU 就重启（2026-12-10 真机复验，已修并验收通过）

**现象**：改完 `bb6ee43` / `cbae09a` 装机后，第 7 格 ★ Mods 不出现；拔线按 MENU，相机当场闪黑重启；重启后相册正常。

**第一层归因：不是代码，是 `/tmp_bt` 被重新挂载**

`/tmp_bt` 是 1 MiB tmpfs，由蓝牙栈按需挂载。装机后约 40 秒机身重启 → tmpfs 整片清空 → 7 份载荷连同 im.elf 上的内存钩子一起消失。

证据：`/proc/uptime`（1448 s → 19:45:35 启动）、`/proc/mounts`（`none /tmp_bt tmpfs … size=1024k`）、`dmesg`（仅 `[0.85x] Restarting tasks ... done.`，无 panic / watchdog）、`ps`（PID 1 = launch_shell.elf，im.elf = 162）。
**推论**：上一轮「回放卡死已修」的真机结论作废——钩子根本没装，相册不卡是必然的，不是修复的功劳。

**第二层归因：崩溃与装机无关，与「拔线后按 MENU」有关**

* 不拔线连续观测 58 秒（6 次 status）：uptime 1570.5 → 1627.9 单调、`/tmp_bt` 完好 → **装机本身不会让机身崩**
* 三档二分（每档冷启动 + 装机 + 拔线按 MENU）：

| 档位 | core | 结果 |
| --- | --- | --- |
| `530ea4c` | 15,408 B / `59564c59` | 第 7 格出现，相机不重启（基线） |
| `bb6ee43` | 15,656 B / `be818ead` | **一按 MENU 就闪黑重启** |
| `cbae09a` | 15,656 B / `3dfb50e8` | 同上 |

**根因：`core_after_refresh` 的 SET_MODE 调用少加了运行时基址偏移**

`bb6ee43` 把 `SET_MODE(menu+0x97c, 3)` 从 shim 挪进 core。shim 是重定位构建（`-DMLV2_VIEW_BASE="$RELOC_VIEW"`），地址是活的；core 是位置无关镜像，`MLV2_SET_MODE` 只是**参考基址**算出来的常量（`0x1576EB7D`），必须用 `VIEW()` 加 `core_view_bias`（`0xa77000`）才是机身里的真实地址（`0x161E5B7D`）。少加的这 0xa77000 指向 RAM 空洞 → 一按 MENU 触发 refresh 就跳进野地址 → 闪黑重启。

反汇编（修复前）：

```
2e0c: ldr  r3, [pc, #88]     ; 0x1576eb7d（参考基址，没有偏移）
2e14: blx r3
```

修复后：

```
2e86: ldr  r2, [r3, #20]     ; core_view_bias
2e8a: add  r3, r2            ; 0x1576eb7d + 0xa77000 = 0x161e5b7d ✓
2e8c: blx r3
```

崩溃发生在我们接管菜单**之前**：`bb6ee43` 的指针闸门根本没放行任何树（否则就该有第 7 格），但 after_refresh 钩子对每个视图都跑，照样调到那个野地址。

**顺带修掉：`root_is_tabbar()` 的野调用**

`cbae09a` 的判据会拿任意一棵树的第 6 个孩子的 `vtable[32]` 去调固件函数，期望返回 `0x020cc117`。槽 32 只有在「页签」这个类上才是属性读取器，对别的类它是另一个签名的方法 → 野调用。

改成**不调固件**的结构判据：页签栏 = 同一类的 6 个页签节点（节点指针不能比——固件每次开菜单都重建菜单树，孩子都是新对象；但页签的「类」不变，vtable 指针可比）。树的形状写进日志（`tv0..tv5` / `tabbar_root` / `tabbar_ok|no`），被拒绝的树可以认出来，不用猜。

真机日志证实：页签栏 6 个孩子的 vtable 全是 `0x17ca3fd8`，`tabbar_ok 00000606`（same=6，child_count=6），根节点同类；`tab6_icon 020cc117` 正是当初想用野调用换来的那个值。

**真机验收（修复档 fix2，core 15,936 B / `7c404317`）**：第 7 格 ★ Mods 出现、相机不重启、相册正常显示不卡。

**机身日志**（status 模式 FileControl 直读，554 B）

```
core_init 00000004 / core_view_bias 00a77000 / tab_icon_hook 00000001
tv0..tv5 17ca3fd8 / tabbar_root 17ca3fd8 / tabbar_ok 00000606
tab6_prop2 00000000 / tab6_icon 020cc117 / tab6_icon_cur 020cc12f / tab6_icon_focus 020cc100
mtl_ok 18727010 / mtl_serve 00000012 / mtl_serve 0000001a
mtl_foreign 2639b008 x4 / mtl_foreign 04074008 x2
```

`mtl_foreign` = 外来容器被正确拒绝（原厂代码接管）→ 相册卡死的机制已消除。

**教训**

1. 位置无关镜像里**不能**直接用「参考基址 + 偏移」的常量，必须加运行时偏移（`VIEW()`）。
2. 换 `core.bin` 必须冷启动（`core_init` 见已有 ctx 直接 `core_refuse`）；本轮两档二分各用一次冷启动。
3. 崩溃现场会被重启吞掉（panic 随上一次启动的 dmesg 一起消失）→ 判据要「宁可拒绝，不要野调用」。
4. `/tmp_bt` 的生命周期 = 一次开机；验证必须在同一次开机内完成，拔线/重启前先取日志。

## 4.11 V5.0 第②项真机验收（包分类 / 按 id 记忆 / SD 热导入）

### 4.11.1 顺带修掉一个真缺陷：lp_state 未对齐

本轮给 `struct lp_state` 加了 `look_cat[19]`（19 字节）。因为它是奇数字节，
后面所有成员被整体推成**奇地址偏移**：

| 成员 | 修复前偏移 | 修复后 |
| --- | --- | --- |
| `panels` | 0x1AB7 | 0x1AF0 |
| `ticker_buf` | 0x4EB7 | 0x4EF0 |
| `labels` | 0x50B7 | 0x50F0 |
| `texts` | 0x94B7 | 0x94F0 |

这几个缓冲区要交给固件 widget 构造函数去写 32 位字，未对齐访问在 Cortex-A5 上
有数据异常风险。修复：`look_cat` 改成 `uint32_t[]`，结构加
`__attribute__((aligned(4)))`，再加 4 条 `_Static_assert` 把对齐钉死。

离线关口 `tests/test_look_picker_a7c.py` 原本 1 failure + 7 errors，其中
`Widget vtable override not found in __smod_bss` 只是错位的副作用：测试按
4 字节步进扫 bss 找指向自身的指针，而 `ticker_buf[0]` 落在奇地址 0x4EB7 上，
扫不到。修复后 **7/7 全绿**。

其它两处环境性失败一并修掉：`lp.dis` 与 `verify_elf_abi.py` 的输出按 UTF-8
解码（Windows 默认 GBK 会炸）；SD 夹具改用仓内 `tests/fixtures/default-18.bin`
（附出处与 CC BY 4.0 授权说明），不再依赖 `refs/` 下已被清掉的第三方 clone。

### 4.11.2 部署

`deploy_a7c_beta.py --mode check-only` 与 `--mode deploy` 均 PASS：
7 个载荷全部上传并回读校验，`LookPicker.mod` 63,132 → **64,276 B**
（`d66a4461a039067e81ba195f0f1e853b1decb3916311e0cfd5a39538ec432f2e`），
`verify-local` PASS（7 payloads / 153,664 B），ABI 门禁 `e_flags=0x5000200`。

`zvc_ctl load` 这次返回 `FD_CATALOG begin rc=-16 (EBUSY)`：插卡开机时开机链
已经提交过一次 LUT 目录，而内核目录**每次开机只能提交一次**。这属于正常态，
部署脚本已改成：`begin rc=-16` 且 `FD_STAT rc=0` 时**降级为警告继续**，
其余失败仍然中止。

### 4.11.3 机身日志证据（status 模式 FileControl 直读 `/tmp_bt/mods/look_picker.log`）

```
lp_on 00000001                       ← OFF→ON 重载了新 .mod
sd_scan e4000007                     ← 0xE4000000 | pack_count = 7 个 SD 包
pack_ok 000cfec8                     ← 导入 12 档包（cnt=0x000c, fcrc=0xfec8）
pack_ok 000e6c02                     ← 导入 14 档包（cnt=0x000e, fcrc=0x6c02）
pack_builtin 00000012                ← 恢复内置 18 档
lp_reopen 000a0101                   ← 重开面板，强度 10 / 槽位 1
apply_slot xxxxxx0a00                ← 全部 apply rc=0
```

同时 `zvc_ctl stat` 给出 `generation=141 sel=7 catalog=14`：**目录被热替换成
14 档**，说明 `lp_hot_swap_catalog`（FD_LOAD + commit，**没有 begin**）这条路
**不受「每次开机只能提交一次」的限制**——之前担心 sealed 会挡住热导入，
实测不成立。

### 4.11.4 结论

* 包分类、按 look id 的参数记忆、SD 卡热导入在真机跑通。
* 整机无重启：uptime 2,603 s → 3,567 s 单调，`im.elf` PID 恒为 162，
  `dmesg` 里 panic / watchdog / reboot / restart / reset 全空。
* **教训**：结构体里加一个奇数长度成员，等于把后面所有固件可见的缓冲区
  搞成未对齐。以后加字段先算偏移，并用 `_Static_assert` 锁住。

## 5. 机身闪存变更台账（本轮唯一的两处写操作）

| 路径 | 变更前 | 变更后 | 备注 |
| --- | --- | --- | --- |
| `/etc/ld.so.preload` | 23 B（`/etc/a6400-autoexec.so\n`） | 0 B | V3 开机钩子失效；文件保留是仓库文档规定的安全做法（`/etc` 与 `/tmp` 共 inode，不删 .so） |
| `/setting/zvc/` | 50 余个文件（V2/V3 社区插件） | 已删除 | 该目录完全是社区插件产物；`zvc-boot.sh.bak2/3/4` 也是社区脚本，不是原厂 |

原厂侧未动：`/setting/Backup.bin`、`/setting/Backup.bak`、`DmmConfig.bin`、`psd.bin`、
`facedmy.bin`、`ulogio.bin`、`kemco.txt`、`appfw_infra/`、`gps/`、`mode/`、`updater/` 全部完好。

`/etc` 里其余社区遗留（`a6400-film-boot-v15.tar`、`a7c-history-once*`、`a7c-viewer-once*`、
`zvc_sel1..18.elf`、`memwrite*.elf`、`cave.bin`、`hook.bin`、`kikilog.dat` 1.9 MB 等）
**未处理**：preload 清空后它们全是死文件，mlv2 预检也不看它们。要清理是另一件事，单独决策。

## 6. 复现步骤（真机）

```powershell
# 0) 准备：蓝牙开、飞行模式关、USB 连接=大容量存储、拔电池 10 s 冷启动、等 30–60 s
# 1) 离线自检
& '.venv\Scripts\python.exe' -B deploy_a7c_beta.py --mode verify-local
# 2) 只读体检
& '.venv\Scripts\python.exe' -B deploy_a7c_beta.py --mode check-only
# 3) 装机（>=180 s，禁止 Ctrl+C）
& '.venv\Scripts\python.exe' -B deploy_a7c_beta.py --mode deploy
# 4) 拔线 → 轻触屏幕 + 半按快门 → 长按 MENU 2 s → 看页签栏第 6/7 格
# 5) 插线读日志
& '.venv\Scripts\python.exe' -B deploy_a7c_beta.py --mode status
```

## 7. 红线复盘（本轮踩到 / 遵守的）

* `check-only` 撞到 `Unexpected persistent hook present` → **立刻中止**，没有绕过预检、没有改期望值。
* V3 拆除前先把全部数据只读取证到 PC 并留 sha256。
* 拆完冷启动，确认 `zvc_fl4` 不在 `/proc/modules`（V3 这轮没跑）才装机。
* 换 core.bin 必须冷启动：α7C 的 `core_init` 对已有 ctx（`mod_count != 0`）直接
  `core_refuse` 返回 -1，core 不能在运行中热替换。
* 装机全程只有 `deploy_a7c_beta.py --mode <...>`，没有自编机身命令；
  唯一的机身 shell 是 V3 仓库自带的 `tools/body_shell.py`。
* 审计日志（deploy / status / check-only）留在 `D:/Minimax/_scratch/a7c-beta-logs/`。

## 8. 第 7 页 `Mods` 菜单统一为「全平铺」（V5.0 二次重发）

### 8.1 现象

同一个 `v5.0` 发布，有人的第 7 页是**分组的**（顶层「画面 / 声音 / 操控 / 工具 / 其他」，点进去才看到模块），有人的是**全平铺**的（顶层直接列出所有模块）。

### 8.2 根因：两个 `core.bin` 并存

第 7 页菜单的本体就是 `core.bin`。仓库里同时存在两份：

| 发布包 | 载荷路径 | 大小 | sha256 前缀 | 形态 |
| --- | --- | --- | --- | --- |
| `ram.zip`（`release/beta-stage1-ram/`） | `payloads/01_loader/core.bin` | 16,080 B | `b04154ae` | **有分类**（画面/声音/操控/工具/其他） |
| `sd-boot.zip`（`release/v0.3-sd-boot/`） | `payloads/boot_shell/core.bin` | 13,816 B | `1aa2cf7c` | **全平铺** |

字节级证据：16,080 B 那份含 5 个分组 id（`image/sound/input/tool/misc`）、中文组标签、占位行「未安装」与 `on/total` 计数；13,816 B 那份**一个分组 id、一个中文分组标签都没有**。后者与上游 v0.5.0 的 `release/v0.3-sd-boot/payloads/boot_shell/core.bin` **逐字节相同** —— 也就是说，SD 卡自启包里那份第 7 页加载器**从未同步过我们的框架**。

刷纯 RAM 包的人跑我们自研那份（有分组）；走 SD 卡自启链的人跑上游那份（平铺）。真机状态日志也能对上：`/tmp_bt/mlv2/core.bin` 是 13,816 B、同目录有 `sd-managed` 标记，说明机身装的是 SD-boot 持久链。

### 8.3 决策与实现

**决策：统一成全平铺**（而不是反过来把 RAM 包改成分组），这样所有刷库用户看到的界面形态完全一致。

实现（`src/mlv2/core.c`）：

- 注册表 `MLV2_REGISTRY[]` 从 `{文件基名, 中文标签, 组 id}` 改成 `{文件基名, 中文标签}`：只决定**行顺序**与**中文标签**，不再有组。
- `rebuild_view()` 顶层直接按注册表顺序平铺：装了的排模块索引，没装的排占位行（`-1000-k`）；不在注册表里的模块按扫描顺序追加在后面。
- 删除分组导航：`group_label()` / `group_rank()` / `module_group()` / `fmt_u32()` / 组内子页 / `< Back` 行 / `on/total` 计数列。
- `Ctx` 结构**保持原布局不变**（`group` / `group_val` / `folder_names` 等字段只保留不写），因此 `CTX_VERSION` 不变、旧上下文仍可被接管，不需要迁移路径。
- `rebuild_view()` / `registry_index()` 加 `noinline, used`：`-Os` 会把小函数内联掉，端到端测试要用它们的符号。

### 8.4 结果与验收

两个发布包现在装的是**同一份 loader**：

| 文件 | 大小 | sha256 |
| --- | --- | --- |
| `core.bin` | 14,964 B | `95db3be7…` |
| `mlv2.req` | 1,216 B | `eb695f15…` |

离线验收（`tools/test_mods_page.py`，Unicorn 端到端，跑真实的 `core_init` / `rebuild_view` / `refresh_rows`）渲染出：
`Mods / 滤镜与外观 / 未安装 / 构图裁切 / 未安装 / 对焦包围 / 未安装 / 快门音效 / 未安装 / 屏幕校色 / 未安装 / 菜单触控 / 未安装`，
并断言页面上**没有**分组行、计数列与 `< Back`。`tools/verify_elf_abi.py --mode exec` 通过；两个包的 `--mode verify-local` 与 `tests/test_payload_pins.py` 全绿。
