# 协议笔记：α7C 机内快门与对焦步进（FW 2.00）

本文记录在 **Sony ILCE-7C（α7C）固件 2.00**（`/version.txt = 39119_05.2021111501`）
上实测通过的机内控制路径。所有结论都在真机验证过，日志见 `docs/evidence/`。

> 适用性警告：地址与键码是硬编码的，换机型/固件必死。仅在 α7C FW 2.00 验证。

---

## 1. 通道：InfraInput 服务队列 `0x007A0020`

相机应用（`im.elf`）内的输入服务 `InfraInput` 通过 OSAL 队列 `0x007A0020`
接收物理按键事件。索尼自家的 Wi-Fi 遥控走的就是这条路：

```
InfraInputUtil::SendEvtToInput(key, status, ex_info)
  ├─ 逻辑键 0x0D/0x0E 经 key-config 表 0x1a 映射为物理键码 0x1A00000D/0x1A00000E
  ├─ osal_valloc_msg_wait(0x007A0020, &msg, 16, 1)
  ├─ 填 16 字节 { key_code, sub_key_code=0, status, ex_info }
  └─ osal_snd_msg(0x007A0020, msg)
```

**消息格式（16 字节，4 个 u32）：**

| 偏移 | 字段 | 说明 |
|---|---|---|
| +0x0 | `key_code` | 物理键码，见 §2 |
| +0x4 | `sub_key_code` | 固定 0 |
| +0x8 | `status` | **1 = 按下，0 = 抬起** |
| +0xC | `ex_info` | 模拟量/步进量（有符号 32 位） |

**关键点：按键必须成对发送（按下 → 抬起）。**只发按下不抬起会让相机停在按键被按住的状态。

### 为什么不用事件推送（EventManager::push）

`EventManager::push` + `0x1501xxxx` 事件 ID 也能让 MENU 菜单弹出，但**对焦环和快门不走
这条路**：它们由 `InfraInput` → 相机状态机处理，`0x007A0020` 才是正确入口。

---

## 2. 键码表（key-config 源 `0x1a`，从 `libObj.so` 符号表提取）

完整的"遥控键"表在 `libObj.so` 中是 `{u32 code, char *name}` 数组。
本机提取到的全部条目（FW 2.00）：

| 键码 | 名称 | 用途 |
|---|---|---|
| `0x1A000001` | `KEY_REMOTE_AEL` | 曝光锁定 |
| `0x1A000002` | `KEY_REMOTE_AFL` | 对焦锁定 |
| `0x1A000003` | `KEY_REMOTE_EXP_COMP_MINUS` | 曝光补偿 - |
| `0x1A000004` | `KEY_REMOTE_EXP_COMP_PLUS` | 曝光补偿 + |
| `0x1A000005` | `KEY_REMOTE_FEL` | 闪光锁定 |
| `0x1A000006` | `KEY_REMOTE_FLASH_COMP_MINUS` | 闪光补偿 - |
| `0x1A000007` | `KEY_REMOTE_FLASH_COMP_PLUS` | 闪光补偿 + |
| `0x1A000008` | `KEY_REMOTE_FNUM_MINUS` | 光圈 - |
| `0x1A000009` | `KEY_REMOTE_FNUM_PLUS` | 光圈 + |
| `0x1A00000A` | `KEY_REMOTE_ISO_MINUS` | ISO - |
| `0x1A00000B` | `KEY_REMOTE_ISO_PLUS` | ISO + |
| `0x1A00000C` | `KEY_REMOTE_MOV_REC` | **录像启停** |
| **`0x1A00000D`** | **`KEY_REMOTE_S1`** | **快门半按** |
| **`0x1A00000E`** | **`KEY_REMOTE_S2`** | **快门全按** |
| `0x1A00000F` | `KEY_REMOTE_SS_MINUS` | 快门速度 - |
| `0x1A000010` | `KEY_REMOTE_SS_PLUS` | 快门速度 + |
| `0x1A000011` | `KEY_REMOTE_ZOOM_TELE` | 变焦（远） |
| `0x1A000012` | `KEY_REMOTE_ZOOM_WIDE` | 变焦（广） |
| `0x1A000013` | `KEY_REMOTE_INTERVAL_REC` | **间隔拍摄开关** |
| `0x1A000014` | `KEY_REMOTE_PC_MOV_REC` | PC 录像 |
| `0x1A000015` | `KEY_REMOTE_AUDIO_REC` | 录音 |
| `0x1A000019` | `KEY_REMOTE_AF_AREA_POINT` | 对焦区域选择 |
| `0x1A000020` | `KEY_REMOTE_FOCUS_MAGNIFIER` | 放大对焦 |
| `0x1A000021` | `KEY_REMOTE_UP` | 上 |
| `0x1A000022` | `KEY_REMOTE_DOWN` | 下 |
| `0x1A000023` | `KEY_REMOTE_LEFT` | 左 |
| `0x1A000024` | `KEY_REMOTE_RIGHT` | 右 |
| **`0x1A000025`** | **`KEY_REMOTE_FOCUS_DRIVE_NEAR_FAR`** | **对焦步进（ex_info 携带步进量）** |
| `0x1A000026` | `KEY_REMOTE_AF_MF_CHANGE` | AF/MF 切换 |
| `0x1A000027` | `KEY_REMOTE_AF_MF_HOLD` | AF/MF 保持 |
| `0x1A000028` | `KEY_REMOTE_PIXEL_SHIFT_SHOOTING_CANCEL` | 像素偏移取消 |
| `0x1A000029` | `KEY_REMOTE_AWBL` | 白平衡锁定 |
| `0x1A00002A` | `KEY_REMOTE_HFR_STANDBY` | 超慢动作待机 |
| `0x1A00002B` | `KEY_REMOTE_HFR_RECORDING_CANCEL` | 超慢动作取消 |
| `0x1A00002C` | `KEY_REMOTE_TRANSFER_MTP_MODE` | 传输模式（危险） |
| `0x1A00002D` | `KEY_REMOTE_TRANSFER_CAPTURE_MODE` | 传输模式（危险） |
| `0x1A00002E` | `KEY_REMOTE_FORMAT` | ⚠️ **格式化（绝对不要碰）** |
| `0x1A00002F` | `KEY_REMOTE_STEP_FOCUS_NEAR` | 步进对焦（近，未验证） |
| `0x1A000030` | `KEY_REMOTE_STEP_FOCUS_FAR` | 步进对焦（远，未验证） |
| `0x1A000031` | `KEY_REMOTE_DATE_TIME_SETTLED` | 时间设置完成 |
| `0x1A000032` | `KEY_REMOTE_WHITE_BALANCE_INITIALIZE` | 白平衡初始化 |
| `0x1A000033` | `KEY_REMOTE_PROGRAM_SHIFT_PLUS` | P 档偏移 + |
| `0x1A000034` | `KEY_REMOTE_PROGRAM_SHIFT_MINUS` | P 档偏移 - |
| `0x1A000035` | `KEY_REMOTE_DATE_TIME_SET_START` | 时间设置开始 |
| `0x1A000036` | `KEY_REMOTE_ONE_PUSH_AF` | **单次自动对焦** |
| `0x1A000037` | `KEY_REMOTE_ZOOM_LEVER` | 变焦拨杆 |
| `0x1A000038` | `KEY_REMOTE_CWB_CAPTURE_STANDBY` | 自定义白平衡待机 |
| `0x1A000039` | `KEY_REMOTE_CWB_CAPTURE_CANCEL` | 自定义白平衡取消 |
| `0x1A00003A` | `KEY_REMOTE_CWB_CAPTURE` | 自定义白平衡捕获 |
| `0x1A00003D` | `KEY_REMOTE_SELECTED_MEDIA_FORMAT` | ⚠️ 卡格式化 |
| `0x1A00003E` | `KEY_REMOTE_HIGH_RESOLUTION_SS_PLUS` | 高分辨率快门 + |
| `0x1A00003F` | `KEY_REMOTE_HIGH_RESOLUTION_SS_MINUS` | 高分辨率快门 - |
| `0x1A000040` | `KEY_REMOTE_TOUCH_OPERATION` | 触摸操作 |
| `0x1A000041` | `KEY_REMOTE_TOUCH_OPERATION_CANCEL` | 触摸操作取消 |
| `0x1A000042` | `KEY_REMOTE_FORMAT_CANCEL` | 格式化取消 |

其它键源（同样可注入，未逐一验证）：
`0x1B000001 KEY_HDMI_INPUT_JACK`、`0x1C000001 KEY_BLUETOOTH_LOWENERGY_MOV_REC` …

---

## 3. 对焦步进：`0x1A000025` + `ex_info`

同一个键码，用 `ex_info` 携带**有符号步进量**：

```
按下: { 0x1A000025, 0, 1, +N }
抬起: { 0x1A000025, 0, 0, +N }
N < 0 = 向近, N > 0 = 向远
```

### 步进量的实际语义（实测）

| N | 效果 |
|---|---|
| 1..2 | 极小/几乎不动（部分镜头等于 0） |
| 3 | 小步（可见但很小） |
| 4..5 | 中等 |
| 6 | 中大 |
| **7** | **跳到镜头的最大步，不是线性延续** |

也就是说 1..6 近似线性，而 **7 是"最大预设"**。做均匀包围请用 1..6。

### 一个已排除的误区

`IssueCommandSync(cat=0x3100, id=0x6530, param=0x9c40)` 这类"相机消息"返回 `rc=0`，
但**镜头完全不动**（实测 100+ 次、照片清晰度无变化）。不要用那条路。

---

## 4. 拍摄完成事件 `0x202D0006`

相机在完成一次拍摄后会向 OSAL 接收队列投递 `0x202D0006`（消息首字）。

实测延迟：**按下 S2 抬起后约 64 ms**（不是等写卡完成，是传感器读出完成）。

用途：作为包围循环的步进时机——收到该事件后再发对焦步进，镜头一定会动；
靠固定 sleep 猜测会踩到"相机忙时忽略对焦事件"的问题。

### 钩子位置（FW 2.00）

```
libObj.so + 0x013D1568   ← osal_rcv_msg_tmo 的 GOT 槽
调用约定: int (*)(u32 qid, void **out, u32 b, u32 c)
*out 指向消息；消息[0] == 0x202D0006 即拍摄完成
```

钩子函数必须**先转发给原函数**，再判断消息，最后返回原返回值。

---

## 5. 需要的 GOT 槽（FW 2.00）

| 用途 | 偏移 |
|---|---|
| `osal_valloc_msg_wait` | `libObj + 0x013D0FE8` |
| `osal_snd_msg` | `libObj + 0x013D173C` |
| `osal_rcv_msg_tmo` | `libObj + 0x013D1568` |
| `pthread_create` | `libObj + 0x013D065C` |

`libObj` 基址从 `/proc/self/maps` 读取（ASLR 安全）。

---

## 6. 时序（实测）

```
S1 按下 → 150ms → S2 按下 → 220ms → S2 抬起 → 120ms → S1 抬起
等待 0x202D0006（通常 ~64ms）
对焦步进：按下 → 70..120ms → 抬起
等 700..850ms 让镜头稳定
下一张
```

---

## 7. 来源与致谢

- 键码表与"InfraInput 测试钩子"思路来自 **DevCrashDay/a6400**（MIT）的
  `focus_bracket/FOCUS_STEP_RESEARCH.md` 与 `shutter.sh`：该工程在 ILCE-6400 上
  用 `0x1A00000D/0x1A00000E/0x1A000025` 实现了快门与对焦步进。
- 键码→名称表、`0x202D0006` 事件、GOT 偏移由本项目在 α7C FW 2.00 上实测确认。
- 参考：ivica00/bionz-x-research（MIT）的 av-cam / LIRO 命令映射。
