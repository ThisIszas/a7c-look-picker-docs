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
| 第 7 页签自己的图标 | 需要移植上游 MIT 的 ModsTabLook（alcor 索引查找钩子）。**地址已定死、调用点已确认唯一**，是下一个独立任务 |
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

## 4. 下一步：第 7 页签自己的图标（alcor 钩子移植）

上游 MIT 的 ModsTabLook（`refs/bionz-x-research/tools/native_camera/mods_tab_look.c`）
做法是**劫持 alcor 索引查找函数**，把索引 0x012/0x019/0x01a 指向自造的
RGBA4444 96×66 图（3 个状态）。α7C 侧的准备工作已完成：

### 4.1 地址与结构（反汇编 `.lab/bins/libObj.so` 0x7f0640–0x7f06f0）

```
7f0656: push {r3,r4,r5,r6,r7,lr}   ← 前 12 字节与 ILCE-6400 结构完全一致
7f0658: add  r7, sp, #0
7f065a: mov  r5, r1
7f065c: mov  r4, r0
7f065e: bl   0x7f0626               ← 内部调用目标
7f0662: cmp  r5, r0                ← 回跳点（bl 的下一条）
...
7f06c8: mov.w r0, #0xffffffff       ← 未找到返回 -1
7f06d4: push {r4,r5,r7,lr}          ← 调用者：record = table + value
7f06da: bl   0x7f0656
7f06de: cmp  r0, #0xffffffff
7f06e8: bl   0x7f0640              ← table = db + header + data_offset
7f06ec: adds r0, r0, r5            ← record = table + value
```

### 4.2 关键发现：调用点唯一

全库扫描 `bl 0x7f0656` **只有一处**：`7f06da`。

因此**不必改函数入口**（上游做法，需要回放原指令，风险高），
改为**改这一处调用点**即可覆盖全部调用者，而且：

* 原函数 `0x7f0656` 保持一字节不动；
* 我们的处理函数对非 Mods 索引**直接转调原函数**，不需要回放任何原指令；
* 只有索引 0x012/0x019/0x01a 走我们自己的记录。

### 4.3 待解决

* **代码洞**：处理函数放哪里。6400 用 `/usr/lib/libptp.so` 的 RX padding（`0x11434398`，3176 B）；
  α7C 的 `libtestcmd.so` 洞只有 2048 B 且已被 shim 占 0x43B。备选：放在 mlv2 core 的 RWX 映射里
  （core 由 shim 载入，地址运行时才确定），再把调用点的 4 字节 `bl` 改写成跳向 core 的分支。
  Thumb-2 `BL` 的偏移范围是 ±16 MB，而 `libObj.so`(`0x0604b000`) 与 core 映射之间的距离未知，
  需要运行时判定距离，必要时放一个 12 字节小跳板（`ldr.w ip,[pc,#4]; bx ip; .word addr`）。
* **记录格式**：上游 E0522 的记录布局 `{u32 id, u32 format, u16 w, u16 h, u32 size, u32 offset}`
  与 `format = 0x80000000`（raw RGBA4444）需要在 α7C 的渲染器侧复核。
* **块 id**：上游用 `*(u16*)(db+2) == 0x66` 认图标块，α7C 的块 id 未验证；
  更稳的做法是让钩子自己记住 `db`（第 6 栏的资源索引 0x117/0x12f/0x100 一定会先被查一次）。
* 图标数据现成：`refs/bionz-x-research/mods/mods_tab_look/mods_tab_icon.rle`（1486 B，3 个调色板）。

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
