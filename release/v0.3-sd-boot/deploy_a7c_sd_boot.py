#!/usr/bin/env python3
"""Standalone Fail-Closed SD-Boot Deployer & Uninstaller — Sony ILCE-7C (FW 2.00) v0.5.0.

ZERO external repository dependencies: only requires Python 3.10+, ./vendor_usb/, ./payloads/,
./sd_card_files/, and `pip install -r requirements.txt` (pyusb, libusb-package, pycryptodomex).

Safety invariants (fail-closed):
  1. Zero /usr, /system, /cert, /lens, /log, /tmp (eMMC!), or firmware partition writes.
     Boot shell writes ONLY to the strict allowlist under /setting/a7c_boot/* and /etc/ld.so.preload.
  2. Double /version.txt == 39119_05.2021111501 firmware lock before any USB shell action.
  3. Third-party persistent mod conflict guard (exit code 3): aborts before modifying anything if
     unknown lines exist in /etc/ld.so.preload or if /setting/zvc/zvc-boot.sh is present.
  4. Exact SHA-256 + byte-length verification on all 13 local payloads (6 boot + 7 SD files).
  5. Single persistent, single-threaded USB Service Mode session with FileControl readback verify.
  6. 100% reversible: SD card root empty file `A7C_OFF` bypasses plugins temporarily, or
     `--mode uninstall` cleanly removes /etc/ld.so.preload entry and /setting/a7c_boot/.

Modes:
  --mode verify-local   Offline SHA-256 + USB dependency self-check (ZERO camera contact)
  --mode prepare-sd     Copy /mods/ and /ZVC/ files to SD card directory (preserves existing /ZVC/)
  --mode check-only     Read-only camera firmware, Bluetooth /tmp_bt, and conflict check
  --mode install        Install/upgrade Stage 2.3.1 boot shell (requires --confirm-install)
  --mode update-loader  Replace ONLY /setting/a7c_boot/core.bin and /setting/a7c_boot/mlv2.req
                         of an already installed boot shell (requires --confirm-install). It adds
                         no hook and touches nothing else: not /etc/ld.so.preload, not the boot
                         shell, not the SD card. Use it to move a body from the upstream v0.5.0
                         loader to this build's flat loader. Cold boot (battery out >= 30 s) after.
  --mode update-bootd   Replace ONLY /setting/a7c_boot/a7c_bootd.elf (the boot daemon) of an
                         already installed boot shell (requires --confirm-install). The daemon
                         is what copies the card's /mods/ into the camera's /tmp_bt/mods, so a
                         body still running the upstream daemon shows every Mods row as
                         "not installed" once the flat loader is in place. Nothing else is
                         touched. Cold boot (battery out >= 30 s) after.
  --mode status         Read-only dump of boot shell status, logs, and SD partitions
  --mode uninstall      Remove /setting/a7c_boot/ and clean /etc/ld.so.preload
"""
from __future__ import annotations

import argparse
import ctypes.util
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import warnings
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
VENDOR_USB_DIR = BASE_DIR / "vendor_usb"

EXPECTED_VERSION_STR = "39119_05.2021111501"
EXPECTED_VERSION_BYTES = b"39119_05.2021111501"
EXPECTED_KERNEL_SUBSTR = "3.0.27_nl-rt106"

BOOT_DIR = "/setting/a7c_boot"
PRELOAD_PATH = "/etc/ld.so.preload"
PRELOAD_LINE = "/setting/a7c_boot/a7c_preload.so"
DISABLE_TMP = "/tmp_bt/a7c_boot_disable"

FILE_CONTROL = 0xFF01
FILE_CONTROL_READ = 2
TERMINAL_OUTPUT_LIMIT = 512 * 1024

BOOT_DEST_ALLOWLIST = frozenset(
    {
        "/setting/a7c_boot/a7c_preload.so",
        "/setting/a7c_boot/a7c_bootd.elf",
        "/setting/a7c_boot/core.bin",
        "/setting/a7c_boot/mlv2.req",
        "/setting/a7c_boot/mlv2_guard",
        "/setting/a7c_boot/zvc_fl4.ko",
        "/etc/ld.so.preload",
    }
)

FORBIDDEN_READONLY_PATTERNS = (
    re.compile(r"(?:^|[^0-9])>+"),
    re.compile(r"\b(?:rm|mv|cp|mkdir|touch|tee|dd|mount|umount|insmod|rmmod|modprobe|chmod|chown|sync|kill)\b"),
    re.compile(r"\bof="),
    re.compile(r"/dev/mem"),
    re.compile(r"/dev/stream"),
    re.compile(r"/dev/nflasha23"),
)

FORBIDDEN_BOOT_CMD_PATTERNS = (
    re.compile(r"/usr(?:/|\b)"),
    re.compile(r"/system(?:/|\b)"),
    re.compile(r"/cert(?:/|\b)"),
    re.compile(r"/lens(?:/|\b)"),
    re.compile(r"/log(?:/|\b)"),
    re.compile(r"(?<![A-Za-z0-9_])/tmp(?:/|\s|$)"),
    re.compile(r"/dev/mem"),
    re.compile(r"/dev/stream"),
    re.compile(r"nflasha"),
    re.compile(r"\b(?:mount|umount|remount|dd|rmmod|reboot|poweroff|halt)\b"),
    re.compile(r"\bof="),
    re.compile(r"qemu-flush-cpu01"),
)


class ThirdPartyConflictError(RuntimeError):
    """Raised when unknown persistent hooks from another mod are detected."""


@dataclass(frozen=True)
class BootArtifactSpec:
    rel_src: str
    camera_dest: str
    mode: str
    expected_bytes: int
    expected_sha256: str


@dataclass(frozen=True)
class SdFileSpec:
    rel_src: str
    sd_rel_dest: str
    expected_bytes: int
    expected_sha256: str


# Locked Stage 2.3.1 Boot Shell payloads (6 files, 65,248 B total)
BOOT_SHELL_ARTIFACTS: tuple[BootArtifactSpec, ...] = (
    BootArtifactSpec(
        rel_src="payloads/boot_shell/a7c_preload.so",
        camera_dest="/setting/a7c_boot/a7c_preload.so",
        mode="755",
        expected_bytes=4876,
        expected_sha256="1ec462778989084e71c918aada0051a17f05952cd0fa431599616eb0a02f1491",
    ),
    BootArtifactSpec(
        rel_src="payloads/boot_shell/a7c_bootd.elf",
        camera_dest="/setting/a7c_boot/a7c_bootd.elf",
        mode="755",
        expected_bytes=15116,
        expected_sha256="e63b470c2cc2cf09332a6dbdb421af53296daf97d714b083f832279a6af73ccb",
    ),
    BootArtifactSpec(
        rel_src="payloads/boot_shell/core.bin",
        camera_dest="/setting/a7c_boot/core.bin",
        mode="644",
        expected_bytes=14964,
        expected_sha256="95db3be726583db2713f381a9e3aef210585172eac4cbc6adca3dbb48011d741",
    ),
    BootArtifactSpec(
        rel_src="payloads/boot_shell/mlv2.req",
        camera_dest="/setting/a7c_boot/mlv2.req",
        mode="644",
        expected_bytes=1216,
        expected_sha256="eb695f15331cedb0bb83944df8ce5edb05a8b2aa5d634ef0c4bd4e29778ff83c",
    ),
    BootArtifactSpec(
        rel_src="payloads/boot_shell/mlv2_guard",
        camera_dest="/setting/a7c_boot/mlv2_guard",
        mode="755",
        expected_bytes=13412,
        expected_sha256="f31dd44b4998af4787d807fc737c4656eec2463ab20742797ddf2be9459ca5b5",
    ),
    BootArtifactSpec(
        rel_src="payloads/boot_shell/zvc_fl4.ko",
        camera_dest="/setting/a7c_boot/zvc_fl4.ko",
        mode="644",
        expected_bytes=14252,
        expected_sha256="cc8bc5de7c0db6a613d11c8b2556f6ad621f3a865814607bc5153db853649963",
    ),
)

# Locked SD card payloads (7 files, 148,076 B total; 6 .mod = 124,336 B <= 600 KiB limit)
SD_CARD_ARTIFACTS: tuple[SdFileSpec, ...] = (
    SdFileSpec(
        rel_src="sd_card_files/mods/MenuTouchFull.mod",
        sd_rel_dest="mods/MenuTouchFull.mod",
        expected_bytes=5104,
        expected_sha256="2737a87ff12e72cd8436384da0f1ed60081822b7fde71b9834fdf29b93c65e2e",
    ),
    SdFileSpec(
        rel_src="sd_card_files/mods/LookPicker.mod",
        sd_rel_dest="mods/LookPicker.mod",
        expected_bytes=63044,
        expected_sha256="98f4b4738c35ee5670efc8a13a83bb19b6dbbbaa4444913f24b1c48087ed14de",
    ),
    SdFileSpec(
        rel_src="sd_card_files/mods/AspectCrop.mod",
        sd_rel_dest="mods/AspectCrop.mod",
        expected_bytes=24336,
        expected_sha256="a03b643dd2c9d3bfaf3ad611d2a969665fa7523f4fe9a0d15aa6097b9cb1c8e7",
    ),
    SdFileSpec(
        rel_src="sd_card_files/mods/ShutterSound.mod",
        sd_rel_dest="mods/ShutterSound.mod",
        expected_bytes=13732,
        expected_sha256="80c356b1768e7ac004567eda609c6c894ac6f89983bdcedfd7159101bd02be6d",
    ),
    SdFileSpec(
        rel_src="sd_card_files/mods/ScreenCal.mod",
        sd_rel_dest="mods/ScreenCal.mod",
        expected_bytes=14056,
        expected_sha256="72f8e76f7c2dd22dd0010fc0dacf57a9e75255971ee1d2bad5a7629201fc4258",
    ),
    SdFileSpec(
        rel_src="sd_card_files/mods/FocusBracket.mod",
        sd_rel_dest="mods/FocusBracket.mod",
        expected_bytes=4064,
        expected_sha256="85bd300114b9d590b24540a4466fb4dcee16eea333b877a19396987958f18740",
    ),
    SdFileSpec(
        rel_src="sd_card_files/ZVC/a7c_extra_11.bin",
        sd_rel_dest="ZVC/a7c_extra_11.bin",
        expected_bytes=23740,
        expected_sha256="3abfd10cf09fe47ecfc692466058b2e6b3e38166d50da415aa54e7d05dcdae56",
    ),
)


def validate_boot_dest(path: str) -> str:
    if path not in BOOT_DEST_ALLOWLIST:
        raise ValueError(f"Refusing write outside strict boot allowlist: {path!r}")
    return path


def validate_readonly_command(cmd: str) -> None:
    for pat in FORBIDDEN_READONLY_PATTERNS:
        if pat.search(cmd):
            raise ValueError(f"Blocked unsafe read-only command ({pat.pattern!r}): {cmd!r}")


def validate_boot_shell_command(cmd: str) -> str:
    for pat in FORBIDDEN_BOOT_CMD_PATTERNS:
        if pat.search(cmd):
            raise ValueError(f"Blocked unsafe boot shell command ({pat.pattern!r}): {cmd!r}")
    return cmd


def _verify_file_spec(path: Path, expected_bytes: int, expected_sha256: str) -> bytes:
    if not path.is_file():
        raise FileNotFoundError(f"Missing required release file: {path}")
    data = path.read_bytes()
    if len(data) != expected_bytes:
        raise RuntimeError(f"Size mismatch for {path.name}: got {len(data)}, expected {expected_bytes}")
    digest = hashlib.sha256(data).hexdigest()
    if digest != expected_sha256:
        raise RuntimeError(
            f"SHA-256 mismatch for {path.name}: got {digest}, expected {expected_sha256}"
        )
    return data


def load_and_verify_all(
    base_dir: Path = BASE_DIR,
) -> tuple[list[tuple[BootArtifactSpec, bytes]], list[tuple[SdFileSpec, bytes]]]:
    boot_loaded: list[tuple[BootArtifactSpec, bytes]] = []
    for spec in BOOT_SHELL_ARTIFACTS:
        validate_boot_dest(spec.camera_dest)
        data = _verify_file_spec(base_dir / spec.rel_src, spec.expected_bytes, spec.expected_sha256)
        boot_loaded.append((spec, data))

    sd_loaded: list[tuple[SdFileSpec, bytes]] = []
    for spec in SD_CARD_ARTIFACTS:
        data = _verify_file_spec(base_dir / spec.rel_src, spec.expected_bytes, spec.expected_sha256)
        sd_loaded.append((spec, data))

    return boot_loaded, sd_loaded


def merge_ld_so_preload(existing_text: str | None) -> str:
    lines: list[str] = []
    if existing_text:
        for raw in existing_text.replace("\r\n", "\n").split("\n"):
            s = raw.strip()
            if s:
                if s != PRELOAD_LINE:
                    raise ThirdPartyConflictError(
                        f"Refusing to overwrite unknown /etc/ld.so.preload entry: {s!r}"
                    )
                if s not in lines:
                    lines.append(s)
    if PRELOAD_LINE not in lines:
        lines.append(PRELOAD_LINE)
    return "\n".join(lines) + "\n"


def remove_from_ld_so_preload(existing_text: str | None) -> str | None:
    if not existing_text:
        return None
    kept: list[str] = []
    for raw in existing_text.replace("\r\n", "\n").split("\n"):
        s = raw.strip()
        if s and s != PRELOAD_LINE:
            kept.append(s)
    if not kept:
        return None
    return "\n".join(kept) + "\n"


def check_third_party_conflicts(
    preload_text: str | None,
    zvc_boot_ls_output: str,
    zvc_boot_ls_rc: int,
) -> None:
    """Abort (fail-closed) if third-party persistent hooks are already installed."""
    unknown_lines: list[str] = []
    if preload_text:
        for raw in preload_text.replace("\r\n", "\n").split("\n"):
            s = raw.strip()
            if s and s != PRELOAD_LINE:
                unknown_lines.append(s)

    has_zvc_boot = False
    if zvc_boot_ls_rc == 0 or (
        "zvc-boot.sh" in zvc_boot_ls_output and "No such file" not in zvc_boot_ls_output
    ):
        has_zvc_boot = True

    if unknown_lines or has_zvc_boot:
        reasons: list[str] = []
        if unknown_lines:
            reasons.append(f"/etc/ld.so.preload contains unknown entries: {unknown_lines}")
        if has_zvc_boot:
            reasons.append("/setting/zvc/zvc-boot.sh is present on camera")
        raise ThirdPartyConflictError(
            "[CONFLICT_BLOCKED] Detected existing third-party persistent hook on this camera!\n"
            + "  Details: "
            + "; ".join(reasons)
            + "\n"
            "  For safety, this installer refuses to stack two persistent hooks together.\n"
            "  Please follow the third-party project's official uninstall guide, remove its "
            "/etc/ld.so.preload / /setting/zvc/ hooks, power-cycle with battery pull (>= 30s) "
            "to verify stock firmware, and then run this installer again."
        )


def normalize_sd_dir(raw: str) -> Path:
    """Normalize SD card root / path strings, guarding against Windows trailing-backslash quote escaping."""
    cleaned = str(raw).strip().strip("\"'").strip()
    if not cleaned:
        raise ValueError("SD card directory path is empty.")
    if len(cleaned) == 1 and cleaned.isascii() and cleaned.isalpha():
        return Path(f"{cleaned.upper()}:\\")
    if len(cleaned) == 2 and cleaned[0].isascii() and cleaned[0].isalpha() and cleaned[1] == ":":
        return Path(f"{cleaned.upper()}\\")
    return Path(cleaned)


def prepare_sd_card(sd_dir: Path | str, base_dir: Path = BASE_DIR) -> dict:
    """Copy /mods/ and /ZVC/ payloads onto an SD card root while preserving existing /ZVC/ files."""
    sd_dir = normalize_sd_dir(str(sd_dir))
    if not sd_dir.is_dir():
        raise FileNotFoundError(f"SD card root directory does not exist: {sd_dir}")

    _, sd_loaded = load_and_verify_all(base_dir)
    mods_dir = sd_dir / "mods"
    zvc_dir = sd_dir / "ZVC"
    mods_dir.mkdir(parents=True, exist_ok=True)
    zvc_dir.mkdir(parents=True, exist_ok=True)

    copied: list[dict] = []
    for spec, data in sd_loaded:
        dst = sd_dir / spec.sd_rel_dest
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(base_dir / spec.rel_src, dst)
        written = dst.read_bytes()
        if written != data or hashlib.sha256(written).hexdigest() != spec.expected_sha256:
            raise RuntimeError(f"SD copy readback mismatch for {dst}")
        copied.append(
            {
                "dest": str(dst),
                "bytes": len(written),
                "sha256": spec.expected_sha256,
            }
        )

    existing_zvc = sorted(p.name for p in zvc_dir.iterdir() if p.is_file())
    return {"sd_root": str(sd_dir), "copied": copied, "zvc_files": existing_zvc}


def configure_libusb(backend_mode: str = "auto") -> str:
    if backend_mode not in ("auto", "libusb0", "libusb1"):
        raise ValueError(f"Unsupported usb-backend: {backend_mode}")

    libusb0_candidates = [
        os.environ.get("LIBUSB0_PATH", ""),
        r"C:\Windows\System32\libusb0.dll",
        r"C:\Windows\SysWOW64\libusb0.dll",
    ]
    libusb0_path = next((c for c in libusb0_candidates if c and Path(c).is_file()), None)

    libusb1_path = os.environ.get("LIBUSB_PATH") or None
    if libusb1_path and not Path(libusb1_path).is_file():
        libusb1_path = None
    if libusb1_path is None and backend_mode in ("libusb1", "auto"):
        try:
            import libusb_package

            libusb1_path = libusb_package.find_library("libusb-1.0")
        except ImportError:
            pass

    selected = "system-default"
    chosen_lib0: str | None = None
    chosen_lib1: str | None = None

    if backend_mode == "libusb0":
        chosen_lib0 = libusb0_path
        selected = f"libusb0 ({chosen_lib0})" if chosen_lib0 else "libusb0 (system-search)"
    elif backend_mode == "libusb1":
        chosen_lib1 = libusb1_path
        selected = f"libusb1 ({chosen_lib1})" if chosen_lib1 else "libusb1 (system-search)"
    else:
        if libusb0_path:
            chosen_lib0 = libusb0_path
            selected = f"auto->libusb0 ({chosen_lib0})"
        elif libusb1_path:
            chosen_lib1 = libusb1_path
            selected = f"auto->libusb1 ({chosen_lib1})"

    if chosen_lib0 or chosen_lib1 or backend_mode in ("libusb0", "libusb1"):
        original_find = ctypes.util.find_library

        def _find_library(name: str):
            base = name.removesuffix(".dll")
            if (backend_mode == "libusb0" or (chosen_lib0 and not chosen_lib1)) and base in ("usb-1.0", "libusb-1.0"):
                return None
            if (backend_mode == "libusb1" or (chosen_lib1 and not chosen_lib0)) and base in ("usb-0.1", "libusb0"):
                return None
            if base in ("usb-0.1", "libusb0", "usb") and chosen_lib0:
                return chosen_lib0
            if base in ("usb-1.0", "libusb-1.0", "usb") and chosen_lib1:
                return chosen_lib1
            return original_find(name)

        ctypes.util.find_library = _find_library

    return selected


def format_windows_usb_diagnostics(rows: list[dict]) -> list[str]:
    """Build actionable Chinese+English troubleshooting lines from Windows Get-PnpDevice rows."""
    active_rows = [r for r in rows if str(r.get("Status") or "").strip().lower() != "unknown"]
    if not active_rows:
        return [
            "[DIAG] No active Sony camera USB device (054C:0D29 / 054C:0336) seen by Windows PnP.",
            "  Check: 1) Camera powered ON; 2) USB cable supports data transfer (not charge-only);",
            "         3) Plug directly into a PC USB port; 4) MENU -> Setup -> USB Connection = Mass Storage.",
        ]

    def _has_pid(row: dict, pid: str) -> bool:
        return pid.upper() in str(row.get("InstanceId") or "").upper()

    def _is_libusb32(row: dict) -> bool:
        return str(row.get("Class") or "").strip().lower() == "libusb-win32 devices"

    active_0336 = [r for r in active_rows if _has_pid(r, "PID_0336")]
    if active_0336:
        unready = [r for r in active_0336 if not _is_libusb32(r) or str(r.get("Status") or "").upper() != "OK"]
        if unready:
            sample = unready[0]
            cls_name = sample.get("Class") or "(NONE)"
            fname = sample.get("FriendlyName") or "Sony USB Device"
            return [
                f"[DIAG] Detected 054C:0336 (Service Mode) currently at Status={sample.get('Status')}, Class={cls_name}, Name={fname!r}.",
                "  -> DO NOT UNPLUG OR POWER OFF THE CAMERA!",
                "  -> Open Zadig (Run as Administrator) -> Options -> List All Devices -> select 'Sony USB Device' (USB ID: 054C 0336)",
                "     -> choose target driver 'libusb-win32' (NOT WinUSB) -> click Install/Replace Driver (left box becomes 'libusb0' = OK)",
                "     -> then WITHOUT unplugging, re-run [3] Read-only camera check.",
            ]
        return [
            "[DIAG] 054C:0336 is already bound to libusb-win32 (Status=OK) in Windows PnP, wait 3-5 seconds WITHOUT unplugging and re-run [3].",
        ]

    active_0d29 = [r for r in active_rows if _has_pid(r, "PID_0D29")]
    if active_0d29:
        unready = [r for r in active_0d29 if not _is_libusb32(r) or str(r.get("Status") or "").upper() != "OK"]
        if unready:
            sample = unready[0]
            cls_name = sample.get("Class") or "(NONE)"
            fname = sample.get("FriendlyName") or "USB Mass Storage Device"
            return [
                f"[DIAG] Detected 054C:0D29 (Mass Storage) currently using Class={cls_name!r}, Name={fname!r} instead of 'libusb-win32 devices'.",
                "  -> Open Zadig (Run as Administrator) -> Options -> List All Devices",
                "  -> select 'USB 大容量存储设备' / 'ILCE-7C' whose USB ID box shows 054C 0D29 (do NOT pick PS controller 054C:09CC)",
                "  -> choose target driver 'libusb-win32' (NOT WinUSB) -> click Replace Driver (left box shows 'libusb0' = success) -> re-run [3].",
            ]
        return [
            "[DIAG] 054C:0D29 is bound to libusb-win32 (Status=OK). Re-run [3] once; if 'Switching to service mode' prints, do NOT unplug while binding 054C:0336.",
        ]

    other_pids = [r for r in active_rows if _has_pid(r, "PID_0D2A") or _has_pid(r, "PID_0D2B")]
    if other_pids:
        sample = other_pids[0]
        return [
            f"[DIAG] Camera detected with non-Mass-Storage USB ID ({sample.get('InstanceId')}).",
            "  -> On the camera: MENU -> Setup -> USB Connection -> set to 'Mass Storage' (大容量存储器), NOT Auto/MTP/PC Remote.",
        ]

    return []


def diagnose_windows_sony_usb() -> list[str]:
    """Read-only Windows PnP inspection when no camera is opened via libusb."""
    if os.name != "nt":
        return []
    ps_cmd = (
        "Get-PnpDevice | Where-Object { $_.InstanceId -match 'VID_054C&(PID_0D29|PID_0336|PID_0D2A|PID_0D2B|PID_02A9)' } "
        "| Select-Object Status, Class, FriendlyName, InstanceId | ConvertTo-Json -Compress"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        raw = (proc.stdout or "").strip()
        if not raw:
            rows: list[dict] = []
        else:
            parsed = json.loads(raw)
            rows = parsed if isinstance(parsed, list) else ([parsed] if isinstance(parsed, dict) else [])
        return format_windows_usb_diagnostics(rows)
    except Exception:
        return []


def _import_usb_transport():
    if str(VENDOR_USB_DIR) not in sys.path:
        sys.path.insert(0, str(VENDOR_USB_DIR))
    warnings.filterwarnings("ignore", category=SyntaxWarning, module=r"pmca\..*")
    try:
        import usb.core  # noqa: F401
        from pmca.commands.usb import senserShellCommand
        from pmca.usb.driver.generic.libusb import MscContext, VendorSpecificContext  # noqa: F401
        import zve10_senser
    except ImportError as exc:
        raise SystemExit(
            f"[ERROR] Missing runtime dependency: {exc}\n"
            "Run: pip install -r requirements.txt"
        ) from exc
    return senserShellCommand, zve10_senser


def read_path_filecontrol(camera, path: str, sink=None):
    if path in ("nflasha23", "/dev/nflasha23"):
        raise ValueError(f"Access to excluded device {path!r} is forbidden")
    name = path.encode("ascii")
    name += b"\x00" * (4 - len(name) % 4)
    payload = struct.pack("<HH", FILE_CONTROL_READ, len(name)) + name
    return camera.dev.sendSenserPacket(FILE_CONTROL, payload, sink)


def verify_a7c_firmware_twice(camera) -> bytes:
    reads: list[bytes] = []
    for idx in range(2):
        resp, data = read_path_filecontrol(camera, "/version.txt")
        if resp not in (0, 1) or data is None:
            raise RuntimeError(f"FileControl READ /version.txt failed on pass {idx + 1}: status={resp!r}")
        if len(data) > 21:
            raise RuntimeError(f"Unexpected /version.txt length {len(data)} > 21 bytes: {data!r}")
        trimmed = bytes(data).rstrip(b"\r\n\x00")
        if trimmed != EXPECTED_VERSION_BYTES:
            raise RuntimeError(
                f"FIRMWARE LOCK MISMATCH (ABORTED): expected ILCE-7C FW 2.00 "
                f"({EXPECTED_VERSION_STR}), got {data!r}. DO NOT FORCE INSTALL!"
            )
        reads.append(trimmed)
    if reads[0] != reads[1]:
        raise RuntimeError(f"/version.txt reads differed: {reads!r}")
    return reads[0]


def _drain_terminal(dev, seconds: float = 0.7) -> bytes:
    deadline = time.monotonic() + seconds
    buf = bytearray()
    while time.monotonic() < deadline:
        chunk = dev.readTerminal()
        if chunk:
            buf.extend(chunk)
        if len(buf) > TERMINAL_OUTPUT_LIMIT:
            raise RuntimeError("Unexpected terminal output volume while draining")
    return bytes(buf)


def _exec_framed_shell(dev, tag: str, cmd: str, timeout: float) -> dict:
    nonce = f"{tag}_{time.monotonic_ns()}"
    begin_tok = f"__A7C_BEGIN_{nonce}__"
    done_tok = f"__A7C_DONE_{nonce}__"
    framed = (
        f'echo ""; echo "{begin_tok}"; {cmd}; a7c_rc=$?; '
        f'echo ""; echo "{done_tok}:$a7c_rc"\n'
    )
    dev.writeTerminal(framed.encode("ascii"))
    deadline = time.monotonic() + timeout
    raw = bytearray()
    begin_re = re.compile(rb"(?:^|\n)" + re.escape(begin_tok.encode("ascii")) + rb"\r?\n")
    done_re = re.compile(rb"(?:^|\n)" + re.escape(done_tok.encode("ascii")) + rb":(\d+)\r?(?:\n|$)")
    while time.monotonic() < deadline:
        chunk = dev.readTerminal()
        if chunk:
            raw.extend(chunk)
        if len(raw) > TERMINAL_OUTPUT_LIMIT:
            raise RuntimeError(f"Terminal output limit exceeded for {tag}")
        m_begin = begin_re.search(bytes(raw))
        if m_begin:
            m_end = done_re.search(bytes(raw), m_begin.end())
            if m_end:
                body = bytes(raw[m_begin.end() : m_end.start()]).decode("utf-8", errors="replace")
                return {
                    "tag": tag,
                    "cmd": cmd,
                    "exit_code": int(m_end.group(1)),
                    "output": body.replace("\r\n", "\n"),
                }
    raise TimeoutError(f"Timed out waiting for shell frame: {tag}")


def exec_readonly_shell(dev, tag: str, cmd: str, timeout: float = 30.0) -> dict:
    validate_readonly_command(cmd)
    return _exec_framed_shell(dev, tag, cmd, timeout)


def _run_boot_shell(dev, tag: str, cmd: str, timeout: float = 60.0) -> dict:
    validate_boot_shell_command(cmd)
    res = _exec_framed_shell(dev, tag, cmd, timeout)
    if res["exit_code"] != 0:
        raise RuntimeError(f"Command {tag} failed (rc={res['exit_code']}): {res['output']}")
    return res


def _upload_and_verify_boot_file(camera, dest: str, data: bytes) -> dict:
    validate_boot_dest(dest)
    camera.writeFile(dest, data)
    resp, readback = read_path_filecontrol(camera, dest)
    if resp not in (0, 1) or readback is None:
        raise RuntimeError(f"FileControl READ verify failed for {dest}: status={resp!r}")
    rb = bytes(readback)
    if rb != data:
        raise RuntimeError(
            f"Readback mismatch for {dest}: sent {len(data)} B ({hashlib.sha256(data).hexdigest()[:16]}), "
            f"got {len(rb)} B ({hashlib.sha256(rb).hexdigest()[:16]})"
        )
    return {
        "dest": dest,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "readback_ok": True,
    }


def _collect_readonly_status(camera) -> dict:
    preload_st, preload_raw = read_path_filecontrol(camera, PRELOAD_PATH)
    preload_txt = (
        bytes(preload_raw).decode("utf-8", errors="replace")
        if preload_st in (0, 1) and preload_raw is not None
        else None
    )
    return {
        "ld_so_preload_fc": {"status": preload_st, "text": preload_txt},
        "boot_dir_ls": exec_readonly_shell(camera.dev, "boot_dir_ls", "ls -la /setting/a7c_boot 2>&1"),
        "boot_log": exec_readonly_shell(camera.dev, "boot_log", "busybox cat /tmp_bt/mlv2/a7c_boot.log 2>&1"),
        "mod_log": exec_readonly_shell(camera.dev, "mod_log", "busybox cat /tmp_bt/mods/mod_loader.log 2>&1"),
        "ssboot_state": exec_readonly_shell(camera.dev, "ssboot_state", "busybox cat /proc/ssboot/state 2>&1"),
        "partitions": exec_readonly_shell(camera.dev, "partitions", "busybox cat /proc/partitions 2>&1"),
    }


def run_session(
    *,
    mode: str,
    usb_backend: str,
    sd_dir: str,
    confirm_install: bool,
    out_log: Path | None,
) -> int:
    boot_loaded, sd_loaded = load_and_verify_all()
    boot_total = sum(len(d) for _, d in boot_loaded)
    sd_total = sum(len(d) for _, d in sd_loaded)
    print(
        f"[a7c-sd-boot] Local manifest PASS: {len(boot_loaded)} boot files ({boot_total} B) "
        f"+ {len(sd_loaded)} SD files ({sd_total} B)",
        flush=True,
    )

    if mode == "prepare-sd":
        try:
            target_sd = normalize_sd_dir(sd_dir)
        except ValueError:
            print("[ERROR] --sd-dir is required for --mode prepare-sd (e.g. --sd-dir F:\\)", file=sys.stderr)
            return 1
        res = prepare_sd_card(target_sd)
        print(f"[PASS] SD card prepared at {res['sd_root']}:", flush=True)
        for item in res["copied"]:
            print(f"  {item['dest']} ({item['bytes']} B, sha256={item['sha256'][:16]}...)", flush=True)
        print(f"  Existing /ZVC/ files preserved: {res['zvc_files']}", flush=True)
        return 0

    senserShellCommand, zve10_senser = _import_usb_transport()
    backend_info = configure_libusb(usb_backend)
    print(f"[a7c-sd-boot] Mode={mode} USB backend={backend_info}", flush=True)

    if mode == "verify-local":
        print("[PASS] Offline payload SHA-256 + Python USB transport check succeeded (no camera touched).", flush=True)
        return 0

    if mode in ("install", "update-loader", "update-bootd") and not confirm_install:
        what = {
            "install": "/setting/a7c_boot/ and /etc/ld.so.preload",
            "update-loader": "/setting/a7c_boot/core.bin and /setting/a7c_boot/mlv2.req",
            "update-bootd": "/setting/a7c_boot/a7c_bootd.elf",
        }[mode]
        print(
            f"[ERROR] --mode {mode} modifies {what}.\n"
            "Pass --confirm-install after reviewing the steps and backing up your camera.",
            file=sys.stderr,
        )
        return 1

    record: dict = {
        "mode": mode,
        "usb_backend": backend_info,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "uploads": [],
    }
    session_entered = False
    conflict_err: ThirdPartyConflictError | None = None

    def _on_camera(camera):
        nonlocal session_entered, conflict_err
        session_entered = True
        try:
            camera.dev.driver.backend.dev.default_timeout = 90000
        except AttributeError:
            pass

        ver = verify_a7c_firmware_twice(camera)
        record["version_txt"] = ver.decode("ascii")
        print(f"[a7c-sd-boot] /version.txt verified twice == {record['version_txt']}", flush=True)

        enabled = False
        try:
            camera.setTerminalEnable(True)
            enabled = True
            time.sleep(0.8)
            _drain_terminal(camera.dev, 0.7)

            kver = exec_readonly_shell(camera.dev, "proc_version", "busybox cat /proc/version")
            mounts = exec_readonly_shell(camera.dev, "proc_mounts", "busybox cat /proc/mounts")
            zvc_ls = exec_readonly_shell(camera.dev, "zvc_boot_ls", "ls -la /setting/zvc/zvc-boot.sh 2>&1")
            preload_st, preload_raw = read_path_filecontrol(camera, PRELOAD_PATH)
            preload_txt = (
                bytes(preload_raw).decode("utf-8", errors="replace")
                if preload_st in (0, 1) and preload_raw is not None
                else None
            )
            record["preflight"] = {
                "proc_version": kver,
                "proc_mounts": mounts,
                "zvc_boot_ls": zvc_ls,
                "ld_so_preload": {"status": preload_st, "text": preload_txt},
            }

            if EXPECTED_KERNEL_SUBSTR not in kver["output"]:
                raise RuntimeError(f"Kernel mismatch: {kver['output']!r}")

            if mode in ("check-only", "install"):
                if not re.search(r"\s/tmp_bt\s+tmpfs\s+rw[, ]", mounts["output"]):
                    raise RuntimeError(
                        "[ACTION_NEEDED] /tmp_bt is NOT mounted as rw tmpfs!\n"
                        "Please enable Bluetooth on the camera (MENU -> Network -> Bluetooth Settings -> "
                        "Bluetooth Function = ON, Airplane Mode = OFF), wait a few seconds, and retry."
                    )
                try:
                    check_third_party_conflicts(preload_txt, zvc_ls["output"], zvc_ls["exit_code"])
                except ThirdPartyConflictError as exc:
                    conflict_err = exc
                    record["conflict_detected"] = str(exc)
                    return

            if mode == "check-only":
                parts = exec_readonly_shell(camera.dev, "partitions", "busybox cat /proc/partitions 2>&1")
                record["partitions"] = parts
                print("[a7c-sd-boot] Preflight PASS: ILCE-7C FW 2.00, Bluetooth /tmp_bt ready, zero third-party conflict.", flush=True)
                return

            if mode == "status":
                record["status"] = _collect_readonly_status(camera)
                print(json.dumps(record["status"], indent=2, ensure_ascii=False))
                return

            if mode == "update-loader":
                # Narrow, fail-closed loader upgrade. It replaces ONLY the two files whose
                # bytes differ between the upstream v0.5.0 release and this build, so every
                # body renders the same flat Mods page. It adds no hook and touches nothing
                # else: not /etc/ld.so.preload, not the boot shell, not the SD card.
                ls = exec_readonly_shell(
                    camera.dev, "boot_dir_ls_update", "ls -la /setting/a7c_boot 2>&1"
                )
                if "a7c_preload.so" not in ls["output"]:
                    raise RuntimeError(
                        "[ACTION_NEEDED] /setting/a7c_boot/ holds no boot shell "
                        "(a7c_preload.so not found). Run --mode install --confirm-install "
                        "first. Nothing was changed."
                    )
                want_guard = next(
                    s.expected_sha256
                    for s, _ in boot_loaded
                    if s.camera_dest == "/setting/a7c_boot/mlv2_guard"
                )
                gst, graw = read_path_filecontrol(camera, "/setting/a7c_boot/mlv2_guard")
                guard_sha = (
                    hashlib.sha256(bytes(graw)).hexdigest()
                    if gst in (0, 1) and graw is not None
                    else None
                )
                record["guard_check"] = {
                    "status": gst,
                    "sha256": guard_sha,
                    "expected": want_guard,
                }
                if guard_sha != want_guard:
                    raise RuntimeError(
                        "The on-camera /setting/a7c_boot/mlv2_guard is not the one this build "
                        f"ships ({guard_sha} != {want_guard}). Run a full --mode install "
                        "instead; nothing was changed."
                    )
                for spec, data in boot_loaded:
                    if spec.camera_dest not in (
                        "/setting/a7c_boot/core.bin",
                        "/setting/a7c_boot/mlv2.req",
                    ):
                        continue
                    print(
                        f"[a7c-sd-boot] Uploading {spec.camera_dest} ({len(data)} B) "
                        "+ readback verify...",
                        flush=True,
                    )
                    info = _upload_and_verify_boot_file(camera, spec.camera_dest, data)
                    _run_boot_shell(
                        camera.dev,
                        "chmod_loader",
                        f"busybox chmod {spec.mode} {spec.camera_dest}",
                    )
                    record["uploads"].append(info)
                _run_boot_shell(camera.dev, "sync_loader", "busybox sync")
                print(
                    "[a7c-sd-boot] Loader updated. Now pull the battery for >= 30 s and cold boot:\n"
                    "  the boot shell installs the shim from the new mlv2.req and loads the new core.bin.",
                    flush=True,
                )
                record["status_after"] = _collect_readonly_status(camera)
                return

            if mode == "update-bootd":
                # Narrow, fail-closed boot daemon swap. The daemon is the part that
                # copies the card's /mods/ into the camera's /tmp_bt/mods, so a body
                # that still runs the upstream daemon keeps every Mods row on
                # "not installed" once the flat loader is in place. Only
                # /setting/a7c_boot/a7c_bootd.elf is written.
                ls = exec_readonly_shell(
                    camera.dev, "boot_dir_ls_bootd", "ls -la /setting/a7c_boot 2>&1"
                )
                if "a7c_preload.so" not in ls["output"]:
                    raise RuntimeError(
                        "[ACTION_NEEDED] /setting/a7c_boot/ holds no boot shell "
                        "(a7c_preload.so not found). Run --mode install --confirm-install "
                        "first. Nothing was changed."
                    )
                want_guard = next(
                    s.expected_sha256
                    for s, _ in boot_loaded
                    if s.camera_dest == "/setting/a7c_boot/mlv2_guard"
                )
                gst, graw = read_path_filecontrol(camera, "/setting/a7c_boot/mlv2_guard")
                guard_sha = (
                    hashlib.sha256(bytes(graw)).hexdigest()
                    if gst in (0, 1) and graw is not None
                    else None
                )
                record["guard_check"] = {
                    "status": gst,
                    "sha256": guard_sha,
                    "expected": want_guard,
                }
                if guard_sha != want_guard:
                    raise RuntimeError(
                        "The on-camera /setting/a7c_boot/mlv2_guard is not the one this build "
                        f"ships ({guard_sha} != {want_guard}). Run a full --mode install "
                        "instead; nothing was changed."
                    )
                for spec, data in boot_loaded:
                    if spec.camera_dest != "/setting/a7c_boot/a7c_bootd.elf":
                        continue
                    print(
                        f"[a7c-sd-boot] Uploading {spec.camera_dest} ({len(data)} B) "
                        "+ readback verify...",
                        flush=True,
                    )
                    info = _upload_and_verify_boot_file(camera, spec.camera_dest, data)
                    _run_boot_shell(
                        camera.dev,
                        "chmod_bootd",
                        f"busybox chmod {spec.mode} {spec.camera_dest}",
                    )
                    record["uploads"].append(info)
                _run_boot_shell(camera.dev, "sync_bootd", "busybox sync")
                print(
                    "[a7c-sd-boot] Boot daemon updated. Now pull the battery for >= 30 s and cold boot:\n"
                    "  the new daemon stages the card's /mods/ into /tmp_bt/mods, so the Mods page",
                    "  lists the modules instead of showing \"not installed\" on every row.",
                    flush=True,
                )
                record["status_after"] = _collect_readonly_status(camera)
                return

            if mode == "install":
                print(f"[a7c-sd-boot] Creating {BOOT_DIR}...", flush=True)
                _run_boot_shell(camera.dev, "mkdir_boot", f"busybox mkdir -p {BOOT_DIR}")
                for spec, data in boot_loaded:
                    print(f"[a7c-sd-boot] Uploading {spec.camera_dest} ({len(data)} B) + readback verify...", flush=True)
                    info = _upload_and_verify_boot_file(camera, spec.camera_dest, data)
                    _run_boot_shell(camera.dev, "chmod_art", f"busybox chmod {spec.mode} {spec.camera_dest}")
                    record["uploads"].append(info)

                merged = merge_ld_so_preload(preload_txt).encode("utf-8")
                print(f"[a7c-sd-boot] Uploading {PRELOAD_PATH} ({len(merged)} B) + readback verify...", flush=True)
                preload_info = _upload_and_verify_boot_file(camera, PRELOAD_PATH, merged)
                _run_boot_shell(camera.dev, "chmod_preload", f"busybox chmod 644 {PRELOAD_PATH}")
                _run_boot_shell(camera.dev, "sync_install", "busybox sync")
                record["uploads"].append(preload_info)
                record["status_after"] = _collect_readonly_status(camera)
                return

            if mode == "uninstall":
                cleaned = remove_from_ld_so_preload(preload_txt)
                if cleaned is None:
                    print(f"[a7c-sd-boot] Removing {PRELOAD_PATH}...", flush=True)
                    _run_boot_shell(camera.dev, "rm_preload", f"busybox rm -f {PRELOAD_PATH}")
                else:
                    info = _upload_and_verify_boot_file(camera, PRELOAD_PATH, cleaned.encode("utf-8"))
                    _run_boot_shell(camera.dev, "chmod_preload", f"busybox chmod 644 {PRELOAD_PATH}")
                    record["uploads"].append(info)
                print(f"[a7c-sd-boot] Removing {BOOT_DIR} and {DISABLE_TMP}...", flush=True)
                _run_boot_shell(camera.dev, "rm_boot_dir", f"busybox rm -rf {BOOT_DIR} {DISABLE_TMP}")
                _run_boot_shell(camera.dev, "sync_uninstall", "busybox sync")
                status_after = _collect_readonly_status(camera)
                record["status_after"] = status_after
                ptxt = status_after["ld_so_preload_fc"].get("text") or ""
                if PRELOAD_LINE in ptxt:
                    raise RuntimeError(f"{PRELOAD_LINE} still present after uninstall!")
                boot_ls = status_after["boot_dir_ls"].get("output", "")
                if "a7c_bootd.elf" in boot_ls or "a7c_preload.so" in boot_ls:
                    raise RuntimeError(f"{BOOT_DIR} still contains boot files after uninstall: {boot_ls}")
                return
        finally:
            if enabled:
                try:
                    camera.setTerminalEnable(False)
                except Exception:
                    pass

    if os.name == "nt":
        zve10_senser.install("length")
    senserShellCommand(driverName="libusb", complete=_on_camera)
    if not session_entered:
        time.sleep(3.0)
        senserShellCommand(driverName="libusb", complete=_on_camera)

    if out_log is not None:
        out_log.parent.mkdir(parents=True, exist_ok=True)
        out_log.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if conflict_err is not None:
        print(str(conflict_err), file=sys.stderr)
        return 3

    if not session_entered:
        print(
            "[ACTION_NEEDED] No Sony camera found in Mass Storage (054C:0D29) or Service Mode (054C:0336).\n"
            "On Windows, ensure Zadig bound libusb-win32 on BOTH 054C:0D29 and 054C:0336, and connect "
            "a powered-on ILCE-7C (FW 2.00) in USB Mass Storage mode.",
            file=sys.stderr,
        )
        for diag_line in diagnose_windows_sony_usb():
            print(diag_line, file=sys.stderr)
        return 2

    print(f"[PASS] {mode} complete.", flush=True)
    if out_log is not None:
        print(f"[a7c-sd-boot] Audit log saved to: {out_log}", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Sony ILCE-7C (FW 2.00) SD-Boot Standalone Deployer & Uninstaller (v0.5.0)"
    )
    ap.add_argument(
        "--mode",
        choices=(
            "verify-local",
            "prepare-sd",
            "check-only",
            "install",
            "update-loader",
            "update-bootd",
            "status",
            "uninstall",
        ),
        default="verify-local",
    )
    ap.add_argument("--sd-dir", default="", help="Target SD card root path for --mode prepare-sd (e.g. F:\\)")
    ap.add_argument(
        "--confirm-install",
        action="store_true",
        help="Required confirmation flag for --mode install, --mode update-loader and --mode update-bootd",
    )
    ap.add_argument(
        "--usb-backend",
        choices=("auto", "libusb0", "libusb1"),
        default="auto",
        help="USB backend (default: auto)",
    )
    ap.add_argument("--log", default="", help="Optional path to save JSON audit log")
    args = ap.parse_args(argv)

    log_path: Path | None = None
    if args.mode not in ("verify-local", "prepare-sd"):
        log_path = (
            Path(args.log)
            if args.log
            else (BASE_DIR / "sd_boot_logs" / f"a7c-sd-boot-{args.mode}-{time.strftime('%Y%m%d-%H%M%S')}.json")
        )

    return run_session(
        mode=args.mode,
        usb_backend=args.usb_backend,
        sd_dir=args.sd_dir,
        confirm_install=args.confirm_install,
        out_log=log_path,
    )


if __name__ == "__main__":
    raise SystemExit(main())
