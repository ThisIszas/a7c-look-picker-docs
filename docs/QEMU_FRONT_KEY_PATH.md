# QEMU 前部按键通路：MENU / PLAY 为什么到不了相机

> 适用：`a7c-emulator-lab`（mlv2 底座）+ QEMU 10.1.0 的 `sony-a7c` 机器  
> 补丁：`patches/a7c-emulator-front-key-input.patch`  
> 基线（打补丁前）`hw/arm/sony_a7c.c` md5 = `53ed5c234445b11ea641c27be3af8eca`

## 1. 现象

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

**实测结论：live view 起来之后相机 CPU 就不再轮询 slot-A 了**（见 §3.3），
所以真正把键送到相机的是段 3 的旁路，也就是 `A7C_CAKEY_POKE`。

## 3. 排查过程与结论

### 3.1 QEMU 10.1 的输入派发只喂一个 handler（已修）

QEMU 10.1 里 `qemu_input_event_send_impl()`（`ui/input.c`）是这样派发的：

```c
s = qemu_input_find_handler(1 << evt->type, src);
if (!s) {
    return;
}
s->handler->event(s->dev, src, evt);
```

`qemu_input_find_handler()` 只返回**第一个**匹配的 handler。QMP `input-send-event`
不带 `head`/`device` 时 `src == NULL`，只会命中“未绑定 console”的 handler，
排在后面的 handler 永远收不到事件（旧版 QEMU 会遍历所有 handler，10.1 语义变了）。
修复：注册后调用 `qemu_input_handler_activate()` 把后部按键 handler 移到链表头部。

### 3.2 CAkey 旁路是一次性写（这是真正的病根，已修）

原实现在 key-down 时把两个 key bit 写进 guest RAM **一次**。但那是**电平**，
相机按自己的节奏（相隔数秒）才去读；等它读到时字节早就被覆盖回去，按键就丢了。

修复：`a7c_cakey_poke()` 在按住期间每 `A7C_CAKEY_POKE_MS`（默认 50 虚拟 ms）
重写一次 key bit（读-改-写，只动那两位，其余字节保留），松手后再保持
`A7C_CAKEY_POKE_GRACE_MS` 让相机也看到 key-up。

### 3.3 相机 CPU 在 live view 之后不再轮询 slot-A（未解，原因已缩小）

`A7C_SLOTA_LOG=1` 的心跳显示：slot-A 帧一直被取到 guest t≈65 s（live view 起来的
那一刻），之后相机改为只发 `0x31`（slot B）帧，不再发 `0x21`（slot A）。

上游 a6400 的证据文档给出了同样的现象与解释：曝光窗口内 CPU 本来就会跳过自己的
slot-A 交换（`FrtComSkip` 恒为 1），并且 a6400 靠 **E0527 引擎时序事件模型**
（引擎帧事件 group A IRQ 83 + 1 MHz 单次比较器 group B IRQ 84，1/8 帧 `int_HS`
比较器链设置 sub-micro 的 slot-A 许可标志）来维持这条链路。
**a7C 这边没有这个模型**，本地 `refs/bionz-x-research` 里的 a6400 overlay 是旧版，
不含 E0527/E0789 的修复。

### 3.4 ch0 loading 钉死 strobe（假设，已用探针证伪）

`a7c_ch0_loading()` 为真时，`a7c_sm_tick()` 会把 micro 的 strobe 拉高并 1 ms 后重排
（= 持续钉在高电平）。高电平意味着相机 CPU 跳过 slot-A 交换（"FrtComSkip"）。
它的判据是“0x0F 分块在 300 ms 内不再到达”，所以只要分块一直来，strobe 就一直钉高。

新增探针 `A7C_CH0_LOG=1` 实测：分块在 guest t≈0.3 s 开始、t≈1.3 s 就结束，
`loading=0` 之后一直没再变。**该假设被证伪**，30 s 封顶（`A7C_CH0_LOAD_MAX_MS`）
在这台机器上根本不会触发。

### 3.5 strobe 方波不能改（已实测有害）

`a7c_sm_tick()` 让 strobe 走 1 ms 高 / 49 ms 低的方波。真机上没问题（micro 用真实
时钟，和相机 tick 不同步），仿真器里两边都是虚拟时间 → 相位锁定。
于是曾尝试给低电平相位加抖动（`A7C_SM_STROBE_JITTER_MS`）来破锁。

**实测结果：抖动有害。** 加了抖动（13 ms）的那一轮：

- slot-A 轮询在 live view 切换点（guest t≈66 s）就停了；
- 串口 shell 从 21:16:06 起不再应答（`guest shell did not answer: cat /proc/uptime`），
  loader 推送直接失败。

恢复成 1 ms/50 ms 后，slot-A 轮询跨过 live view 继续正常，串口 shell 也恢复。
这与上游 a6400 的结论一致：**`SM_STROBE` 的奇偶性必须保持**
（"leaves SM_STROBE parity intact so FrtComSkip stays 1 across the exposure window"）。

→ **`A7C_SM_STROBE_JITTER_MS` / `A7C_SM_STROBE_HI_US` / `A7C_SM_STROBE_MS` 保留为诊断旋钮，
默认 0（即原行为），不要在正式验证里打开。**

## 4. 补丁

四处改动，除 handler 置顶外全部带环境变量开关，默认行为与原来一致。

### 4.1 改动清单

1. **handler 置顶**：`qemu_input_handler_register()` 之后调用 `qemu_input_handler_activate()`，
   把后部按键 handler 移到 handler 链表头部，保证它第一个匹配（QEMU 10.1 语义）。
2. **CAkey 周期性写**：新增 `a7c_cakey_poke()` / `a7c_cakey_tick()` / `a7c_cakey_poke_arm()`，
   按住期间每 `A7C_CAKEY_POKE_MS` 虚拟毫秒重写一次 key bit。
3. **ch0 loading 封顶**：新增 `A7C_CH0_LOAD_MAX_MS`，从第一块分块起算，超过就认为
   “程序已装完”，不再把 strobe 钉高（默认 0 = 不限，本机用不到）。
4. **诊断探针**（只读，不改行为）：
   - `A7C_KEY_LOG=1`：打印每个按键事件（qcode、down/up、cakey/latch）。
   - `A7C_CH0_LOG=1`：每秒打印 ch0 分块年龄、首次分块时刻、`a7c_ch0_loading()` 状态。
   - 已有 `A7C_SLOTA_LOG=1`（slot-A 帧心跳）与 `A7C_SM_TXLOG=1`（CPU 请求的帧类型）。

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
| 输入模型 → slot-A 帧 | **通**：`a7c slot-A #N ... keys=0004` |
| 输入模型 → 相机 UI | **通**：Sony 菜单实测打开（见 §5.1） |
| loader 安装 | **通**：`pushed mlv2_guard 558252 B / mlv2.req 1216 B / core.bin 11024 B`（fnv ok），`guard install: MLV2_RESULT=0 changed=1` |
| guard 钩子状态 | **通**：`mlv2_guard check` → `STATE hooks=v2 v1_build=-1 shim=shim` |
| `mod_loader.log` 的 `tab6_*` 四行 | **未达成**（见 §5.2） |

### 5.1 菜单打开的截图

按 MENU（长按 6 s）后，相机进入原厂菜单：顶部 6 个页签
（相机1 / 相机2 / 地球 / 播放 / 工具箱 / ★自定义操作），正文是第 6 栏的「自定义操作2」。

### 5.2 为什么还没拿到 `tab6_*`

loader 的 set_root 钩子要等菜单 root 被重新设置。实测顺序错了：

1. 21:29 菜单先打开了（此时 loader 还没装，钩子不存在）；
2. 21:30:41–21:37:01 面板在这期间推送 loader 文件 ——
   `moddev.py` 的注释明确写着“在 live view 起来时推送文件会卡死 live-view 流水线、
   OSD 永久翻转、MENU 画不出来（2026-11-27 见过）”；
3. 之后菜单不再重绘（连 ADC 方向键都无响应），`set_root` 永远等不到。

**正确顺序：先让面板把 loader 装完（`installed: open MENU to load the core`），
再按 MENU。**

## 6. 复现步骤

```bash
# 1) 打补丁（源码在 qemu-overlay/hw/arm/sony_a7c.c）
cd /root/a7c-emulator
bash setup-qemu.sh            # 把 qemu-overlay/ 的改动同步进 qemu/ 并 ninja 重建

# 2) 起仿真器（面板 + 诊断）
python3 tools/a7c_panel.py --card none --port 18644 \
  --env A7C_FRESH=0 --env A7C_KEY_MS=1000 --env A7C_CAKEY_POKE=1 \
  --env A7C_KEY_LOG=1 --env A7C_SLOTA_LOG=1 --env A7C_SM_TXLOG=1 --env A7C_CH0_LOG=1

# 3) 等面板把 loader 装完（状态变成 "installed: open MENU to load the core"），
#    期间不要按任何键；装完再按 MENU

# 4) 观察
grep -a "a7c key"   out/panel-qemu.log     # 按键进到了输入模型
grep -a "slot-A"    out/panel-qemu.log     # 相机还在轮询 slot-A（每 5 s 一条心跳）
grep -a "a7c ch0"   out/panel-qemu.log     # ch0 loading 状态
```

## 7. 已知未解项

- 相机 CPU 在 live view 之后不再轮询 slot-A（§3.3）。要彻底解决需要补 a6400 的
  E0527 引擎时序事件模型，或者找到 a7C 上等效的 slot-A 许可来源。
- `A7C_SM_STROBE_LOW`（strobe 常低）未验证，留作后续实验。

## 8. 出处与授权

- 仿真器源码来自本实验室的上游研究仓（`refs/bionz-x-research`），补丁只改本实验室自己的 overlay 文件。
- 本仓库整体 PolyForm Noncommercial 1.0.0，禁止商用。
- 补丁不涉及机身镜像 / 证书 / eMMC dump，不上传公共仓库。
