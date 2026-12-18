# 事故记录：SD 卡「无法使用此存储卡」（2026-12-15）

> 本文是**红线事故档案**，独立于任何功能开发文档。
> 引用它的规则写在仓库根 `AGENTS.md` 的红线一节，请勿删除本文件。

**现象**：在机身里挂载覆盖文件并拍完照片后，相机报「无法使用此存储卡，请取出并重新插入存储卡，
然后进行格式化」，无法继续拍摄。

**起因（我方操作）**：为了自动取回照片，用 `mknod` 在 tmpfs 里造了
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

## 教训

1. Linux 用户态**读不到 SD 卡**：`mmca*` 只是壳子，块读全部 I/O error。
   照片只能经机身 Fsys、USB 卡模式或读卡器取得；
2. 任何 `mknod` / `mount` 作用在 `/dev/mmca*`、`/dev/mmcblk*` 上的操作都禁止
   （已写入 `AGENTS.md` 红线）；
3. `/dev` 下那些 `mmca`、`mmcaa`~`mmcad`、`mmca-char` 是 Sony 多卡槽字符设备，
   不是普通块设备，同样不要碰。

## 恢复

关机 → 取出卡 → 静置 ≥ 30 秒 → 插回 → 开机。
**不要格式化**：卡上同时存着插件载荷（`/mods`、`/ZVC`）和照片，格式化会把两者一并抹掉。
