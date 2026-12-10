# tests/fixtures —— 离线关口的固定夹具

## default-18.bin

* 用途：tests/test_look_picker_a7c.py 把这个包当成「SD 卡上的一个滤镜包」，
  用来离线验证热导入（FAT32 中文长文件名 / exFAT 64 位 / 8.3 短名回退）。
* 格式：**ZVLOOK01 v1**（20 B 头 + 每档 2156 B + 4 B 全表 CRC32），18 档。
* 来源：与 a7c-look-v3/packages/default-18.bin 同一份数据，由上游
  https://github.com/dino2048/ZV-E10-Custom-LUT 的 looks/bundles/default-18.bin
  （v0.3.2 发布件）转换而来（上游是 24 项动态色度的 v2 格式，本机内核只认 8 项
  静态色度的 v1 格式，转换规则见 a7c-look-v3/docs/05-upstream-looks.md）。
* SHA-256：9e70f5df021f9f1c625d547dbf809fc6255c461d87c1ab81ccfd830a8ae74432
  （38,832 B）。

### 授权

* 上游**项目代码**是 GPL-3.0；本目录只有 .bin **数据文件**，没有与本仓任何
  二进制链接或混编。
* 柯达 13 款与 CineStill 800T 改编自 GlassMeter by Glass Works
  （https://glass-works.ai/），**CC BY 4.0**，需署名：
  *Film looks by Glass Works, used under CC BY 4.0*。
* 其余各档的拟合参考见 a7c-look-v3/packages/upstream/README.md。

## refs/ 下的 vendor 文件

测试还用到 refs/a7c-look-picker/vendor/zvc_fl4.ko（MIT，来自上游早期分支，
SHA-256 cc8bc5de7c0db6a613d11c8b2556f6ad621f3a865814607bc5153db853649963）。
refs/ 不进版本控制；该文件与发布包里的
release/beta-stage1-ram/payloads/03_lut_kernel/zvc_fl4.ko 是同一份二进制，
缺失时直接从发布包复制过去即可。
