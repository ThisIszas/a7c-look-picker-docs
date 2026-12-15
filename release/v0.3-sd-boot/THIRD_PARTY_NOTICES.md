# 致谢与第三方上游许可声明（Acknowledgements & Third-Party Notices）

本项目得以落地，离不开开源相机逆向与微单插件社区诸多先行者的研究、工具与公开文档。
以下完整列出本项目参考、研究或按原许可证封装调用的上游开源项目，致以诚挚感谢，并严格保留其原始版权与许可声明。

> **上游快照**：本发布包底座为官方上游 `waisiwei17/sony-a7c-open-plugin` **v0.5.0**（快照
> `f67871d`）；`sd_card_files/mods/ScreenCal.mod`（v2.2.3）与
> `sd_card_files/mods/MenuTouchFull.mod`（v3.5.4）两个预编译件已于 2026-12-16 增量同步自
> 同仓 **v0.5.1**（快照 `50ff2c5`），许可同为 PolyForm Noncommercial 1.0.0，
> 本文件与 NOTICE 的 Required Notice 原文继续适用。

---

## 一、上游参考与依赖仓库总表

| 上游仓库 | 参考快照 Commit | 原始许可证 | 本项目致谢与使用范围 |
| --- | --- | --- | --- |
| [`ivica00/bionz-x-research`](https://github.com/ivica00/bionz-x-research) | `5fcef14f` | **MIT**（宿主机仿真器为 **GPL-2.0**） | 感谢其开创性的 SMOD v2 / `mlv2` 模块加载架构、`MenuTouchFull` 思路与仿真沙盒参考。 |
| [`harrisonzhenghanyu-web/a7c-look-picker`](https://github.com/harrisonzhenghanyu-web/a7c-look-picker) | `343c6199` | **PolyForm Noncommercial 1.0.0**（其 `vendor/zvc_fl4.ko` 按原 `NOTICE` 以 **MIT** 分发） | 感谢其率先在 α7C FW 2.00 真机验证 `zvc_fl4.ko` 实时色彩管线与独立悬浮层路径。 |
| [`dino2048/ZV-E10-Custom-LUT`](https://github.com/dino2048/ZV-E10-Custom-LUT) | `a30b0180` | **GPL-3.0**（早期 MIT 分支衍生出 `zvc_fl4.ko`） | 感谢其开创性的 `zvc_fl4` 实时 LUT 管线、`FD_*` 协议与微调 / `/ZVC/` 热导入设计思路。 |
| [`dino2048/zv-e10-toolkit`](https://github.com/dino2048/zv-e10-toolkit) | `c7dc46e6` | **MIT** | 感谢其 Windows 下 Sony USB Service Mode 长度分帧修复（`zve10_senser.py`）与单线程安全会话规范。`vendor_usb/zve10_senser.py` 完整保留其 MIT 许可。 |
| [`ma1co/Sony-PMCA-RE`](https://github.com/ma1co/Sony-PMCA-RE) | `a82f5baa` | **MIT** | 感谢开源索尼相机 USB 逆向基石项目 `Sony-PMCA-RE`。`vendor_usb/pmca/` 仅封装其纯 Python MIT USB 传输层并完整保留原许可。 |
| [`nolan2628/ZVE10-Plugin`](https://github.com/nolan2628/ZVE10-Plugin) | `b5ebe44b` | **GPL-3.0** | 感谢其在 Cortex-A5 `softfp` / `GLIBC` ABI 校验规范方面的工程经验参考。 |
| [`PCIEARIA/A6400-Extra-Menu`](https://github.com/PCIEARIA/A6400-Extra-Menu) | `542bac01` | **PolyForm Noncommercial 1.0.0** | 感谢其在 BIONZ X 原生菜单与纯 RAM 注入领域的早期探索与经验总结。`Required Notice: Copyright 2026 A6400 Extra-Menu contributors.` |
| [`jbera123/sony-a7c-jerry`](https://github.com/jbera123/sony-a7c-jerry) | `3f8b2d5a` | **PolyForm Noncommercial 1.0.0** | 感谢其基于本项目适配 α7C 的早期探索与纯 RAM 快门音效行替换思路参考。 |
| [`751K/sony-look-bridge`](https://github.com/751K/sony-look-bridge) | 社区参考 | **MIT**（代码与工具方法；附带第三方相机配置数据不涵盖 MIT） | 感谢其在索尼创意外观参数对比与管线对齐方法方面的开源研究参考。 |
| [`abpy/FujifilmCameraProfiles`](https://github.com/abpy/FujifilmCameraProfiles) | 社区参考 | **CC BY-NC-SA 4.0** | 感谢社区整理的富士胶片模拟风格参考资料（遵循非商业、署名与同协议共享原则）。 |

---

## 二、随发布包分发的上游 MIT 组件完整许可声明

以下 MIT 版权与许可声明适用于随本仓库及发行包一同分发的上游 MIT 组件：

1. **`bionz-x-research` (`mlv2` / SMOD v2 架构参考与衍生)**：`Copyright (c) 2026 ivica00` (MIT License)
2. **`zvc_fl4.ko`（源自早期 MIT `ZV-E10-Custom-LUT` α7C 移植件）与 `zve10_senser.py` (`zv-e10-toolkit`)**：`Copyright (c) 2026 dino2048` (MIT License)
3. **`Sony-PMCA-RE` (`pmca/` USB 通信层)**：`Copyright (c) 2015 ma1co` (MIT License)

```text
Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## 三、本仓库原创成果的署名、非商业与社区 `.cube` LUT 引用规范

1. **本仓库原创产出（[`LICENSE`](LICENSE) + [`NOTICE`](NOTICE)）**：
   - 本仓库文档、部署工具、UI 设计、α7C 色彩优化方案及预编译分发包采用 **PolyForm Noncommercial License 1.0.0**，**严禁任何商业用途**。
   - 任何引用、移植、二次开发或分发，均必须在显眼位置注明来源 **[https://github.com/waisiwei17/sony-a7c-open-plugin](https://github.com/waisiwei17/sony-a7c-open-plugin)** 并保留 `Required Notice:` 声明。
2. **第三方开源 `.cube` 3D LUT 素材说明**：
   - 用户如自行使用 `a7c_pack_lut_bundle.py` 将社区开源 `.cube` LUT（例如采用 MIT 或 CC-BY-4.0 许可的公开胶片/电影模拟 LUT）打包进 SD 卡 `/ZVC/*.bin` 分享给他人进行非商业测试，请务必遵循原 `.cube` 作者的许可证要求，在旁附带 `CREDITS.txt` 注明原 LUT 仓库、作者姓名与许可证类型，切勿将他人的开源 LUT 当作自有商业素材售卖。

---

## 四、本包随附的 10 个 `/ZVC/` 滤镜包来源与许可

本包的 `sd_card_files/ZVC/` 随附 10 个滤镜包 / 98 款（V5.0），逐包的来源、拟合参照与许可见同目录的 **[`ZVC_CREDITS.txt`](ZVC_CREDITS.txt)**。要点：

- 品牌包（索尼 / 富士 / 徕卡 / 柯达 / 理光）由 `dino2048/ZV-E10-Custom-LUT` 的发布包数据转换而来，仅含数据文件，不含上游源码；其中柯达 13 款与 CineStill 800T 参照 GlassMeter（Glass Works，CC BY 4.0），署名要求：`Film looks by Glass Works, used under CC BY 4.0`。
- `索尼理光扩展-11款.bin` 即上游 open-plugin 扩展包 `a7c_extra_11.bin`（字节相同），PolyForm Noncommercial 1.0.0。
- `哈苏-5款.bin` / `阿莱-2款.bin` / `星星推荐-8款.bin` 走 `bheesma/V-Log-Alchemy`（Apache-2.0）的渲染路径与 `Dathinel/rodaje-camaras`（CC0-1.0）的公开公式现算，属社区复刻，**未再分发任何 ARRI / Hasselblad 官方 LUT**。
