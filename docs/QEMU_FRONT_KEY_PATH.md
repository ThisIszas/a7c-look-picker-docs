# QEMU 前部按键通路：MENU / PLAY 为什么到不了相机

> 适用：`a7c-emulator-lab`（mlv2 底座）+ QEMU 10.1.0 的 `sony-a7c` 机器  
> 补丁：`patches/a7c-emulator-front-key-input.patch`  
> 基线（打补丁前）`hw/arm/sony_a7c.c` md5 = `53ed5c234445b11ea641c27be3af8eca`

## 1. 症状

在 QEMU 里按 MENU（QEMU qcode `m`），相机 LCD 完全没反应，Sony 菜单打不开；
`/tmp_bt/mods/mod_loader.log` 也不会出现（loader 要靠菜单触发）。
真机同一个按键是好的，所以问题只出在仿真器的按键通路，不在插件代码。

## 2. 通路全图

按键从主机走到相机一共四段，任何一段断了都表现为“菜单打不开”：

| 段 | 路径 | 谁负责 |
|---|---|---|
| 1 | 面板 `POST /key/down/<qcode>` → QMP `input-send-event` | `tools/a7c_panel.py` |
| 2 | QEMU 事件 → 输入模型 | `qemu_input_event_send_impl()` → `a7c_rear_key()` → `a7c_rear_key_do()` |
| 3（正规） | 输入模型 → 相机 | `a7c_rear.cakey` → slot-A 帧 byte 28/29（bit1=PLAY、bit2=MENU）→ 相机 CPU 轮询 slot-A 时取走 |
| 3（旁路） | 输入模型 → 相机 | `A7C_CAKEY_POKE` 直接写 guest RAM 里 av-cam 的 slot-A RX 缓冲（PA `0x034433A4+28`）与 input.ko 的解析副本（PA `0x04447B30` 等 6 处），相机经 front_key UIPC 读取 |

## 3. 定位过程与结论

### 3.1 QEMU 10.1 的输入派发只喂一个 handler（已修）

QEMU 10.1 的 `qemu_input_event_send_impl()`（`ui/input.c`）只把事件交给
`qemu_input_find_handler()` 返回的**第一个** handler。QMP `input-send-event` 不带
`head`/`device` 时 `src == NULL`，只会命中“未绑定 console”的 handler，排在后面的永远收不到。
修复：注册后调用 `qemu_input_handler_activate()` 把后部按键 handler 置顶。

### 3.2 CAkey 旁路是一次性写（已修）

原实现在 key-down 时把两个 key bit 写进 guest RAM **一次**。那是**电平**，相机按自己的
节奏（相隔数秒）才去读，字节早就被覆盖回去，按键就丢了。
修复：`a7c_cakey_poke()` 在按住期间每 `A7C_CAKEY_POKE_MS`（默认 50 虚拟 ms）
重写一次 key bit（读-改-写，只动那两位），松手后再保持 `A7C_CAKEY_POKE_GRACE_MS`。

### 3.3 相机在 live view 之后不再处理任何按键（**当前主阻塞**）

实测（`A7C_MOD_INSTALL_AFTER=900`，**这一轮完全没装 loader**）：

| 按键 | guest uptime | 画面是否变化 |
|---|---|---|
| `m`（MENU，长按 6 s） | 73 s | 否 |
| `h`→`m`（半按快门 + MENU） | 82 s | 否 |
| `spc`→`m` | 89 s | 否 |
| `m`（长按 8 s） | 97 s | 否 |
| `equal`（EV+） | 127 s | 否 |
| `minus` / `2` / `ret` / `down` / `up` / `right` / `left` / `f` / `delete` | 130–150 s | 全部否 |

**所有按键类别**（前键 CAkey、ADC 键、模式转轮、EV、ENTER）在 live view 之后都无效，
画面像素哈希完全不变。说明不是 MENU 特有的问题，而是相机 app 整体不再处理输入。

同时 `A7C_SLOTA_LOG=1` 的心跳显示：相机 CPU 一直在取 slot-A 帧（开机到 guest t≈63 s，
每 5 s 一条），**到 live view 切换的那一刻就停**，之后只发 `0x31`（slot B）帧。

### 3.4 根因：仿真的 live-view 流水线没跑完，相机 app 被饿死

在 guest 里取两次 `/proc/*/stat` 做差分（采样窗口 15 s）：

| pid | 名字 | jiffies | 状态 |
|---|---|---|---|
| 244 | `liro-kliro_101` | 1801 | R |
| 241 | `liro-kliro_66` | 1799 | R |
| 158 | `im.elf`（相机 app，185 线程） | 35 | S |
| 154 | `ash`（guest shell） | 247 | S |

两个相机子系统线程（`liro.ko` 的工作线程）**100% 空转**，把仿真的 CPU 吃满
（`/proc/loadavg` 一度到 94），`im.elf` 只分到 35 jiffies → 相机的 live-view 流水线
在仿真器里没有跑完 → app 被饿死 → 既不处理输入，也不刷新 OSD（画面完全静止）。

这与上游 a6400 的结论一致：那条机器**有**引擎时序事件模型（E0527：引擎帧事件 group A
IRQ 83 + 1 MHz 单次比较器 group B IRQ 84，1/8 帧 `int_HS` 比较器链设置 sub-micro 的
slot-A 许可标志），而 **a7C 这边没有这个模型**。本地 `refs/bionz-x-research` 里的
a6400 overlay 是旧版，不含 E0527/E0789 的修复。

### 3.5 ch0 loading 钉死 strobe（假设，已用探针证伪）

`a7c_ch0_loading()` 为真时 `a7c_sm_tick()` 会把 micro 的 strobe 拉高并 1 ms 后重排
（= 持续钉在高电平）；高电平意味着相机 CPU 跳过 slot-A 交换（"FrtComSkip"）。
探针 `A7C_CH0_LOG=1` 实测：分块在 guest t≈0.3 s 开始、t≈1.3 s 就结束，
`loading=0` 之后一直没变。**该假设被证伪**，30 s 封顶（`A7C_CH0_LOAD_MAX_MS`）
在这台机器上根本不会触发。

### 3.6 strobe 方波不能改（已实测有害）

`a7c_sm_tick()` 让 strobe 走 1 ms 高 / 49 ms 低的方波。真机上没问题（micro 用真实时钟，
和相机 tick 不同步），仿真器里两边都是虚拟时间 → 相位锁定，于是曾尝试给低电平相位
加抖动（`A7C_SM_STROBE_JITTER_MS`）。

**实测：抖动有害。** 加了抖动（13 ms）的那一轮：slot-A 轮询在 live view 切换点
（guest t≈66 s）就停了；串口 shell 从 21:16:06 起不再应答（`guest shell did not answer`），
loader 推送直接失败。恢复 1 ms/50 ms 后，slot-A 轮询跨过 live view 继续正常，
串口 shell 也恢复。这与上游 a6400 的结论一致：**`SM_STROBE` 的奇偶性必须保持**
（"leaves SM_STROBE parity intact so FrtComSkip stays 1 across the exposure window"）。

→ **`A7C_SM_STROBE_JITTER_MS` / `A7C_SM_STROBE_HI_US` / `A7C_SM_STROBE_MS` 保留为诊断旋钮，
默认 0（即原行为），正式验证里不要打开。**

### 3.7 hostwin 快通道缺件（已修）

`moddev.py` 有一条 hostwin 快通道：宿主把文件写进 16 MiB 共享窗口（机器选项
`hostwin=FILE` → PA `0x50000000`），guest 里的 helper `tools/hostwin_get` 通过 `/dev/mem`
把它读出来，注释里写明 “mods and the loader reach the guest **in a second instead of
minutes** over the serial console”。

但 `tools/hostwin_get` **只��源码没编译**，`hostwin_ok()` 直接失败并回落到串口：

| 通道 | guard(558252 B) 推送耗时 |
|---|---|
| 串口回落 | 345–361 s |
| hostwin（编出 helper 后） | **18 s** |

编译命令（helper 是 freestanding 裸系统调用小程序，ARM 软浮点 ABI）：

```bash
bash tools/build_hostwin_get.sh            # 本仓库
# 等价于：
arm-linux-gnueabi-gcc -marm -march=armv5te -Os -static -nostdlib \
    -ffreestanding -fno-builtin -o hostwin_get hostwin_get.c
```

编译产物 1996 B，`verify_elf_abi.py --mode exec` **PASS**（e_flags `0x5000200`）。

## 4. 补丁

四处改动，除 handler 置顶外全部带环境变量开关，默认行为与原来一致。

### 4.1 改动清单

1. **handler 置顶**：`qemu_input_handler_register()` 之后调用 `qemu_input_handler_activate()`。
2. **CAkey 周期性写**：新增 `a7c_cakey_poke()` / `a7c_cakey_tick()` / `a7c_cakey_poke_arm()`。
3. **ch0 loading 封顶**：新增 `A7C_CH0_LOAD_MAX_MS`（默认 0 = 不限）。
4. **诊断探针**：`A7C_KEY_LOG=1`、`A7C_CH0_LOG=1`（已有 `A7C_SLOTA_LOG=1` / `A7C_SM_TXLOG=1`）。

### 4.2 新增环境变量

| 变量 | 默认 | 作用 |
|---|---|---|
| `A7C_CAKEY_POKE_MS` | 50 | CAkey 电平重写周期（虚拟 ms）**（关键）** |
| `A7C_CAKEY_POKE_GRACE_MS` | 1000 | 松手后继续保持已释放电平的时间 |
| `A7C_CAKEY_POKE_LOG` | 关 | 每次重写打一行 |
| `A7C_CH0_LOAD_MAX_MS` | 0（不限） | ch0 loading 总时长上限 |
| `A7C_CH0_LOG` | 关 | ch0 状态探针 |
| `A7C_KEY_LOG` | 关 | 按键事件探针 |
| `A7C_SM_STROBE_HI_US` | 1000 | strobe 高电平时长（µs）**（不要改）** |
| `A7C_SM_STROBE_MS` | 50 | strobe 周期（ms）**（不要改）** |
| `A7C_SM_STROBE_JITTER_MS` | 0 | 低电平相位抖动**（实测有害，勿用）** |
| `A7C_SM_STROBE_LOW` | 关 | strobe 常低（未验证） |

## 5. 验证记录（2026-12-09）

| 项 | 结果 |
|---|---|
| QMP → 仿真器 → 输入模型 | **通**：`a7c key m down cakey=0000` / `a7c key m up cakey=0004` |
| 输入模型 → slot-A 帧 | **通**：`a7c slot-A #N ... keys=0004`（开机期 182 帧带 MENU 位） |
| 输入模型 → 相机 UI | **通**（一次）：Sony 菜单实测打开（见 §5.1） |
| live view 之后的按键 | **不通**：所有键类都无效（§3.3） |
| loader 安装 | **通**：`pushed mlv2_guard 558252 B / mlv2.req 1216 B / core.bin 11024 B`（fnv ok），`guard install: MLV2_RESULT=0 changed=1` |
| guard 钩子状态 | **通**：`mlv2_guard check` → `STATE hooks=v2 v1_build=-1 shim=shim` |
| `mod_loader.log` 的 `tab6_*` 四行 | **未达成**：loader 的 set_root 钩子要等菜单 root 重设，而菜单只在 live view 前的那一小段窗口能打开（§3.4） |

### 5.1 菜单打开的截图

按 MENU（长按 6 s）后，相机进入原厂菜单：顶部 6 个页签
（相机1 / 相机2 / 地球 / 播放 / 工具箱 / ★自定义操作），正文是第 6 栏的「自定义操作2」。

![QEMU 里打开的 α7C 原厂菜单](QEMU_FRONT_KEY_PATH.menu.png)

### 5.2 为什么还没拿到 `tab6_*`

`set_root` 钩子要等菜单 root 被重新设置。菜单只能在相机进入 live view 之前的窗口里打开；
live view 之后 app 被饿死（§3.4），菜单再也打不开、也重绘不了。

所以现在卡住的不是插件代码，而是**仿真器的 live-view 流水线**：
把 `liro` 那条链路跑完（或补上 a6400 的 E0527 引擎时序模型），相机 app 才能在
live view 下继续处理输入，loader 的 set_root 才有第二次机会命中。

## 6. 复现步骤

```bash
# 1) 打补丁（源码在 qemu-overlay/hw/arm/sony_a7c.c）
cd /root/a7c-emulator
bash setup-qemu.sh            # 把 qemu-overlay/ 的改动同步进 qemu/ 并 ninja 重建

# 2) 编 hostwin helper（否则 loader 推送会退回串口，耗时 345 s）
bash /mnt/d/A7C项目开发/a7c-emulator-lab/tools/build_hostwin_get.sh

# 3) 起仿真器（面板 + 诊断）
python3 tools/a7c_panel.py --card none --port 18644 \
  --env A7C_FRESH=0 --env A7C_KEY_MS=1000 --env A7C_CAKEY_POKE=1 \
  --env A7C_KEY_LOG=1 --env A7C_SLOTA_LOG=1 --env A7C_SM_TXLOG=1 --env A7C_CH0_LOG=1

# 4) 观察
grep -a "a7c key"   out/panel-qemu.log     # 按键进到了输入模型
grep -a "slot-A"    out/panel-qemu.log     # 相机还在轮询 slot-A（每 5 s 一条心跳）
grep -a "a7c ch0"   out/panel-qemu.log     # ch0 loading 状态
```

## 7. 已知未解项

- **主阻塞**：live view 之后相机 app 被饿死（`liro-kliro_*` 线程 100% 空转，仿真的 CPU
  饱和）→ 所有按键无效、OSD 不刷新、slot-A 轮询停止。需要补 a6400 的 E0527 引擎时序
  事件模型，或等价地把 liro 流水线跑完。
- 相机 CPU 在 live view 之后不再轮询 slot-A（§3.3/§3.4），上游 a6400 靠引擎时序链维持。
- `A7C_SM_STROBE_LOW`（strobe 常低）未验证，留作后续实验。
- `mod_loader.log` 的 `tab6_*` 四行仍未取到（§5.2）。

## 8. 出处与授权

- 仿真器源码来自本实验室的上游研究仓（`refs/bionz-x-research`），补丁只改本实验室自己的 overlay 文件。
- 本仓库整体 PolyForm Noncommercial 1.0.0，禁止商用。
- 补丁不涉及机身镜像 / 证书 / eMMC dump，不上传公共仓库。
