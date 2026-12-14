# Sony α7C (ILCE-7C) Open Plugin Project — `v0.5.0` SD-Boot & Stage 3 Plugins

<p align="center"><a href="README.md">简体中文</a> | <strong>English</strong></p>

> **Official Repository**: **[https://github.com/waisiwei17/sony-a7c-open-plugin](https://github.com/waisiwei17/sony-a7c-open-plugin)**
> **License**: **PolyForm Noncommercial License 1.0.0** (**Strictly noncommercial; mandatory attribution required — see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE)**)
> **Supported Body & Firmware**: **Sony α7C Mark I (`ILCE-7C`) + Stock Firmware `Ver. 2.00` ONLY** (`/version.txt == 39119_05.2021111501`)

---

## 📦 Release Format & Transparency Note

`v0.5.0` builds on the stable **SD-Card Auto-Boot Loader (Stage 2.3)** and **α7C-dedicated in-camera color optimization** by uniting three Stage 3 plugins: **`ScreenCal.mod` v2.1** (real-time hardware LCD color calibration), **`AspectCrop.mod` v1.0** (Live-View framing masks + lossless MCU JPEG cropping), and **`ShutterSound.mod` v2.1** (custom electronic shutter sounds + offline browser converter). This release continues to ship **offline-simulated & hardware-verified precompiled upgrade packages free for all photographers**, while keeping **all install/upgrade/uninstall scripts, the MIT USB transport layer, SD card preparation utilities, the `.cube` LUT packager, and the offline `a7c_sound_studio.html` tool 100% open-source and auditable** (zero writes to `/usr` or any stock firmware partition). **Existing `v0.3.x` / `v0.4.0` users do NOT need USB or boot-shell reinstallation** — simply update SD `/mods/` and pull the battery once!

*(Note: The pure-RAM zero-persistence `v0.2.2-beta` release remains preserved in git tags and [`release/beta-stage1-ram/`](release/beta-stage1-ram/) for **debugging only** — a pure-RAM install lives in the camera's 1 MiB `/tmp_bt` RAM disk and is **gone after the next battery pull**, so it is not an installation. For everyday use, install the persistent `a7c-open-plugin-v5.0-sd-boot.zip` instead.)*

---

## ✨ Key Highlights in `v0.5.0`

### 📋 Complete `.mod` Filename & Feature Reference

> Quick lookup for every `.mod` file in `SD:/mods/` (and optional community mods) when upgrading from earlier releases (`v0.2.x` / `v0.3.x` / `v0.4.0`):

| Plugin Filename | Version / Size | Core Feature Summary | Packaging / Introduced |
| --- | --- | --- | --- |
| `MenuTouchFull.mod` | `v3.2` (`5.0 KiB`) | Full touch support for stock menus, 1,500+ inline popups, and the 12-cell `Fn` grid | Bundled (`v0.1+`) |
| `LookPicker.mod` | `v2.2.3` (`61.6 KiB`) | Real-time Creative Looks & film simulations (18 α7C-calibrated looks + 6-axis tuning + SD `/ZVC/` hot-import, paired with `a7c_extra_11.bin`) | Bundled (`v0.1+`, re-tuned in `v0.3.0`) |
| `AspectCrop.mod` | `v1.0` (`23.8 KiB`) | Live-View framing masks (9 custom ratios incl. `65:24` XPan) + lossless MCU JPEG cropping to `SD:/CROP/` | Bundled (`v0.4.0`) |
| `ShutterSound.mod` | `v2.1` (`13.4 KiB`) | Custom electronic shutter sounds (3 built-in + pitch-preserving volume + SD `/SOUNDS/*.bin`, paired with `a7c_sound_studio.html`) | Bundled (`v0.4.0`) |
| `ScreenCal.mod` | `v2.1` (`13.7 KiB`) | **Hardware LCD Color Calibration** (1+4 presets + 4-axis tuning + translucent rail in Live View & Playback + auto LCD/EVF separation; zero effect on captured JPG/RAW) | Bundled (**NEW in `v0.5.0`**) |
| `SoftSkinMenu.mod` | Community PR #5 (`288 B`) | Unlocks hidden stock Soft Skin Effect menu at Camera Settings 1 (14/14) for still JPEGs (set back to Off before removing) | **Optional standalone** (`optional-soft-skin.zip`, not bundled by default) |

### 0. Stage 3 Plugins: `ScreenCal.mod` v2.1, `AspectCrop.mod` v1.0 & `ShutterSound.mod` v2.1
- **`ScreenCal` v2.1 (Hardware Real-Time Display Calibration)**:
  - **Fixes α7C Yellow/Green Rear LCD Cast in Pure RAM**: Adjusts the camera's display hardware pipeline (3×3 matrix + 11-bit 1-D LUT) purely in RAM — **never touches `/setting/Backup.bin` and never alters captured JPG/RAW image colors**; a battery pull restores 100% stock display;
  - **1+4 Out-of-the-Box Presets + 4-Axis Fine Tuning**: Includes `00 原厂默认` (Stock), `01 标准自然` (applied on first open to neutralize green/yellow cast), `02 苹果通透` (neutral white + crisp contrast), `03 人像微暖` (warm skin tones), and `04 户外强光` (daylight shadow lift), plus `Warmth`, `Tint`, `Saturation`, and `Contrast` tuning, one-tap `[Original A/B]` compare, and `[Reset]`;
  - **Minimalist Translucent Rail (Live View & Playback)**: Leaves ~62% of the frame clear on the left; works in both **Live View** and **Photo Playback** (`UP`/`DOWN` or rear dial switches presets live, `LEFT`/`RIGHT` adjusts tuning, `OK` confirms & closes while keeping calibration active, and 1-click reopens from `Mods` with status readout);
  - **Auto LCD / EVF Separation**: Calibrates the rear LCD only by default and restores stock EVF rendering automatically when your eye approaches the viewfinder (also supports toggling `同步EVF`).
- **`AspectCrop` v1.0 (Custom Framing Masks & Lossless MCU Cropping)**:
  - **9 Custom Framing Ratios**: `17:6`, `65:24` (Hasselblad XPan, default), `2.39:1`, `2.35:1`, `21:9`, `7:6`, `5:4`, `4:5`, `9:16` (omitting Sony's built-in `3:2/4:3/16:9/1:1`), with 4 dimming styles, 3 guide modes (`None / Frame / Rule of Thirds`), and 2 view areas (`Above Footer / Fullscreen`);
  - **Smart Live-View & EVF/LCD Integration**: Suppresses Sony's native grid line in pure RAM while active (restores cleanly on off, zero `Backup.bin` writes), auto-hides in Menu / Fn / Playback, and adapts cleanly between EVF and rear LCD;
  - **Touch + D-Pad/Wheel Control**: Use UP/DOWN or rear wheel to switch ratios, CENTER/OK to confirm & close rail, and MENU to close while open; 100% transparent to Sony controls when closed;
  - **SD Folder Requirement & Lossless Output**: Using framing masks only requires no extra folder. **To enable in-camera lossless JPEG cropping (`Auto Crop` or `[Crop Latest]`), create an empty uppercase `CROP` folder in the SD card root (`SD:/CROP/`) beforehand.** Cropped JPEGs (lossless frequency-domain MCU crop, updated EXIF dimensions, untouched `DCIM/`, `.ARW`, and `AVF_INFO`) go into `SD:/CROP/` (view via card reader; not shown in camera Playback by design);
  - **Why In-Camera Cropping Takes Several to ~15 Seconds (Not Frozen!)**: The α7C's embedded ARM Cortex-A5 CPU has no plugin-accessible hardware JPEG cropper, so the plugin performs pure-software lossless MCU bitstream re-packing of 24MP JPEGs. To keep Live-View smooth and prevent watchdog resets, it **deliberately throttles itself to ~8 ms CPU slices per UI frame** (and `Auto Crop` waits ~1–2s after capture for Sony to finish writing the original JPG). Watch the **top-left progress badge (`无损裁切 XX%` / `裁切中 XX%` → `已存 CROP/DSCxxxxx.JPG`)** — this is normal background work, **not a freeze**. Do not power off or pull battery/card mid-crop; use a U3/V30+ SD card and disable `Auto Crop` during bursts.
- **`ShutterSound` v2.1 (Custom Electronic Shutter Sounds + Offline Sound Studio)**:
  - **3 Distinct Built-In Sounds + SD Hot-Load**: Includes 3 distinctly voiced stock profiles (Stock Default / Mechanical Ka-Sha / Crisp Tap) plus unlimited custom `.bin` files in **`SD:/SOUNDS/`** with real filenames shown in UI;
  - **Minimalist Monochrome Card**: Compact translucent gray/black/white 4-row card (`Enable`, `Sound`, `Volume`, `Debounce`); use `◀▶` / wheel to switch silently and `OK` (or tap Sound/Volume) to audition immediately, with pitch-preserving linear Sony 24 kHz SDS ADPCM 25/50/75/100% volume scaling;
  - **Bundled Offline Converter (`a7c_sound_studio.html`)**: Open locally in any browser (zero uploads) to convert MP3/WAV/M4A/OGG/FLAC into camera-native **Sony 24 kHz SDS ADPCM `.bin`** files with waveform trim, 1 kHz cal tone, and hardware preview.

### 1. Standalone SD-Card Auto-Boot (No PC Needed Daily)
- **One-time lightweight boot shell (`62.6 KiB`)**: Installs cleanly with zero writes to `/usr` or stock firmware partitions. Once installed, booting with a plugin SD card inserted automatically loads the 7th **`Mods`** tab after **10–20 seconds**;
- **Hot-update mods & LUTs via SD card reader**: Adding or removing `.mod` plugins or `/ZVC/*.bin` look bundles only requires copying files onto your SD card (`/mods/` or `/ZVC/`);
- **Clean stock switching via battery pull**: To switch cleanly between a plugin card and a plain stock SD card (6 tabs), simply **remove and reinsert the battery once**;
- **Temporary bypass & one-click uninstall**: Create an empty 0-byte `A7C_OFF` file in the SD card root (or turn Bluetooth OFF) to boot stock temporarily, or run `--mode uninstall` over USB at any time to remove the boot shell completely.

### 2. α7C-Dedicated Color Optimization (18 Re-Tuned Built-In Looks + Comparisons)
Upstream default LUT packs were calibrated on ZV-E10, which caused undersaturation (~`0.66–0.69×`), muted contrast, and hue shifts on Sony α7C Mark I. `v0.3.0` re-tunes all 18 built-in looks specifically for α7C FW `2.00` (see [`docs/COLOR_OPTIMIZATION.md`](docs/COLOR_OPTIMIZATION.md) for principles and `.cube` crafting tips).

All comparison strips below were shot on the same **Sony α7C (FW `2.00`)** straight out of camera with EXIF stripped (left = ungraded reference, **top blue badge = legacy output, bottom orange badge = `v0.3.0` α7C-calibrated output**):

- **Slots 01–08 — Sony Creative Looks (`ST / PT / NT / FL / FL2 / FL3 / IN / SH`)**: Fixes legacy magenta/pink cast and crushed shadow contrast, restoring natural skin tones and crisp `FL2 / FL3` cyan-green shadows.
  ![01-08 Sony Creative Look Comparison](docs/assets/color_compare_01_08_sony.jpg)

- **Slots 09–16 — Fujifilm Simulations (`ClassicChrome / ClassicNeg / NostalgicNeg / Astia / Velvia / ProNegHi / ProNegStd / Provia`)**: Eliminates legacy undersaturation and hue drift, restoring `ClassicNeg` warm/cool separation, `NostalgicNeg` amber warmth, `Astia` skin clarity, and rich `Velvia` primaries.
  ![09-16 Fujifilm Simulation Comparison](docs/assets/color_compare_09_16_fuji.jpg)

- **Slots 17–18 — Ricoh GR Profiles (`GR_Positive / GR_Negative`)**: Replaces flat, washed-out legacy output with punchy `GR_Positive` contrast and muted cyan-gray `GR_Negative` film tones.
  ![17-18 Ricoh GR Comparison](docs/assets/color_compare_17_18_ricoh.jpg)

### 3. Included 11-Look Extension Pack (`a7c_extra_11.bin`) & Why Two Sets of `FL2 / FL3` Exist
Copy `release/v0.3-sd-boot/sd_card_files/ZVC/a7c_extra_11.bin` into SD `/ZVC/` and switch anytime in `Look Picker` → **`[导入]` (`Import`)**:
- **Indoor Warm-Light Presets (`FL2_Warm`, `FL3_Warm`)**:
  > **Why are there two sets of `FL2 / FL3`?**
  > Built-in **`FL2` / `FL3`** (slots 05–06) are tuned for **daylight and neutral white balance**. Under **warm indoor tungsten/LED lighting (`< 4700K`)**, daylight looks can appear slightly cool, so **`FL2_Warm` / `FL3_Warm`** in the extension pack are specifically adjusted for warm ambient light. Choose either set according to your shooting white balance — your camera's WB Kelvin and `A-B / G-M` shift remain active upstream and can be tweaked freely.
- **Additional Sony Looks**: `VV`, `VV2`, `BW`, `SE`
- **Additional Ricoh GR Looks**: `GR_HardMono` (hardware-locked pure neutral high-contrast monochrome with zero color tint), `GR_Monotone`, `GR_SoftMono`, `GR_Vivid`, `GR_Standard`

*(Also includes `MenuTouchFull` v3.2 full touch menus / 1,500+ inline popups / 12-cell `Fn` BFS touch, plus `LookPicker` v2.2.3 Glass Rail UI, 6-axis pure-RAM live tuning, and `.cube` LUT packager — all 5 mods total only `117.5 KiB` in `/mods/` with zero hook conflicts.)*

---

## 🚀 Quick Start (AI-Assisted Deployment & Upgrade Matrix)

### Option 1: Let Your AI Agent Deploy / Upgrade Safely (Recommended)
Download **`a7c-open-plugin-v5.0-sd-boot.zip`** from [**Releases**](https://github.com/harrisonzhenghanyu-web/a7c-look-picker/releases/tag/v5.0) (or sparse-checkout `release/v0.3-sd-boot/`) and ask your AI coding assistant:
> **"Please read `DEPLOY_FOR_AGENT.md`, confirm which user category matches my camera, and follow every step using `deploy_a7c_sd_boot.py` to safely prepare my SD card, verify my camera, and install/upgrade Sony α7C (FW 2.00) v0.5.0."**

👉 AI Deployment Manual (Chinese / detailed): **[`DEPLOY_FOR_AGENT.md`](DEPLOY_FOR_AGENT.md)**
👉 Upgrade Matrix & FAQ: **[`docs/UPGRADE_AND_FAQ.md`](docs/UPGRADE_AND_FAQ.md)**

### Upgrade Summary

| Your Current Setup | How to Upgrade |
| --- | --- |
| **0. Existing `v0.3.x` / `v0.4.0` SD-boot user** | ✅ **NO USB / NO boot-shell reinstall needed!** Download **`a7c-open-plugin-v5.0-sd-boot.zip`** from Releases (or run `--mode prepare-sd`):<br>① Power OFF camera and copy the Stage-3 `.mod` files (`ScreenCal.mod` / `AspectCrop.mod` / `ShutterSound.mod`) into **`SD:/mods/`**;<br>② Create empty **`SD:/CROP/`** in SD root if using lossless crop (and **`SD:/SOUNDS/`** if adding custom shutter `.bin` files);<br>③ Insert SD card, **pull battery `>= 30s`**, boot and wait 10–20s to open `Mods` |
| **1. Brand-new user** (never installed any mod) | Verify **α7C Mark I FW `2.00`**, Bluetooth ON, Airplane Mode OFF, USB = Mass Storage → run `--mode prepare-sd` (or copy `sd_card_files/` to SD root) → bind two-stage Zadig `libusb-win32` (`054C:0D29` & `054C:0336`) → run `--mode install --confirm-install` → unplug USB & battery pull `>= 30s` |
| **2. Existing `v0.1.x` / `v0.2.x` pure-RAM user** | No Zadig driver reinstall needed! Pull battery `>= 30s` to clear RAM → run `--mode prepare-sd` (preserves your existing `/ZVC/*.bin` packs) → run `--mode install --confirm-install` |
| **3. User with another third-party persistent mod** | ⚠️ **You MUST uninstall the third-party persistent mod first and cold-boot via battery pull to verify stock 6-tab menus!** The installer automatically blocks installation (exit code `3`) if unknown preload/boot hooks are detected. |

### Option 2: Manual Installation (Windows Interactive Menu / macOS / Linux)
Prefer installing step by step yourself without an AI Agent? Follow our full manual guide:
- **Step-by-step Manual Guide (Chinese)**: **[`docs/MANUAL_INSTALL.md`](docs/MANUAL_INSTALL.md)** (covers two-stage Zadig `libusb-win32` setup, Windows `install_windows.bat`, macOS/Linux CLI, battery-pull card switching, and error troubleshooting).
- Extract `a7c-open-plugin-v0.5.0-sd-boot.zip` and double-click **`install_windows.bat`** on Windows for `[1] verify-local`, `[2] prepare-sd`, `[3] check-only`, `[4] install`, `[5] status`, and `[6] uninstall`.

### Option 3: Pack Your Own `.cube` 3D LUTs
👉 LUT Packaging & Import Guide: **[`docs/LUT_IMPORT_GUIDE.md`](docs/LUT_IMPORT_GUIDE.md)** (uses zero-dependency [`release/v0.3-sd-boot/a7c_pack_lut_bundle.py`](release/v0.3-sd-boot/a7c_pack_lut_bundle.py))
👉 Color Optimization Details: **[`docs/COLOR_OPTIMIZATION.md`](docs/COLOR_OPTIMIZATION.md)**

---

## 🧩 Optional Community Experimental Mods (Not Bundled by Default)

- **`SoftSkinMenu.mod` (α7C FW `2.00` Soft Skin Menu Unlock — contributed by `@reproducepark`, PR #5)**:
  - **Standalone optional download (not included in default bundles)**: This mod is **not** bundled in `sd-boot.zip` or `new-mods-only.zip`. If you want to try it, download the standalone optional archive **`a7c-open-plugin-v0.5.0-optional-soft-skin.zip`** at the bottom of the [**Releases**](https://github.com/harrisonzhenghanyu-web/a7c-look-picker/releases/tag/v5.0) page (copy `mods/SoftSkinMenu.mod` to `SD:/mods/` and cold-boot via battery pull), or inspect the full source, offline check, and documentation in [`experimental/soft_skin_menu_fw200/`](experimental/soft_skin_menu_fw200/README.md).
  - **Mechanism & scope**: Exposes Sony's existing hidden **Soft Skin Effect** item at Camera Settings 1 → Shooting Assist (14/14) in RAM; **affects captured still JPEGs only (no effect observed in live view or movie preview)**.
  - **⚠️ Two important notes**: (1) After enabling `Soft Skin Menu` in `Mods`, **press `MENU` to exit and press `MENU` again to reopen** so page 14/14 initializes row 4 cleanly; (2) Soft Skin settings are stored by Sony in camera settings (disabling/deleting the mod only hides the menu row and does **not** reset Soft Skin to Off), so **always set Soft Skin Effect back to `Off` in the menu before removing this mod**.

---

## 📁 Repository Layout

```text
.
├── README.md                              # Chinese homepage (default)
├── README_EN.md                           # English homepage (this file)
├── DEPLOY_FOR_AGENT.md                    # AI Agent zero-mistake deploy/upgrade/uninstall guide
├── LICENSE                                # PolyForm Noncommercial License 1.0.0
├── NOTICE                                 # Noncommercial & mandatory attribution notice
├── THIRD_PARTY_NOTICES.md                 # Full upstream acknowledgements & licenses
├── docs/
│   ├── COLOR_OPTIMIZATION.md              # Color calibration overview, comparisons & DIY tips
│   ├── LUT_IMPORT_GUIDE.md                # .cube -> .bin packaging & SD /ZVC/ guide
│   ├── MANUAL_INSTALL.md                  # Step-by-step manual installation guide (Windows / macOS / Linux)
│   ├── UPGRADE_AND_FAQ.md                 # 4-user upgrade matrix, battery-pull swap & FAQ
│   └── assets/                            # EXIF-stripped real-camera comparison images
├── experimental/
│   └── soft_skin_menu_fw200/              # Optional community mod: Soft Skin Menu source, docs & .mod (not bundled)
└── release/
    ├── v0.3-sd-boot/                      # Recommended: v0.5.0 SD-Boot + 5 Stage-3 Plugins bundle
    │   ├── deploy_a7c_sd_boot.py          # Open-source installer, conflict guard & uninstaller
    │   ├── install_windows.bat            # Windows double-click interactive menu
    │   ├── MANUAL_INSTALL.md              # Bundled manual install guide copy
    │   ├── a7c_pack_lut_bundle.py         # Open-source .cube -> ZVLOOK01 .bin packer
    │   ├── a7c_sound_studio.html          # Offline MP3/WAV -> Sony 24 kHz SDS ADPCM .bin converter
    │   ├── MANIFEST.sha256                # Locked SHA-256 manifest for all 12 payloads
    │   ├── vendor_usb/                    # MIT USB transport layer
    │   ├── payloads/boot_shell/           # Precompiled 6-file boot shell (64,088 B)
    │   └── sd_card_files/                 # Copy to SD root (5 .mod plugins + ZVC/a7c_extra_11.bin)
    └── beta-stage1-ram/                   # Legacy pure-RAM DEBUG bundle (v0.2.2-beta) — gone after reboot
```

---

## 🙏 Acknowledgements & Legal Notice

This project stands on the shoulders of many outstanding open-source camera research projects. We gratefully acknowledge the following sources and their contributors (full snapshot commits and original licence texts: [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) and [`docs/UPSTREAM_LICENSES.md`](docs/UPSTREAM_LICENSES.md)):

**Upstream base & code**

- **[`waisiwei17/sony-a7c-open-plugin`](https://github.com/waisiwei17/sony-a7c-open-plugin)** (PolyForm NC 1.0.0, v0.5.0 snapshot `f67871d`) — **the direct base of V5.0**: SD-Boot boot chain, deployer toolchain, `mlv2` loader framework and the full engineering documentation set. V5.0 merges its 13 commits from v0.2.2-beta to v0.5.0.
- **[`ivica00/bionz-x-research`](https://github.com/ivica00/bionz-x-research)** (MIT / host-side `qemu-a7c` GPL-2.0) — SMOD v2 / `mlv2` modular loader architecture, `MenuTouchFull`, the "MODS" tab icon, and the `qemu-a7c` sandbox.
- **[`dino2048/ZV-E10-Custom-LUT`](https://github.com/dino2048/ZV-E10-Custom-LUT)** (GPL-3.0; the early MIT branch is where `zvc_fl4.ko` came from) — the `zvc_fl4` live colour pipeline protocol, live tweaking, `/ZVC/` hot import, WBI engineering docs, and the source data of the per-brand look packs.
- **[`dino2048/zv-e10-toolkit`](https://github.com/dino2048/zv-e10-toolkit)** (MIT) — the Windows Sony USB Service Mode length-framing fix (`zve10_senser.py`) and the single-threaded safe session rules.
- **[`ma1co/Sony-PMCA-RE`](https://github.com/ma1co/Sony-PMCA-RE)** (MIT) — Sony USB Service Mode and the `FileControl` low-level transport protocol.
- **[`nolan2628/ZVE10-Plugin`](https://github.com/nolan2628/ZVE10-Plugin)** (GPL-3.0) — engineering reference for Cortex-A5 `softfp` / `GLIBC` ABI gating.
- **[`PCIEARIA/A6400-Extra-Menu`](https://github.com/PCIEARIA/A6400-Extra-Menu)** (PolyForm NC 1.0.0, `Required Notice: Copyright 2026 A6400 Extra-Menu contributors.`) — early exploration of BIONZ X native menus and pure-RAM injection.
- **`a7c-focus-bracket`** (community share, MIT) — the α7C FW 2.00 field-verified in-camera focus-bracket implementation, one of V5.0's differentiators.

**Look material provenance**

- **[`bheesma/V-Log-Alchemy`](https://github.com/bheesma/V-Log-Alchemy)** (Apache-2.0) — the Hasselblad Phocus rendering path and the ARRI Classic 709 look.
- **[`Dathinel/rodaje-camaras`](https://github.com/Dathinel/rodaje-cameras)** (CC0-1.0) — ARRI LogC3 / AWG3 rendering computed from published formulas only.
- **GlassMeter by [Glass Works](https://glass-works.ai/)** (CC BY 4.0) — the look basis for part of the Kodak pack: `Film looks by Glass Works, used under CC BY 4.0`.
- [Luttie](https://luttie.app/luts/kodak-2383) / [Erlla/sony-a7m4-custom-firmware](https://github.com/Erlla/sony-a7m4-custom-firmware) / Adobe Camera Matching — fitting references only; no data copied.

> ⚠️ **Third-party material not redistributed**: official ARRI LUTs, the owner's own Lightroom Export LUT presets, and other community `.cube` files whose redistribution rights are unclear are kept on the owner card only and are **not** in this public repository. See [`release/v5.0-payload/ZVC/CREDITS.txt`](release/v5.0-payload/ZVC/CREDITS.txt).

- **Strictly Noncommercial**: Released free for personal photography & research under [`LICENSE`](LICENSE) (PolyForm Noncommercial 1.0.0) and [`NOTICE`](NOTICE). Commercial resale, paid installation, hardware/software bundling, or stripping attribution is strictly prohibited.
- **Disclaimer**: Sony / α7C / ILCE-7C are trademarks of Sony Corporation. This independent community project is not affiliated with Sony. Always verify FW `2.00` before installing.
## 💬 Bug Reports, Contact & Discussion Group

Feedback, bug reports, and color tuning discussions are welcome (please include your camera firmware version, deployment stage, and observed symptoms when reporting issues):

- **GitHub Issues (Recommended)**: [Open an Issue](https://github.com/waisiwei17/sony-a7c-open-plugin/issues)
- **Author WeChat**: `wxid_otx86wdj4kxe22` (please include `a7c` in your friend request note)
- **WeChat Discussion Group (`a7c-open-plugin`)**:

<p align="left">
  <img src="docs/assets/wechat_group_qr.jpg" width="240" alt="WeChat Discussion Group a7c-open-plugin" />
</p>

> Note: WeChat group QR codes expire after 7 days. If the QR code has expired, please add `wxid_otx86wdj4kxe22` (note `a7c`) or leave a message in GitHub Issues for an updated invite.
