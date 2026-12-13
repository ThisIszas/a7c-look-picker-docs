# Soft Skin Menu for α7C FW 2.00

Optional community experimental mod contributed by `@reproducepark` (PR #5) for
the original α7C (`ILCE-7C`) with stock firmware `2.00` and this project's SD
boot loader. It exposes Sony's existing **Soft Skin Effect** setting at Camera
Settings 1 → Shooting Assist (14/14). The mod changes only the in-memory menu
page child count from 3 to 4; it does not implement a new image processor or
write the camera firmware.

> **Optional download (not bundled by default):** `SoftSkinMenu.mod` is **not**
> included in the default `sd-boot.zip` or `new-mods-only.zip` bundles. Download
> the standalone **`a7c-open-plugin-v0.4.0-optional-soft-skin.zip`** from the
> [Releases](https://github.com/waisiwei17/sony-a7c-open-plugin/releases) page
> (or copy [`SoftSkinMenu.mod`](SoftSkinMenu.mod) directly from this folder) if
> you want to try it.

## Observed behavior and limits

- **Still photos:** On a physical Korean-language α7C FW 2.00, the contributor
  opened the new item and observed a difference between JPEGs captured with Soft
  Skin Off and High. This is a user-reported camera check; paired sample images
  are not included here.
- **Live view and movies:** The contributor did not see the effect in live view,
  including the movie preview. Recorded movie frames have not been compared in
  a controlled test. Do not expect this mod to add a live-view or movie effect.
- **Scope:** Only the FW 2.00 `viewUnified2.so` with SHA-256
  `1e524d4e97e6f0a1fc45e45dbbabec2f5d1a84d59d27e2d22e76f5fad73e2abe` and
  standard still-shooting mode menu trees (e.g., `P/A/S/M`) were analyzed and
  tested. FW 2.03 addresses are different.

## Install and revert

With the camera **off**, copy [`SoftSkinMenu.mod`](SoftSkinMenu.mod) to
`SD:/mods/` alongside the existing mods. Safely eject the card, insert it in
the camera, then remove the battery for at least 30 seconds before powering on.
No USB service-mode or boot-shell reinstall is needed on a camera that already
has this project's FW 2.00 SD boot loader.

1. Open `Mods` (tab 7) and enable `Soft Skin Menu`.
2. **Important:** Press **`MENU` to exit back to Live View, then press `MENU`
   again to reopen** before navigating to Camera Settings 1 → Shooting Assist
   (page 14/14). Sony initializes the 4th item's menu slot index (`SRNum`) and
   sub-tree when `MENU` opens; without reopening `MENU`, row 4 appears blank
   until the next menu open.

> [!WARNING]
> **Persistent Camera Settings (`/setting/Backup.bin`) Notice / 机身设置持久化提醒**
>
> Selecting Low, Mid, or High writes Soft Skin Effect into Sony's persistent
> camera settings (`Backup.bin`). Turning `Soft Skin Menu` **OFF** or removing
> `SoftSkinMenu.mod` only hides the menu item — it does **not** reset Soft Skin
> back to **Off**.
>
> **Always set Sony's Soft Skin Effect back to `Off` in the menu before
> disabling or removing this mod**, otherwise you will lose menu access to turn
> it off in standard still-shooting modes until you reinstall the mod or reset
> camera settings.

The SD boot loader's normal bypass (`A7C_OFF`) and uninstall options are
described in the [main guide](../../README_EN.md).

## Implementation and offline check

The page constructor at `viewUnified2.so+0x2f180c` sets the count to 3. The
page node at `+0xd13740` already points to a four-entry child table at
`+0xb9523c`; the fourth entry resolves to `cmnViewSettingNodeRootSoftSkin`.
The mod verifies the constructor instruction, the live child-table pointer,
and all four children before changing the count. Its OFF handler restores 3
only when the same guards still pass.

Build from a checkout containing the
[`SMOD v2` packer](https://github.com/AlphaPrism-dev/prism-research) with Clang,
LLD, Python 3, and pyelftools:

```bash
PRISM_ROOT=/path/to/prism-research bash experimental/soft_skin_menu_fw200/build.sh
python3 experimental/soft_skin_menu_fw200/test_mod.py  # requires Unicorn
```

The offline check executes the packed ARM ON/OFF code at two relocated library
bases. It verifies `3 → 4 → 3`, repeated calls, and fail-closed behavior when
the constructor instruction, child pointer, or original count differs. The
included 288-byte mod has SHA-256
`cb01b0365fe550f776161b5c57c140f173916a4b2cb8d975db6436a92ca48931`.
That hash matched a readback from the contributor's SD card before the physical
test.

## Attribution & License

- Community contribution by `@reproducepark` (PR #5).
- Distributed under this repository's **PolyForm Noncommercial License 1.0.0**
  ([`LICENSE`](../../LICENSE) and [`NOTICE`](../../NOTICE)): strictly
  noncommercial, mandatory attribution required.
