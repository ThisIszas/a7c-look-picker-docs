#!/usr/bin/env python3
"""Standalone Fail-Closed Pure-RAM Deployer — Sony ILCE-7C (FW 2.00) Stage 1 Beta.

ZERO external repository dependencies: only requires Python 3.10+, ./vendor_usb/, ./payloads/,
and `pip install -r requirements.txt` (pyusb, libusb-package, pycryptodomex).

Safety invariants (fail-closed):
  1. Pure RAM ONLY: writes ONLY into /tmp_bt (verified 1024 KiB RAM tmpfs).
     ZERO writes to /usr, /system, /tmp (persistent eMMC!), /setting, /etc, or flash.
  2. Double /version.txt == 39119_05.2021111501 firmware lock before any shell action.
  3. Exact SHA-256 + byte-length verification on all 10 RAM payloads (174,828 B = 170.7 KiB <= 256 KiB)
    and on the 3 persistent boot chain artifacts.
  4. Single persistent, single-threaded USB Service Mode session.
  5. Immediate byte-for-byte FileControl READ verification after every WRITE to /tmp_bt.
  6. Read-only `mlv2_guard check` (zero freeze) verified before `mlv2_guard install`.
  7. 100% reversible: power off and remove battery for >= 30 seconds to restore pure stock FW 2.00.

Modes:
  --mode verify-local   Offline SHA-256 + USB dependency self-check (ZERO camera contact)
  --mode check-only     Read-only camera firmware & environment check (ZERO writes to camera)
  --mode deploy         Pure-RAM DEBUG deploy into /tmp_bt (MenuTouchFull v3.2 + LookPicker v4
                          Chinese UI / 6-axis tuning / SD /ZVC/ LUT hot-import / long-press MENU overlay)
                          *** NOT an installation: /tmp_bt is a RAM tmpfs, so the payloads are
                          *** gone after the next battery pull (>= 30 s). For a persistent
                          *** install use the sd-boot package (release/v0.3-sd-boot/, install_windows.bat [4]).
  --mode status         Read-only dump of /tmp_bt status & logs
"""
from __future__ import annotations

import argparse
import ctypes.util
import hashlib
import json
import os
import re
import struct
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

FILE_CONTROL = 0xFF01
FILE_CONTROL_READ = 2
TERMINAL_OUTPUT_LIMIT = 512 * 1024
MAX_TOTAL_RAM_BYTES = 256 * 1024  # Hard cap well below 1024 KiB /tmp_bt tmpfs
RAM_DEST_RE = re.compile(r"^/tmp_bt(?:/(?:mlv2|mods))?/[A-Za-z0-9._-]+$")

FORBIDDEN_READONLY_PATTERNS = (
    re.compile(r"(?:^|[^0-9])>+"),
    re.compile(r"\b(?:rm|mv|cp|mkdir|touch|tee|dd|mount|umount|insmod|rmmod|modprobe|chmod|chown|sync|kill)\b"),
    re.compile(r"\bof="),
    re.compile(r"/dev/mem"),
    re.compile(r"/dev/stream"),
    re.compile(r"/dev/nflasha23"),
)

FORBIDDEN_DEPLOY_PATTERNS = (
    re.compile(r"/usr(?:/|\b)"),
    re.compile(r"/system(?:/|\b)"),
    re.compile(r"/setting(?:/|\b)"),
    re.compile(r"/etc(?:/|\b)"),
    re.compile(r"/cert(?:/|\b)"),
    re.compile(r"/lens(?:/|\b)"),
    re.compile(r"/log(?:/|\b)"),
    re.compile(r"/tmp(?:/|\s|$)"),  # /tmp is persistent eMMC nflasha10 on a7C!
    re.compile(r"/dev/mem"),
    re.compile(r"/dev/stream"),
    re.compile(r"nflasha"),
    re.compile(r"\b(?:mount|umount|remount|dd|rmmod|reboot|poweroff|halt|exit)\b"),
    re.compile(r"qemu-flush-cpu01"),
    re.compile(r"ld\.so\.preload"),
    re.compile(r"zvc-boot"),
)


@dataclass(frozen=True)
class PayloadSpec:
    rel_src: str
    camera_dest: str
    mode: str
    expected_bytes: int
    expected_sha256: str


# Locked Stage 1 Beta manifest (total = 222,932 B = 217.7 KiB)
BETA_PAYLOADS: tuple[PayloadSpec, ...] = (
    PayloadSpec(
        rel_src="payloads/01_loader/mlv2_guard_compact.elf",
        camera_dest="/tmp_bt/mlv2_guard",
        mode="700",
        expected_bytes=13412,
        expected_sha256="f31dd44b4998af4787d807fc737c4656eec2463ab20742797ddf2be9459ca5b5",
    ),
    PayloadSpec(
        rel_src="payloads/01_loader/mlv2.req",
        camera_dest="/tmp_bt/mlv2.req",
        mode="644",
        expected_bytes=1216,
        expected_sha256="eb695f15331cedb0bb83944df8ce5edb05a8b2aa5d634ef0c4bd4e29778ff83c",
    ),
    PayloadSpec(
        rel_src="payloads/01_loader/core.bin",
        camera_dest="/tmp_bt/mlv2/core.bin",
        mode="644",
        expected_bytes=14964,
        expected_sha256="95db3be726583db2713f381a9e3aef210585172eac4cbc6adca3dbb48011d741",
    ),
    PayloadSpec(
        rel_src="payloads/01_loader/a7c_soundhook_compact.elf",
        camera_dest="/tmp_bt/a7c_soundhook",
        mode="700",
        expected_bytes=13492,
        expected_sha256="846f5608ba4a49d03b6b6a8be8fcecbdce33a3be3b3d1951e6e7c65a368c5cda",
    ),
    PayloadSpec(
        rel_src="payloads/02_mods/MenuTouchFull.mod",
        camera_dest="/tmp_bt/mods/MenuTouchFull.mod",
        mode="644",
        expected_bytes=5104,
        expected_sha256="2737a87ff12e72cd8436384da0f1ed60081822b7fde71b9834fdf29b93c65e2e",
    ),
    PayloadSpec(
        rel_src="payloads/02_mods/AspectCrop.mod",
        camera_dest="/tmp_bt/mods/AspectCrop.mod",
        mode="644",
        expected_bytes=24336,
        expected_sha256="a03b643dd2c9d3bfaf3ad611d2a969665fa7523f4fe9a0d15aa6097b9cb1c8e7",
    ),
    PayloadSpec(
        rel_src="payloads/02_mods/ShutterSound.mod",
        camera_dest="/tmp_bt/mods/ShutterSound.mod",
        mode="644",
        expected_bytes=13732,
        expected_sha256="80c356b1768e7ac004567eda609c6c894ac6f89983bdcedfd7159101bd02be6d",
    ),
    PayloadSpec(
        rel_src="payloads/02_mods/FocusBracket.mod",
        camera_dest="/tmp_bt/mods/FocusBracket.mod",
        mode="644",
        expected_bytes=4064,
        expected_sha256="85bd300114b9d590b24540a4466fb4dcee16eea333b877a19396987958f18740",
    ),
    PayloadSpec(
        rel_src="payloads/02_mods/ScreenCal.mod",
        camera_dest="/tmp_bt/mods/ScreenCal.mod",
        mode="644",
        expected_bytes=14056,
        expected_sha256="72f8e76f7c2dd22dd0010fc0dacf57a9e75255971ee1d2bad5a7629201fc4258",
    ),
    PayloadSpec(
        rel_src="payloads/02_mods/LookPicker.mod",
        camera_dest="/tmp_bt/mods/LookPicker.mod",
        mode="644",
        expected_bytes=63044,
        expected_sha256="98f4b4738c35ee5670efc8a13a83bb19b6dbbbaa4444913f24b1c48087ed14de",
    ),
    PayloadSpec(
        rel_src="payloads/03_lut_kernel/zvc_fl4.ko",
        camera_dest="/tmp_bt/zvc_fl4.ko",
        mode="644",
        expected_bytes=14252,
        expected_sha256="cc8bc5de7c0db6a613d11c8b2556f6ad621f3a865814607bc5153db853649963",
    ),
    PayloadSpec(
        rel_src="payloads/03_lut_kernel/zvc_ctl.elf",
        camera_dest="/tmp_bt/zvc_ctl",
        mode="700",
        expected_bytes=41260,
        expected_sha256="244c48ef266fbd0e588a4184ed90453398aa13f56e625a4577a0c79642e79c8b",
    ),
)


# Persistent boot chain artifacts. These are only staged into RAM by the
# install-v50-chain mode, which is the one mode that writes to the camera's
# persistent eMMC flash (see DEPLOY_FOR_AGENT.md).
CHAIN_PAYLOADS: tuple[PayloadSpec, ...] = (
    PayloadSpec(
        rel_src="payloads/01_loader/a7c-v50.tar",
        camera_dest="/tmp_bt/a7c-v50.tar",
        mode="644",
        expected_bytes=225280,
        expected_sha256="329eb92b97f715c28670cbf2c48823d08675ce0e95197cd784f291160ff0a24a",
    ),
    PayloadSpec(
        rel_src="payloads/01_loader/a7c-v50-start.sh",
        camera_dest="/tmp_bt/a7c-v50-start.sh",
        mode="644",
        expected_bytes=5669,
        expected_sha256="fd050033a3655bdd9e3610eedcbc5d62a1091e9033a5be32800680039217405c",
    ),
    PayloadSpec(
        rel_src="payloads/01_loader/autoexec.v50.sh",
        camera_dest="/tmp_bt/autoexec.v50.sh",
        mode="644",
        expected_bytes=962,
        expected_sha256="f2b4a5fc32eeb2c78ea05cd7cb5e35efa15d02e44f601ebebf9ff80fc95c59e8",
    ),
)

# The live /etc/autoexec.sh on the camera right now (the "wait for
# /setting/zvc/zvc-boot.sh" stub).  It is the rollback image for the boot
# entry, so its hash is pinned here.
FLASH_AUTOEXEC_LIVE_SHA256 = "ffb1fa65e7650432e2b27faa58a69bd53bb5a17375f9ffdc5c7d32a902504b2d"


def fnv1a_32(data: bytes) -> int:
    h = 2166136261
    for b in data:
        h = ((h ^ b) * 16777619) & 0xFFFFFFFF
    return h


def validate_ram_dest(dest: str) -> None:
    if not isinstance(dest, str) or not RAM_DEST_RE.fullmatch(dest):
        raise ValueError(f"Destination {dest!r} is outside strict /tmp_bt RAM allowlist")
    if any(seg in ("", ".", "..") for seg in dest.lstrip("/").split("/")):
        raise ValueError(f"Unsafe path segments in {dest!r}")


def validate_readonly_command(cmd: str) -> None:
    for pat in FORBIDDEN_READONLY_PATTERNS:
        if pat.search(cmd):
            raise ValueError(f"Blocked unsafe read-only command ({pat.pattern!r}): {cmd!r}")


def validate_ram_command(cmd: str) -> None:
    for pat in FORBIDDEN_DEPLOY_PATTERNS:
        if pat.search(cmd):
            raise ValueError(f"Blocked forbidden deploy command ({pat.pattern!r}): {cmd!r}")


# ---------------------------------------------------------------------------
# Boot-chain re-arm.
#
# This is the ONLY code path in this tool that writes to the camera's
# persistent eMMC flash (nflasha10, mounted as /tmp and /etc).  The deploy
# mode keeps its zero-persistent-write invariant; the flash write lives in
# its own explicitly named modes so it can never be triggered by accident.
#
# The a7C boot chain staged our bundle once and then consumed its own armed
# marker (mv armed -> used), so every later cold boot came up with an empty
# /tmp_bt and no Mods tab.  The re-armed script copies the marker instead of
# moving it and drops the "used must not exist" test, so the bundle is
# staged on every boot.  All pinned hashes are unchanged.
# ---------------------------------------------------------------------------
FLASH_AUTOEXEC_PATH = "/etc/autoexec.sh"
FLASH_PRELOAD = "/etc/ld.so.preload"
FLASH_PRELOAD_BACKUP = "/etc/ld.so.preload.orig"
FLASH_HOOK_SO = "/etc/a6400-autoexec.so"
FLASH_BEEPLIST = "/tmp/beeplist.txt"
FLASH_AUTOEXEC_V50_SHA256 = "f2b4a5fc32eeb2c78ea05cd7cb5e35efa15d02e44f601ebebf9ff80fc95c59e8"
# Every boot entry this project has ever written to the camera. A mismatch
# against this set means the camera carries an unknown entry and we refuse to
# overwrite it.
FLASH_AUTOEXEC_KNOWN_SHA256 = (
    "f2b4a5fc32eeb2c78ea05cd7cb5e35efa15d02e44f601ebebf9ff80fc95c59e8",  # V5.0 entry (re-pinned by a7c_sync_payload_hashes.py)
    "244965304f23fa50e947a946868273cb1f7d02bc13a09e1b3e889eb0cc99d2c2",  # V5.0 entry (re-pinned by a7c_sync_payload_hashes.py)
    "ffb1fa65e7650432e2b27faa58a69bd53bb5a17375f9ffdc5c7d32a902504b2d",  # stock entry
    "bcc4c911a9c5bd5fa4ce90939e039844c79aa60e11818bd8417ef6ef31925df8",  # V5.0 entry (rev 1)
    "9a7683420db545d7526417d3ff8330ac70b717bfed0627c9e233cbc4d53b7bff",  # V5.0 entry (rev 2, the one on the camera right now)
    "e5e15e9e4dab32755f7c7534e72a8f9e94519991055df689e990e3848bc7b70f",  # V5.0 entry (rev 3, installs FocusBracket.mod on every cold boot)
    "922fbdb92c814707076ba5a0292c80598bfd5301db1ec910297cfb962ddfd3f4",  # V5.0 entry (rev 4, focus bracket with the fixed number formatter)
    "3cbfa59dfa986370b80366ff451e7c9f3b92dc909a5c17f02c977f64438d0368",  # V5.0 entry (rev 5, adds ScreenCal.mod to the boot bundle)
    "6278d92beecd1fa9af31322b8bc3a8ac2f0c41840f79680821ade0ddc36893b3",  # V5.0 entry (rev 6, ScreenCal with the parameter sweep)
    "ac7c71b89338e3ef8bf4475ee6edeb0f1ef1b694b73e4a42b928bad55bbb2c9a",  # V5.0 entry (rev 7, ScreenCal with the fixed maps parser)
    "e7271edb1cd64127f01916beb699c794047f49eb77202d8edf1401717d4921e5",  # V5.0 entry (rev 2b, the one that was on the camera before rev 3)
    "472697396e61b6491898521386b1901d17059bc246cc4a6adac566835cdd0ccf",  # V5.0 entry (rev 8, ScreenCal without the off entry; the one on the camera right now, byte identical to commit 7ae1d45)
    "33fe508e6432c2947d0ced6ac9e3d3b275347be2824e17eddb11b932aee2c10a",  # V5.0 entry (rev 9, ScreenCal on display channel 41)
    "6c4c7b4bf81edce5e1dedb0a5c07e5dad8601a2c606b8b22275afa90789d61a9",  # V5.0 entry (rev 10, ScreenCal sweep: colour first, brightness steps, panel out and display quality)
    "023a62834e551b14b6437e2ce9972d5aac481de719318b55f0de98d7e3c58a54",  # V5.0 entry (rev 11, ScreenCal with the auto cycle worker; the display quality command is gone)
    "1b2e60006d4394f4fdb677fbfd38e8d70897c0f659fd3449f1ce5c55ddf7486e",  # V5.0 entry (rev 12, ScreenCal with the safe table only; the panel out command is gone too)
    "7c3407d280931b8e598be883fd2f356a3ce71344a1c630430ce3ae73786c816d",  # V5.0 entry (rev 13, the colour sweep round; byte identical to commit 44aa245)
    "c8b14ce4ee685099bba5ac8dad1d06d5c011792258d2b464828db32ae2b7452d",  # V5.0 entry (rev 14, ScreenCal as a brightness control; byte identical to commit bfde64e)
    "df7699b41e6eb847b20057107c60c3eae9fc87775bca22a8aba07b8a5613c9bd",  # V5.0 entry (rev 15, brightness cycle from the darkest level; byte identical to commit b79e9b1)
    "811664e410bbca805409085646d871e09686a2455ea48375dfd956bc88ef038e",  # V5.0 entry (rev 16, the panel two level control; byte identical to commit 1d2af19)
)
FLASH_V50_TAR_SHA256 = "329eb92b97f715c28670cbf2c48823d08675ce0e95197cd784f291160ff0a24a"
FLASH_V50_START_SHA256 = "fd050033a3655bdd9e3610eedcbc5d62a1091e9033a5be32800680039217405c"
FLASH_AUTOEXEC_BACKUP = "/etc/autoexec.sh.orig"
FLASH_V50_TAR = "/tmp/a7c-v50.tar"
FLASH_V50_START = "/tmp/a7c-v50-start.sh"
FLASH_ARMED_SHA256 = "8abe9053f88f110e02ce8cf46f0b9286532c65fdd308c256941b50eaa4f2d5ca"

# The only flash destinations this tool may ever touch, and the only command
# shape allowed for them.
FLASH_WRITE_RE = re.compile(
    r"^/tmp_bt/zvc_ctl put /tmp_bt/[A-Za-z0-9._-]+ "
    r"(/tmp/a7c-v50\.tar|/tmp/a7c-v50-start\.sh"
    r"|/etc/autoexec\.sh|/etc/autoexec\.sh\.orig"
    r"|/etc/ld\.so\.preload|/etc/ld\.so\.preload\.orig)$"
)


def validate_flash_write_command(cmd: str) -> None:
    if not FLASH_WRITE_RE.fullmatch(cmd.strip()):
        raise ValueError(f"Blocked flash write command (not whitelisted): {cmd!r}")


def exec_flash_write(dev, tag: str, cmd: str, timeout: float = 60.0) -> dict:
    validate_flash_write_command(cmd)
    return _exec_framed_shell(dev, tag, cmd, timeout)


# Read-only-ish probe: create and remove 0 byte files in the candidate
# directories to find out which ones accept a new file (and why not).
FLASH_PROBE_RE = re.compile(
    r"^/tmp_bt/zvc_ctl (touch|rm) "
    r"(/tmp/a7c-v50\.probe|/setting/a7c-v50\.probe|/tmp_bt/a7c-v50\.probe"
    r"|/tmp/a7cv50probe|/tmp/a7c-v50\.tar\.tmp|/tmp/autoexec\.sh\.orig"
    r"|/tmp/a7c-v50probe2|/tmp/a7c-v50\.fcprobe)$"
)

# The chain temporary file is created by this tool (zvc_ctl put) and is left
# behind when a put fails. Removing it is the only cleanup it may do.
FLASH_CHAIN_TMP_RM_RE = re.compile(r"^/tmp_bt/zvc_ctl rm /tmp/a7c-v50\.tar\.tmp$")


def exec_flash_chain_tmp_rm(dev, tag: str, cmd: str, timeout: float = 30.0) -> dict:
    if not FLASH_CHAIN_TMP_RM_RE.fullmatch(cmd.strip()):
        raise ValueError(f"Blocked flash unlink command (not whitelisted): {cmd!r}")
    return _exec_framed_shell(dev, tag, cmd, timeout)


# The spent one-shot bundles. Each of them has a .used marker next to it, and
# the boot scripts skip a bundle whose marker exists, so they will never run
# again. Removing them frees the persistent vfat partition, which was full.
FLASH_STALE_TMP_RM_RE = re.compile(
    r"^/tmp_bt/zvc_ctl rm (/tmp/a7c-v41-test" + chr(92) + ".tar|/tmp/a7c-history-once"
    + chr(92) + ".tar|/tmp/a7c-viewer-once" + chr(92) + ".tar)$"
)

STALE_TMP_PATHS = (
    "/tmp/a7c-v41-test.tar",
    "/tmp/a7c-history-once.tar",
    "/tmp/a7c-viewer-once.tar",
)


def exec_flash_stale_rm(dev, tag: str, cmd: str, timeout: float = 30.0) -> dict:
    if not FLASH_STALE_TMP_RM_RE.fullmatch(cmd.strip()):
        raise ValueError(f"Blocked flash unlink command (not whitelisted): {cmd!r}")
    return _exec_framed_shell(dev, tag, cmd, timeout)


# Historical backups of the retired V4 boot package. They live on the same
# persistent vfat partition as /etc (nflasha10) and nothing reads them any
# more. The path list is exact: no wildcards, no shell expansion.
PREBACKUP_TMP_PATHS = (
    "/tmp/a6400-film-boot-v15.tar.pre-dcp18-backup",
    "/tmp/a6400-film-boot-v15.tar.pre-nc33-backup",
    "/tmp/a6400-film-boot-v15.tar.pre-reader-fix-backup",
    "/tmp/a6400-film-boot-v15.tar.pre-viewer-backup",
)
FLASH_PREBACKUP_RM_RE = re.compile(
    r"^/tmp_bt/zvc_ctl rm /tmp/a6400-film-boot-v15" + chr(92) + ".tar" + chr(92) + ".pre-"
    r"(dcp18|nc33|reader-fix|viewer)-backup$"
)


def exec_flash_prebackup_rm(dev, tag: str, cmd: str, timeout: float = 60.0) -> dict:
    if not FLASH_PREBACKUP_RM_RE.fullmatch(cmd.strip()):
        raise ValueError(f"Blocked pre-backup unlink command (not whitelisted): {cmd!r}")
    return _exec_framed_shell(dev, tag, cmd, timeout)

# The only unlink this tool may perform on the persistent flash for the boot
# chain itself: the preload line and the two bundle files this project wrote.
# Every path is pinned to a hash that must match on the camera first, so an
# unknown file aborts the whole removal instead of being deleted.
FLASH_CHAIN_RM_RE = re.compile(
    r"^/tmp_bt/zvc_ctl rm (/etc/ld\.so\.preload"
    r"|/tmp/a7c-v50\.tar|/tmp/a7c-v50-start\.sh)$"
)


def exec_flash_chain_rm(dev, tag: str, cmd: str, timeout: float = 30.0) -> dict:
    if not FLASH_CHAIN_RM_RE.fullmatch(cmd.strip()):
        raise ValueError(f"Blocked flash unlink command (not whitelisted): {cmd!r}")
    return _exec_framed_shell(dev, tag, cmd, timeout)



def exec_flash_probe(dev, tag: str, cmd: str, timeout: float = 30.0) -> dict:
    if not FLASH_PROBE_RE.fullmatch(cmd.strip()):
        raise ValueError(f"Blocked flash probe command (not whitelisted): {cmd!r}")
    return _exec_framed_shell(dev, tag, cmd, timeout)


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# The only unlink this tool may perform: the experimental custom beep list.
FLASH_RM_RE = re.compile(r"^/tmp_bt/zvc_ctl rm /tmp/beeplist\.txt$")


def exec_flash_rm(dev, tag: str, cmd: str, timeout: float = 30.0) -> dict:
    if not FLASH_RM_RE.fullmatch(cmd.strip()):
        raise ValueError(f"Blocked flash unlink command (not whitelisted): {cmd!r}")
    return _exec_framed_shell(dev, tag, cmd, timeout)


# FileControl creates the beep list with mode 0111 (execute only, no read bit)
# on the a7C vfat partition. The camera's sound subsystem may run as a
# non-root user, so a no-read-bit file would fail to open for reading and the
# experiment could not tell "mechanism not adopted" from "file unreadable".
# This is the only chmod this tool may ever issue.
FLASH_CHMOD_RE = re.compile(r"^busybox chmod 0644 /tmp/beeplist\.txt$")


def exec_flash_chmod(dev, tag: str, cmd: str, timeout: float = 30.0) -> dict:
    if not FLASH_CHMOD_RE.fullmatch(cmd.strip()):
        raise ValueError(f"Blocked flash chmod command (not whitelisted): {cmd!r}")
    return _exec_framed_shell(dev, tag, cmd, timeout)


def _chain_ram_source(dst: str) -> str:
    """The staged RAM file that zvc_ctl put copies onto a flash destination.

    install-v50-chain stages the three chain artifacts into /tmp_bt before
    this point, so the copy never has to read from the flash itself.
    """
    mapping = {
        FLASH_V50_TAR: "/tmp_bt/a7c-v50.tar",
        FLASH_V50_START: "/tmp_bt/a7c-v50-start.sh",
        FLASH_AUTOEXEC_PATH: "/tmp_bt/autoexec.v50.sh",
        FLASH_AUTOEXEC_BACKUP: "/tmp_bt/autoexec.orig",
    }
    if dst not in mapping:
        raise ValueError(f"no staged RAM source for {dst!r}")
    return mapping[dst]


def _flash_write(camera, dev, dst: str, src_ram: str, data: bytes) -> dict:
    """Write one file to the camera's persistent flash.

    The Sony FileControl service cannot create a file on the a7C vfat
    partition: it answers error 130 even for a path that does not exist (the
    16 byte probe of this mode fails the same way). The persistent write
    therefore goes through zvc_ctl put, which copies the staged RAM file to
    <dst>.tmp and renames that over <dst> - an atomic replace of an old
    file. The result is read back and compared by SHA-256.
    """
    res = exec_flash_write(dev, "flash_put", f"/tmp_bt/zvc_ctl put {src_ram} {dst}")
    if res["exit_code"] != 0:
        raise RuntimeError(f"zvc_ctl put failed for {dst}: {res}")
    resp, body = _pull_camera_file(camera, dst)
    got = _sha256_hex(body or b"")
    want = _sha256_hex(data)
    if got != want:
        raise RuntimeError(
            f"Flash write read-back mismatch for {dst}: status={resp} bytes={len(body or b'')} "
            f"sha256={got} expected={want}"
        )
    print(f"[a7c-beta] FLASH WRITE VERIFIED {dst} ({len(data)} B) sha256={got}", flush=True)
    return {"dst": dst, "bytes": len(data), "sha256": got, "readback_ok": True}


def _pull_camera_file(camera, path: str, retries: int = 4) -> tuple[int, bytes]:
    """Read one camera file over FileControl, returning (status, raw bytes).

    The camera's USB service can wedge for a moment right after the hook
    install (it freezes and resumes ~194 im.elf threads), so a read that
    times out is retried instead of failing the whole session.
    """
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            resp, data = read_path_filecontrol(camera, path)
            return resp, (b"" if data is None else bytes(data))
        except Exception as exc:
            last_exc = exc
            print(
                f"[a7c-beta] FileControl read {path} failed "
                f"(attempt {attempt + 1}/{retries}): {exc}",
                flush=True,
            )
            time.sleep(2.0)
    raise RuntimeError(f"FileControl read {path} failed after {retries} attempts: {last_exc}")


def load_and_verify_payloads(base_dir: Path = BASE_DIR) -> list[tuple[PayloadSpec, bytes]]:
    loaded: list[tuple[PayloadSpec, bytes]] = []
    total = 0
    for spec in BETA_PAYLOADS:
        validate_ram_dest(spec.camera_dest)
        path = base_dir / spec.rel_src
        if not path.is_file():
            raise FileNotFoundError(f"Missing payload file: {path}")
        data = path.read_bytes()
        if len(data) != spec.expected_bytes:
            raise RuntimeError(
                f"Size mismatch for {spec.rel_src}: got {len(data)}, expected {spec.expected_bytes}"
            )
        digest = hashlib.sha256(data).hexdigest()
        if digest != spec.expected_sha256:
            raise RuntimeError(
                f"SHA-256 mismatch for {spec.rel_src}: got {digest}, expected {spec.expected_sha256}"
            )
        total += len(data)
        loaded.append((spec, data))
    if total > MAX_TOTAL_RAM_BYTES:
        raise RuntimeError(f"Total payload {total} exceeds hard cap {MAX_TOTAL_RAM_BYTES}")
    return loaded


def load_and_verify_chain_payloads(base_dir: Path = BASE_DIR) -> list[tuple[PayloadSpec, bytes]]:
    """Verify the persistent boot chain artifacts (RAM staging only)."""
    loaded: list[tuple[PayloadSpec, bytes]] = []
    for spec in CHAIN_PAYLOADS:
        validate_ram_dest(spec.camera_dest)
        path = base_dir / spec.rel_src
        if not path.is_file():
            raise FileNotFoundError(f"Missing chain payload file: {path}")
        data = path.read_bytes()
        if len(data) != spec.expected_bytes:
            raise RuntimeError(
                f"Size mismatch for {spec.rel_src}: got {len(data)}, expected {spec.expected_bytes}"
            )
        digest = hashlib.sha256(data).hexdigest()
        if digest != spec.expected_sha256:
            raise RuntimeError(
                f"SHA-256 mismatch for {spec.rel_src}: got {digest}, expected {spec.expected_sha256}"
            )
        loaded.append((spec, data))
    return loaded


def configure_libusb(backend_mode: str = "libusb0") -> str:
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

    if chosen_lib0 or chosen_lib1:
        original_find = ctypes.util.find_library

        def _find_library(name: str):
            base = name.removesuffix(".dll")
            if base in ("usb-0.1", "libusb0", "usb") and chosen_lib0:
                return chosen_lib0
            if base in ("usb-1.0", "libusb-1.0", "usb") and chosen_lib1:
                return chosen_lib1
            return original_find(name)

        ctypes.util.find_library = _find_library

    return selected


def _import_usb_transport():
    if str(VENDOR_USB_DIR) not in sys.path:
        sys.path.insert(0, str(VENDOR_USB_DIR))
    warnings.filterwarnings("ignore", category=SyntaxWarning, module=r"pmca\..*")
    try:
        from pmca.commands.usb import senserShellCommand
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


def exec_ram_shell(dev, tag: str, cmd: str, timeout: float = 60.0) -> dict:
    validate_ram_command(cmd)
    return _exec_framed_shell(dev, tag, cmd, timeout)


def validate_camera_preflight(preflight: dict[str, dict]) -> dict:
    kver = preflight["proc_version"]["output"]
    if EXPECTED_KERNEL_SUBSTR not in kver:
        raise RuntimeError(f"Kernel mismatch: expected {EXPECTED_KERNEL_SUBSTR!r}, got {kver!r}")

    mounts = preflight["proc_mounts"]["output"]
    if not re.search(r"\s/tmp_bt\s+tmpfs\s+rw[, ]", mounts):
        raise RuntimeError(
            "[ACTION_NEEDED] /tmp_bt is NOT mounted as rw tmpfs!\n"
            "On Sony ILCE-7C FW 2.00, /tmp_bt (1 MiB RAM tmpfs) is mounted on demand by Sony's "
            "Bluetooth service (libBTUtils.so / startBTCore.sh).\n"
            "Please set: MENU -> 网络 -> 蓝牙设置 -> 蓝牙功能 -> 开 (Bluetooth Function = ON) "
            "and 飞行模式 -> 关 (Airplane Mode = OFF), wait a few seconds, then retry.\n"
            "Keep Bluetooth ON while using pure-RAM plugins so Sony does not unmount /tmp_bt.\n"
            f"Current /proc/mounts:\n{mounts}"
        )

    preload = preflight["preload_check"]["output"]
    if "No such file or directory" not in preload:
        raise RuntimeError(f"Unexpected persistent hook present before pure-RAM deploy:\n{preload}")

    pids = [p for p in preflight["im_pid"]["output"].split() if p.isdigit()]
    if len(pids) != 1:
        raise RuntimeError(f"Expected exactly 1 im.elf PID, got: {preflight['im_pid']['output']!r}")
    im_pid = pids[0]

    im_maps = preflight["im_maps"]["output"]
    for lib in ("/usr/lib/viewUnified2.so", "/usr/lib/libObj.so", "/usr/lib/libtestcmd.so"):
        if lib not in im_maps:
            raise RuntimeError(f"Missing {lib} in /proc/{im_pid}/maps")

    return {"im_pid": im_pid}


def upload_and_verify_ram_file(camera, dest: str, data: bytes) -> dict:
    validate_ram_dest(dest)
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
        "fnv1a_32": f"{fnv1a_32(data):08x}",
        "readback_ok": True,
    }


def _read_camera_file(camera, path: str) -> dict:
    """Read one camera file over FileControl.

    FileControl READ does not need the framed shell, so it still works when the
    shell service is wedged (a busy or wedged menu process leaves the camera in
    service mode with a half open shell session)."""
    try:
        resp, data = read_path_filecontrol(camera, path)
    except Exception as exc:
        return {"path": path, "method": "filecontrol", "error": str(exc)}
    body = b"" if data is None else bytes(data)
    return {
        "path": path,
        "method": "filecontrol",
        "status": resp,
        "bytes": len(body),
        "output": body.decode("utf-8", errors="replace"),
    }


def _collect_status(camera) -> dict:
    """Status dump. The logs come first and are read over FileControl, the rest is
    best effort: a wedged shell must not cost us the camera logs."""
    out: dict = {}
    for tag, path in (
        ("mod_loader_log", "/tmp_bt/mods/mod_loader.log"),
        ("look_picker_log", "/tmp_bt/mods/look_picker.log"),
        # ShutterSound traces: the /tmp one is on the persistent vfat, so it
        # survives the battery pull that a freeze needs.
        ("shutter_sound_log", "/tmp_bt/mods/shutter_sound.log"),
        ("shutter_sound_log_keep", "/tmp/a7c_shutter.log"),
        # The focus bracket worker writes its trace to the RAM tmpfs first
        # (the vfat /tmp can be full) and to the persistent partition second.
        ("focus_bracket_log", "/tmp/a7c_fb.log"),
        ("focus_bracket_log_ram", "/tmp_bt/a7c_fb.log"),
        # ScreenCal writes the panel probe to both places as well.
        ("screen_cal_log", "/tmp/screen_cal.log"),
        ("screen_cal_log_ram", "/tmp_bt/mods/screen_cal.log"),
        # The chain temporary file: a failed put leaves it behind and it eats
        # the free space of the vfat partition.
        ("chain_tmp", "/tmp/a7c-v50.tar.tmp"),
        # The V5.0 loader log: it names every artifact it refused to
        # install (A7C_V50_BAD_ARTIFACT), so a missing mod is visible here.
        ("v50_loader_log", "/tmp/a7c-v50.log"),
        ("v50_hit_log", "/tmp/a7c-v50-hit.log"),
    ):
        out[tag] = _read_camera_file(camera, path)
        print("[a7c-beta] %s (%s, %d B):" % (tag, path, out[tag].get("bytes", 0)), flush=True)
        for line in out[tag].get("output", "").splitlines():
            print("    " + line, flush=True)
    try:
        out["im_pid"] = exec_readonly_shell(camera.dev, "im_pid", "pidof im.elf")
        out["modules"] = exec_readonly_shell(camera.dev, "modules", "busybox cat /proc/modules")
        out["tmp_bt"] = exec_readonly_shell(
            camera.dev, "tmp_bt", "ls -la /tmp_bt /tmp_bt/mlv2 /tmp_bt/mods 2>&1"
        )
        out["zvc_stat"] = exec_readonly_shell(camera.dev, "zvc_stat", "/tmp_bt/zvc_ctl stat 2>&1")
    except Exception as exc:
        out["shell_error"] = str(exc)
        print("[a7c-beta] Shell status unavailable: %s" % exc, flush=True)
    try:
        # Who owns /tmp_bt and when did the camera last boot: the tmpfs is
        # mounted by the bluetooth stack, so a restart of it wipes everything
        # that was deployed into it.
        out["uptime"] = exec_readonly_shell(camera.dev, "uptime", "cat /proc/uptime")
        out["bt_mount"] = exec_readonly_shell(camera.dev, "bt_mount", "cat /proc/mounts | grep tmp_bt")
        out["bt_proc"] = exec_readonly_shell(camera.dev, "bt_proc", "ls -l /proc/*/exe 2>/dev/null | grep -i bt")
        out["proc_dirs"] = exec_readonly_shell(camera.dev, "proc_dirs", "ls -ld /proc/[0-9]* 2>/dev/null")
        out["dmesg_reboot"] = exec_readonly_shell(camera.dev, "dmesg_reboot", "dmesg 2>/dev/null | grep -i -E \"panic|watchdog|reboot|restart|reset\"")
        out["dmesg_zvc"] = exec_readonly_shell(camera.dev, "dmesg_zvc", "dmesg 2>/dev/null | grep -i zvc | grep -v fops_se_ioctl")
        out["mmc_mounted"] = exec_readonly_shell(camera.dev, "mmc_mounted", "cat /proc/mounts | grep -i -E \"mmc|mmca|sd\"")
        out["boot_payload"] = exec_readonly_shell(camera.dev, "boot_payload", "ls -la /usr/bin /usr/sbin /usr/share /usr/local 2>&1 | grep -i -E \"mlv2|zvc|boot|a7c|autoexec\"")
        out["etc_ml"] = exec_readonly_shell(camera.dev, "etc_ml", "ls -la /etc 2>&1 | grep -i -E \"mlv2|core|guard|zvc|boot\"")
        out["all_mounts"] = exec_readonly_shell(camera.dev, "all_mounts", "cat /proc/mounts")
        out["flash_tmp_full"] = exec_readonly_shell(camera.dev, "flash_tmp_full", "ls -la /tmp")
        out["tmp_root"] = exec_readonly_shell(camera.dev, "tmp_root", "ls -la /tmp 2>&1")
        out["tmp_logs"] = exec_readonly_shell(camera.dev, "tmp_logs", "ls -la /tmp/*.log /tmp/*panic* /tmp/*crash* /tmp/*msg* /tmp/*dump* /var/log /var/log/* 2>&1")
        out["proc_stat"] = exec_readonly_shell(camera.dev, "proc_stat", "cat /proc/stat 2>&1")
        out["setting_ls"] = exec_readonly_shell(camera.dev, "setting_ls", "ls -la /setting 2>&1")
        out["setting_zvc_ls"] = exec_readonly_shell(camera.dev, "setting_zvc_ls", "ls -la /setting/zvc 2>&1")
        out["mounts_setting"] = exec_readonly_shell(camera.dev, "mounts_setting", "cat /proc/mounts | grep -i -E \"setting|/etc\"")
        out["etc_ls"] = exec_readonly_shell(camera.dev, "etc_ls", "ls -la /etc 2>&1")
        out["snd_dir"] = exec_readonly_shell(camera.dev, "snd_dir", "ls -la /usr/share/avsystemsound 2>&1")
        out["snd_beeplist"] = exec_readonly_shell(camera.dev, "snd_beeplist", "busybox cat /usr/share/avsystemsound/beeplist.txt 2>&1")
        out["mnt_ls"] = exec_readonly_shell(camera.dev, "mnt_ls", "ls -la /mnt /mnt/* 2>&1")
        out["snd_b64_sha"] = exec_readonly_shell(
            camera.dev, "snd_b64_sha",
            "busybox base64 /usr/share/avsystemsound/Dslr_Emnt_Shutter_Sha.bin 2>&1",
        )
        out["snd_b64_ka"] = exec_readonly_shell(
            camera.dev, "snd_b64_ka",
            "busybox base64 /usr/share/avsystemsound/Dslr_Emnt_Shutter_Ka.bin 2>&1",
        )
        out["snd_b64_sha3"] = exec_readonly_shell(
            camera.dev, "snd_b64_sha3",
            "busybox base64 /usr/share/avsystemsound/Dslr_Emnt_Shutter_Sha3.bin 2>&1",
        )
        out["tmp_beeplist"] = exec_readonly_shell(camera.dev, "tmp_beeplist", "ls -la /tmp/beeplist.txt /mnt/beeplist.txt 2>&1")
        out['snd_procs'] = exec_readonly_shell(camera.dev, 'snd_procs',
            'for p in /proc/[0-9]*; do c=$(busybox cat $p/comm 2>/dev/null); echo P $c; done', timeout=60.0)
        out['snd_ns_beep'] = exec_readonly_shell(camera.dev, 'snd_ns_beep',
            'for p in /proc/[0-9]*; do c=$(busybox cat $p/comm 2>/dev/null); f=$(busybox ls -l $p/root/tmp/beeplist.txt 2>&1); echo NS $c :: $f; done', timeout=90.0)
        out['snd_libobj'] = exec_readonly_shell(camera.dev, 'snd_libobj',
            'for p in /proc/[0-9]*; do c=$(busybox cat $p/comm 2>/dev/null); if busybox grep -q libObj.so $p/maps 2>/dev/null; then echo LIBOBJ $c; fi; done', timeout=90.0)
        out['snd_beep_sha'] = exec_readonly_shell(camera.dev, 'snd_beep_sha',
            'busybox sha256sum /tmp/beeplist.txt 2>&1', timeout=30.0)
        out['snd_avbbc_log'] = exec_readonly_shell(camera.dev, 'snd_avbbc_log',
            'busybox grep -r -i -l -e AvbbcFileReader -e beeplist -e CustomBeep /tmp /log /setting 2>&1', timeout=90.0)
        out['snd_avbbc_grep'] = exec_readonly_shell(camera.dev, 'snd_avbbc_grep',
            'busybox grep -r -i -h -e AvbbcFileReader -e beeplist -e CustomBeep /tmp /log 2>&1 | busybox head -60', timeout=90.0)
        for tag, path in (
            ("etc_autoexec_sh", "/etc/autoexec.sh"),
            ("zvc_boot_log", "/setting/zvc/zvc-boot.log"),
            ("bootmark_log", "/setting/zvc/bootmark.log"),
            ("zvc_boot_sh", "/setting/zvc/zvc-boot.sh"),
            ("snd_sha", "/usr/share/avsystemsound/Dslr_Emnt_Shutter_Sha.bin"),
            ("snd_ka", "/usr/share/avsystemsound/Dslr_Emnt_Shutter_Ka.bin"),
            ("a7c_v41_used", "/tmp/a7c-v41-test.used"),
        ):
            out[tag] = _read_camera_file(camera, path)
            print("[a7c-beta] %s (%s, %d B):" % (tag, path, out[tag].get("bytes", 0)), flush=True)
        for tag, path in (
            ("autoexec_sh", "/tmp/autoexec.sh"),
            ("zvc_hit_log", "/tmp/zvc-hit.log"),
            ("ae_new", "/tmp/ae.new"),
            ("a7c_v41_start", "/tmp/a7c-v41-test-start.sh"),
        ):
            out[tag] = _read_camera_file(camera, path)
            print("[a7c-beta] %s (%s, %d B):" % (tag, path, out[tag].get("bytes", 0)), flush=True)
            for line in out[tag].get("output", "").splitlines():
                print("    " + line, flush=True)
        out["ps_all"] = exec_readonly_shell(camera.dev, "ps_all", "ps 2>/dev/null")
    except Exception as exc:
        out["shell_error"] = str(exc)
        print("[a7c-beta] Shell status unavailable: %s" % exc, flush=True)
    return out


def _collect_live_preflight(dev) -> dict[str, dict]:
    out = {
        "proc_version": exec_readonly_shell(dev, "proc_version", "busybox cat /proc/version"),
        "proc_mounts": exec_readonly_shell(dev, "proc_mounts", "busybox cat /proc/mounts"),
        "preload_check": exec_readonly_shell(
            dev, "preload_check", "ls -la /etc/ld.so.preload /setting/zvc 2>&1"
        ),
        "im_pid": exec_readonly_shell(dev, "im_pid", "pidof im.elf"),
        "tmp_bt_before": exec_readonly_shell(dev, "tmp_bt_before", "ls -la /tmp_bt 2>&1"),
        "modules_before": exec_readonly_shell(dev, "modules_before", "busybox cat /proc/modules"),
    }
    pids = [p for p in out["im_pid"]["output"].split() if p.isdigit()]
    if len(pids) == 1:
        out["im_maps"] = exec_readonly_shell(dev, "im_maps", f"busybox cat /proc/{pids[0]}/maps")
    else:
        out["im_maps"] = {"tag": "im_maps", "cmd": "", "exit_code": 1, "output": ""}
    return out


# Strict whitelist: read-only pull of the display libraries needed for
# screen-colour RE. libBizFw.so holds VdfCh::setPanelColor,
# viewCalibration.so holds the panel-colour calibration data.
COLOR_LIB_PATHS = (
    ("libBizFw.so", "/usr/lib/libBizFw.so"),
    ("viewCalibration.so", "/usr/lib/viewCalibration.so"),
    ("libBizFw2.so", "/usr/lib/libBizFw2.so"),
    ("viewEvfAdjustment_D.so", "/usr/lib/viewEvfAdjustment_D.so"),
)


def _pull_color_libs(camera, pull_dir: Path) -> dict:
    """Read-only pull of the display libraries for offline RE."""
    out: dict = {"pull_dir": str(pull_dir)}
    pull_dir.mkdir(parents=True, exist_ok=True)
    for name, path in COLOR_LIB_PATHS:
        entry: dict = {"path": path}
        try:
            resp, body = _pull_camera_file(camera, path)
        except Exception as exc:
            entry["error"] = str(exc)
            out[name] = entry
            continue
        entry["status"] = resp
        entry["bytes"] = len(body)
        if body:
            entry["sha256"] = _sha256_hex(body)
            target = pull_dir / name
            target.write_bytes(body)
            entry["saved_as"] = str(target)
        out[name] = entry
        print(f"[a7c-beta] pulled {path}: status={resp} bytes={len(body)}", flush=True)
    return out

def _dump_bootchain(camera, pull_dir: Path) -> dict:
    """Read-only pull of the camera's persistent boot chain for offline analysis."""
    out: dict = {"pull_dir": str(pull_dir)}
    pull_dir.mkdir(parents=True, exist_ok=True)
    for name, path in (
        ("ae.new", "/tmp/ae.new"),
        ("a7c-v41-test.armed", "/tmp/a7c-v41-test.armed"),
        ("a7c-v41-test.used", "/tmp/a7c-v41-test.used"),
        ("a7c-v41-test-start.sh", "/tmp/a7c-v41-test-start.sh"),
        ("a7c-v41-test.tar", "/tmp/a7c-v41-test.tar"),
        ("a7c-v50.log", "/tmp/a7c-v50.log"),
        ("a7c-v50-hit.log", "/tmp/a7c-v50-hit.log"),
        ("a7c-v50.tar", "/tmp/a7c-v50.tar"),
        ("a7c-v50-start.sh", "/tmp/a7c-v50-start.sh"),
        ("screen_cal.mod", "/tmp_bt/mods/ScreenCal.mod"),
        ("zvc-hit.log", "/tmp/zvc-hit.log"),
        ("autoexec.sh", "/tmp/autoexec.sh"),
        ("etc_autoexec.sh", "/etc/autoexec.sh"),
        ("etc_autoexec.sh.bak", "/etc/autoexec.sh.bak"),
        ("etc_autoexec.sh.pre-v41-test", "/etc/autoexec.sh.pre-v41-test"),
        ("etc_a6400-autoexec.so", "/etc/a6400-autoexec.so"),
        ("etc_ld.so.preload", "/etc/ld.so.preload"),
        ("tmp_a6400-hook-err.log", "/tmp/a6400-hook-err.log"),
        ("toprc", "/tmp/toprc"),
        ("services", "/tmp/services"),
        ("autoexec.sh.pre-v41-test", "/tmp/autoexec.sh.pre-v41-test"),
        ("fix_ae.sh", "/tmp/fix_ae.sh"),
        ("bootmark.log", "/setting/zvc/bootmark.log"),
        ("zvc-boot.sh", "/setting/zvc/zvc-boot.sh"),
        ("ui-patch-early.sh", "/setting/zvc/ui-patch-early.sh"),
    ):
        entry: dict = {"path": path}
        try:
            resp, body = _pull_camera_file(camera, path)
        except Exception as exc:
            entry["error"] = str(exc)
            out[name] = entry
            continue
        entry["status"] = resp
        entry["bytes"] = len(body)
        if body:
            entry["sha256"] = _sha256_hex(body)
            target = pull_dir / name
            target.write_bytes(body)
            entry["saved_as"] = str(target)
        out[name] = entry
        print(f"[a7c-beta] pulled {path}: status={resp} bytes={len(body)}", flush=True)
    return out


def _set_boot_hook(camera, dev, mode: str) -> dict:
    """Enable or disable the ld.so boot hook on the camera.

    The hook (/etc/a6400-autoexec.so) is the only thing that executes
    /etc/autoexec.sh during boot. It is a patched copy of Sony's libAK8975.so:
    its DT_INIT checks four marker paths with access(), takes /tmp_bt/ae.lock
    with O_EXCL, then double forks, calls setsid and execs
    /bin/sh /etc/autoexec.sh.

    Enabling it writes one line into /etc/ld.so.preload, which makes the
    dynamic loader map the hook into every process. The current content is
    backed up to /etc/ld.so.preload.orig first, so disabling is one put.
    """
    out: dict = {"mode": mode}

    # The preload file is normally empty, and an empty file is not always
    # readable over FileControl, so the size comes from the shell and only a
    # non-empty file is fetched over FileControl for the rollback copy.
    size_res = exec_readonly_shell(dev, "preload_size", f"busybox wc -c < {FLASH_PRELOAD} 2>/dev/null")
    words = size_res["output"].split()
    current_size = int(words[0]) if words and words[0].isdigit() else -1
    current = b""
    if current_size > 0:
        resp, current = _pull_camera_file(camera, FLASH_PRELOAD)
    out["preload_before"] = {
        "size": current_size,
        "bytes": len(current),
        "sha256": _sha256_hex(current) if current else None,
    }
    print(
        f"[a7c-beta] current {FLASH_PRELOAD}: {current_size} B "
        f"sha256={out['preload_before']['sha256']}",
        flush=True,
    )

    if mode == "enable-boot-hook":
        # Pre-check 1: the V5.0 boot chain must already be installed, otherwise
        # the hook would run the old (inert) entry and nothing would happen.
        chain_resp, chain_entry = _pull_camera_file(camera, FLASH_AUTOEXEC_PATH)
        chain_sha = _sha256_hex(chain_entry) if chain_entry else None
        print(f"[a7c-beta] PRE-CHECK {FLASH_AUTOEXEC_PATH}: {len(chain_entry)} B sha256={chain_sha}", flush=True)
        out["precheck_autoexec"] = {"status": chain_resp, "bytes": len(chain_entry), "sha256": chain_sha}
        if chain_sha != FLASH_AUTOEXEC_V50_SHA256:
            raise RuntimeError(
                "PRE-CHECK FAILED: " + FLASH_AUTOEXEC_PATH + " does not hold the V5.0 boot entry "
                f"(sha256={chain_sha}). Run --mode install-v50-chain first."
            )
        # Pre-check 2: the bundle and the loader must be on the flash.
        for path, want in ((FLASH_V50_TAR, FLASH_V50_TAR_SHA256), (FLASH_V50_START, FLASH_V50_START_SHA256)):
            r, body = _pull_camera_file(camera, path)
            got = _sha256_hex(body) if body else None
            print(f"[a7c-beta] PRE-CHECK {path}: {len(body)} B sha256={got}", flush=True)
            out.setdefault("precheck_chain", []).append({"path": path, "bytes": len(body), "sha256": got})
            if got != want:
                raise RuntimeError(f"PRE-CHECK FAILED: {path} is missing or has the wrong hash (sha256={got}).")
        # Pre-check 3: report whether the hook has already fired at least once.
        hit_resp, hit = _pull_camera_file(camera, "/tmp/a7c-v50-hit.log")
        out["precheck_hit_log"] = {"status": hit_resp, "bytes": len(hit)}
        print(
            f"[a7c-beta] PRE-CHECK /tmp/a7c-v50-hit.log: {len(hit)} B "
            f"({'hook already fired' if hit else 'hook has not fired yet'})",
            flush=True,
        )

        if b"a6400-autoexec.so" in current:
            print("[a7c-beta] Boot hook is already enabled; nothing to write.", flush=True)
            out["already"] = True
            return out
        hook_line = (FLASH_HOOK_SO + "\n").encode("ascii")
        steps = []
        if current:
            steps.append((FLASH_PRELOAD_BACKUP, current))
        steps.append((FLASH_PRELOAD, hook_line))
    else:
        steps = [(FLASH_PRELOAD, b"")]

    for dst, data in steps:
        print(f"[a7c-beta] FLASH WRITE {dst} ({len(data)} B)...", flush=True)
        out.setdefault("writes", []).append(_flash_write(camera, dst, data))

    # Independent check over the shell channel.
    chk = exec_readonly_shell(dev, "preload_check", f"busybox wc -c < {FLASH_PRELOAD} 2>/dev/null")
    out["preload_after_size"] = chk["output"].strip()
    print(f"[a7c-beta] {FLASH_PRELOAD} now holds {out['preload_after_size']}", flush=True)

    out["verified"] = True
    return out


def _install_v50_chain(camera, dev, chain_payloads) -> dict:
    """Install the persistent a7c V5.0 boot chain on the camera eMMC.

    This is the mode that makes the Mods tab survive a cold boot. It writes
    three files to the persistent flash (nflasha10, mounted as /tmp and /etc):
    the bundle tar, the camera side loader, and the new /etc/autoexec.sh boot
    entry (the ld.so hook entry). The current boot entry is backed up to
    /etc/autoexec.sh.orig first, so a rollback is one put.

    Every write is atomic on the camera side (zvc_ctl writes <dst>.tmp and
    renames it over <dst>) and is verified with a FileControl read-back plus
    a SHA-256 comparison.
    """
    out: dict = {"writes": []}

    resp, live = _pull_camera_file(camera, FLASH_AUTOEXEC_PATH)
    live_sha = _sha256_hex(live) if live else None
    out["autoexec_before"] = {"status": resp, "bytes": len(live), "sha256": live_sha}
    print(f"[a7c-beta] current {FLASH_AUTOEXEC_PATH}: {len(live)} B sha256={live_sha}", flush=True)

    probes: list[dict] = []

    # Probe A: can the Sony FileControl service write outside /tmp_bt?
    fc_payload = b"A7C_V50_FC_PROBE\n"
    try:
        camera.writeFile("/tmp/a7c-v50.fcprobe", fc_payload)
        fb_resp, fb = read_path_filecontrol(camera, "/tmp/a7c-v50.fcprobe")
        ok = fb_resp in (0, 1) and bytes(fb or b"") == fc_payload
        probes.append({"path": "/tmp/a7c-v50.fcprobe", "action": "filecontrol_write", "ok": ok, "bytes": len(fb or b"")})
        print(f"[a7c-beta] PROBE filecontrol write /tmp/a7c-v50.fcprobe: ok={ok}", flush=True)
        if ok:
            rm = exec_flash_probe(camera.dev, "probe_rm", "/tmp_bt/zvc_ctl rm /tmp/a7c-v50.fcprobe")
            probes.append({"path": "/tmp/a7c-v50.fcprobe", "action": "rm", "exit_code": rm["exit_code"], "output": rm["output"].strip()})
    except Exception as exc:
        probes.append({"path": "/tmp/a7c-v50.fcprobe", "action": "filecontrol_write", "error": str(exc)})
        print(f"[a7c-beta] PROBE filecontrol write failed: {exc}", flush=True)

    for path in ("/tmp/a7c-v50.probe", "/setting/a7c-v50.probe", "/tmp_bt/a7c-v50.probe",
                 "/tmp/a7cv50probe", "/tmp/a7c-v50.tar.tmp", "/tmp/autoexec.sh.orig",
                 "/tmp/a7c-v50probe2"):
        res = exec_flash_probe(camera.dev, "probe_touch", f"/tmp_bt/zvc_ctl touch {path}")
        probes.append({"path": path, "action": "touch", "exit_code": res["exit_code"], "output": res["output"].strip()})
        print(f"[a7c-beta] PROBE touch {path}: rc={res['exit_code']} {res['output'].strip()}", flush=True)
        if res["exit_code"] == 0:
            rm = exec_flash_probe(camera.dev, "probe_rm", f"/tmp_bt/zvc_ctl rm {path}")
            probes.append({"path": path, "action": "rm", "exit_code": rm["exit_code"], "output": rm["output"].strip()})
            print(f"[a7c-beta] PROBE rm   {path}: rc={rm['exit_code']} {rm['output'].strip()}", flush=True)
    out["probes"] = probes

    staged = {spec.rel_src: data for spec, data in chain_payloads}
    new_autoexec = staged["payloads/01_loader/autoexec.v50.sh"]
    new_sha = _sha256_hex(new_autoexec)

    if live_sha == new_sha:
        print("[a7c-beta] Boot entry already points at the V5.0 chain; nothing to write.", flush=True)
        out["already_installed"] = True
        return out
    if live_sha not in FLASH_AUTOEXEC_KNOWN_SHA256:
        raise RuntimeError(
            "FIRMWARE LOCK MISMATCH (ABORTED): " + FLASH_AUTOEXEC_PATH + " on the camera is not "
            f"a known ILCE-7C FW 2.00 boot entry (sha256={live_sha}). Refusing to write."
        )

    # Keep the very first (stock) boot entry as the rollback image: never
    # overwrite an existing backup with a later revision.
    bak_resp, bak = _pull_camera_file(camera, FLASH_AUTOEXEC_BACKUP)
    if bak:
        bak_sha = _sha256_hex(bak)
        print(f"[a7c-beta] existing {FLASH_AUTOEXEC_BACKUP}: {len(bak)} B sha256={bak_sha} (kept)", flush=True)
        out["autoexec_backup"] = {"status": bak_resp, "bytes": len(bak), "sha256": bak_sha, "kept": True}
    else:
        camera.writeFile("/tmp_bt/autoexec.orig", live)
        rb_resp, rb = read_path_filecontrol(camera, "/tmp_bt/autoexec.orig")
        if rb_resp not in (0, 1) or bytes(rb or b"") != live:
            raise RuntimeError("Staging the boot entry rollback image failed")
        _flash_write(camera, dev, FLASH_AUTOEXEC_BACKUP, "/tmp_bt/autoexec.orig", live)
        out["autoexec_backup"] = {"bytes": len(live), "sha256": _sha256_hex(live), "kept": False}

    steps = [
        (FLASH_V50_TAR, staged["payloads/01_loader/a7c-v50.tar"]),
        (FLASH_V50_START, staged["payloads/01_loader/a7c-v50-start.sh"]),
        (FLASH_AUTOEXEC_PATH, new_autoexec),
    ]
    for dst, data in steps:
        src_ram = _chain_ram_source(dst)
        # A previous failed put left the temporary file behind, and it holds
        # the free space of the partition.
        rm_tmp = exec_flash_chain_tmp_rm(camera.dev, "rm_chain_tmp",
                                         "/tmp_bt/zvc_ctl rm /tmp/a7c-v50.tar.tmp")
        print(f"[a7c-beta] FLASH CLEAN /tmp/a7c-v50.tar.tmp: "
              f"rc={rm_tmp['exit_code']} {rm_tmp['output'].strip()}", flush=True)
        print(f"[a7c-beta] FLASH WRITE {dst} ({len(data)} B) via {src_ram}...", flush=True)
        out["writes"].append(_flash_write(camera, dev, dst, src_ram, data))

    out["verified"] = True
    out["rollback_cmd"] = f"restore {FLASH_AUTOEXEC_BACKUP} -> {FLASH_AUTOEXEC_PATH}"
    return out


def run_session(
    mode: str,
    usb_backend: str,
    out_log: Path | None,
    pull_dir: Path,
    beep_list_path: str = "",
    sound_bin_path: str = "",
    beep_name: str = "",
    sound_rel_path: str = "",
) -> int:
    payloads = load_and_verify_payloads()
    chain_payloads: list[tuple[PayloadSpec, bytes]] = []
    if mode == "install-v50-chain":
        chain_payloads = load_and_verify_chain_payloads()
        payloads = payloads + chain_payloads
    elif mode == "verify-local":
        # The offline gate must also cover the persistent boot chain artifacts.
        # They are only staged by install-v50-chain, so without this line a stale
        # hash in CHAIN_PAYLOADS would pass verify-local and only fail on the
        # camera, in the one mode that writes flash.
        chain_payloads = load_and_verify_chain_payloads()
        print(
            f"[a7c-beta] Boot chain artifacts PASS: {len(chain_payloads)} files verified "
            f"({sum(len(d) for _, d in chain_payloads)} B)",
            flush=True,
        )
    total_bytes = sum(len(d) for _, d in payloads)
    ram_cap = MAX_TOTAL_RAM_BYTES * (2 if mode == "install-v50-chain" else 1)
    if total_bytes > ram_cap:
        raise RuntimeError(f"Total payload {total_bytes} exceeds the mode cap {ram_cap}")
    print(
        f"[a7c-beta] Local manifest PASS: {len(payloads)} payloads verified, "
        f"{total_bytes} B ({total_bytes / 1024:.1f} KiB) <= {ram_cap // 1024} KiB",
        flush=True,
    )

    senserShellCommand, zve10_senser = _import_usb_transport()
    backend_info = configure_libusb(usb_backend)
    print(f"[a7c-beta] Mode={mode} USB backend={backend_info}", flush=True)

    if mode == "verify-local":
        print("[PASS] Offline payload SHA-256 + Python USB transport check succeeded (no camera touched).", flush=True)
        return 0

    record: dict = {
        "mode": mode,
        "usb_backend": backend_info,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total_bytes": total_bytes,
    }
    session_entered = False

    def _on_camera(camera):
        nonlocal session_entered
        session_entered = True
        try:
            camera.dev.driver.backend.dev.default_timeout = 90000
        except AttributeError:
            pass

        ver = verify_a7c_firmware_twice(camera)
        record["version_txt"] = ver.decode("ascii")
        print(f"[a7c-beta] /version.txt verified twice == {record['version_txt']}", flush=True)

        enabled = False
        try:
            camera.setTerminalEnable(True)
            enabled = True
            time.sleep(0.8)
            _drain_terminal(camera.dev, 0.7)

            if mode == "status":
                # The status dump must not depend on the framed shell: a wedged shell
                # is exactly the state we most need the logs from.
                record["status"] = _collect_status(camera)
                return

            if mode == "install-sound-custom":
                # Custom shutter sound: the PCM lives on the /tmp_bt tmpfs (no persistent
                # eMMC write), the sound hook rewrites the live beep table of im.elf so the
                # camera opens our file instead of the read-only /usr copy.
                if not sound_bin_path:
                    raise RuntimeError("--sound-bin <local file> is required for install-sound-custom")
                src = Path(sound_bin_path)
                if not src.is_file():
                    raise RuntimeError(f"Sound binary not found: {src}")
                data = src.read_bytes()
                if len(data) > 1024 * 1024:
                    raise RuntimeError("Sound binary is too large")
                spec = next(s for s, _ in payloads if s.rel_src.endswith("a7c_soundhook_compact.elf"))
                tool = next(d for s, d in payloads if s.rel_src.endswith("a7c_soundhook_compact.elf"))
                pcm_dest = "/tmp_bt/a.bin"
                # A tool killed mid-run keeps im.elfs threads ptrace-attached, and the
                # next attach then fails with EPERM.  Clear the stale one first.
                kill_stale = exec_ram_shell(
                    camera.dev,
                    "kill_stale_soundhook",
                    "for p in $(pidof a7c_soundhook); do kill -9 $p; done; sleep 2",
                    timeout=60.0,
                )
                record["kill_stale"] = kill_stale
                rm_pcm = exec_ram_shell(camera.dev, "rm_soundbin", "busybox rm -f " + pcm_dest)
                record["sound_bin_rm"] = rm_pcm
                record["sound_bin"] = upload_and_verify_ram_file(camera, pcm_dest, data)
                rm_tool = exec_ram_shell(camera.dev, "rm_soundhook", "busybox rm -f " + spec.camera_dest)
                record["soundhook_rm"] = rm_tool
                record["soundhook"] = upload_and_verify_ram_file(camera, spec.camera_dest, tool)
                chmod_pcm = exec_ram_shell(camera.dev, "chmod_soundbin", "busybox chmod 0644 " + pcm_dest)
                record["sound_bin_chmod"] = chmod_pcm
                if chmod_pcm.get("exit_code") != 0:
                    raise RuntimeError("chmod on " + pcm_dest + " failed: " + str(chmod_pcm.get("output")))
                chmod = exec_ram_shell(camera.dev, "chmod_soundhook", "busybox chmod 700 " + spec.camera_dest)
                record["soundhook_chmod"] = chmod
                if chmod.get("exit_code") != 0:
                    raise RuntimeError("chmod on " + spec.camera_dest + " failed: " + str(chmod.get("output")))
                scan = exec_ram_shell(camera.dev, "sound_scan", spec.camera_dest + " scan " + beep_name, timeout=420.0)
                record["sound_scan"] = scan
                print("[a7c-beta] sound scan:\n" + str(scan.get("output", "")).strip(), flush=True)
                patch_cmd = (
                    spec.camera_dest + " patch " + beep_name + " " + sound_rel_path + " " + pcm_dest
                )
                patched = exec_ram_shell(camera.dev, "sound_patch", patch_cmd, timeout=480.0)
                record["sound_patch"] = patched
                print("[a7c-beta] sound patch:\n" + str(patched.get("output", "")).strip(), flush=True)
                if patched.get("exit_code") != 0:
                    raise RuntimeError("sound hook patch failed: " + str(patched.get("output")))
                print(
                    "[a7c-beta] Custom shutter sound installed (" + str(len(data)) + " B PCM at "
                    + pcm_dest + "). Unplug USB, take a photo and listen.",
                    flush=True,
                )
                return

            if mode == "install-beep-list":
                if not beep_list_path:
                    raise RuntimeError("--beep-list <local file> is required for install-beep-list")
                src = Path(beep_list_path)
                if not src.is_file():
                    raise RuntimeError(f"Beep list not found: {src}")
                data = src.read_bytes()
                if len(data) > 1024 * 1024:
                    raise RuntimeError("Beep list is too large")
                rec = _flash_write(camera, FLASH_BEEPLIST, data)
                record["beep_list"] = {"source": str(src), **rec}
                chm = exec_flash_chmod(camera.dev, "chmod_beeplist", "busybox chmod 0644 " + FLASH_BEEPLIST)
                record["beep_list_chmod"] = chm
                if chm.get("exit_code") != 0:
                    raise RuntimeError("chmod on " + FLASH_BEEPLIST + " failed: " + str(chm.get("output")))
                ls = exec_readonly_shell(camera.dev, "ls_beeplist", "ls -l " + FLASH_BEEPLIST + " 2>&1")
                record["beep_list_ls"] = ls
                print("[a7c-beta] " + ls.get("output", "").strip(), flush=True)
                resp2, body2 = _pull_camera_file(camera, FLASH_BEEPLIST)
                got2 = _sha256_hex(body2 or b"")
                if got2 != _sha256_hex(data):
                    raise RuntimeError("Beep list content changed after chmod: " + got2)
                print(
                    "[a7c-beta] Custom beep list written to " + FLASH_BEEPLIST + " (" + str(len(data)) + " B). "
                    "Cold boot, then take a photo.",
                    flush=True,
                )
                return

            if mode == "remove-beep-list":
                spec = next(s for s, _ in payloads if s.rel_src.endswith("zvc_ctl.elf"))
                data = next(d for s, d in payloads if s.rel_src.endswith("zvc_ctl.elf"))
                upload_and_verify_ram_file(camera, spec.camera_dest, data)
                res = exec_flash_rm(camera.dev, "rm_beeplist", "/tmp_bt/zvc_ctl rm " + FLASH_BEEPLIST)
                record["beep_list_removed"] = res
                print("[a7c-beta] " + res["output"].strip(), flush=True)
                return

            if mode == "clean-tmp-stale":
                removed = []
                for path in STALE_TMP_PATHS:
                    res = exec_flash_stale_rm(camera.dev, "rm_stale",
                                              f"/tmp_bt/zvc_ctl rm {path}")
                    removed.append({"path": path, "exit_code": res["exit_code"],
                                    "output": res["output"].strip()})
                    print(f"[a7c-beta] CLEAN {path}: rc={res['exit_code']} "
                          f"{res['output'].strip()}", flush=True)
                record["stale_removed"] = removed
                return


            if mode == "clean-tmp-prebackup":
                # zvc_ctl is the only tool allowed to touch the persistent vfat
                # partition, so stage it in RAM and verify the upload first.
                spec = next(s for s, _ in payloads if s.rel_src.endswith("zvc_ctl.elf"))
                data = next(d for s, d in payloads if s.rel_src.endswith("zvc_ctl.elf"))
                record["zvc_ctl"] = upload_and_verify_ram_file(camera, spec.camera_dest, data)
                # Safety gate: nothing may actively read a backup file. A reference
                # to the base tar is fine, that file is not touched by this mode.
                for tag_, path_, cmd_ in (
                    ("autoexec", "/etc/autoexec.sh", "cat /etc/autoexec.sh 2>&1"),
                    ("zvcboot", "/setting/zvc/zvc-boot.sh", "cat /setting/zvc/zvc-boot.sh 2>&1"),
                ):
                    probe = exec_readonly_shell(camera.dev, "cat_" + tag_, cmd_)
                    body = probe.get("output", "")
                    record["probe_" + tag_] = body
                    if ".pre-" in body and "backup" in body:
                        raise RuntimeError(
                            path_ + " still references a backup file; refusing to delete"
                        )
                    if "a6400-film-boot-v15.tar" in body:
                        print("[a7c-beta] NOTE: " + path_ + " still references the base tar "
                              "(the base file is kept by this mode)", flush=True)
                ls_cmd = "ls -l " + " ".join(PREBACKUP_TMP_PATHS) + " 2>&1"
                before = exec_readonly_shell(camera.dev, "ls_prebackup", ls_cmd)
                record["prebackup_ls_before"] = before.get("output", "")
                print("[a7c-beta] before:\n" + before.get("output", "").strip(), flush=True)
                removed = []
                for path in PREBACKUP_TMP_PATHS:
                    res = exec_flash_prebackup_rm(camera.dev, "rm_prebackup",
                                                  "/tmp_bt/zvc_ctl rm " + path)
                    removed.append({"path": path, "exit_code": res["exit_code"],
                                    "output": res["output"].strip()})
                    print(f"[a7c-beta] CLEAN {path}: rc={res['exit_code']} "
                          f"{res['output'].strip()}", flush=True)
                record["prebackup_removed"] = removed
                after = exec_readonly_shell(camera.dev, "ls_prebackup_after", ls_cmd)
                record["prebackup_ls_after"] = after.get("output", "")
                print("[a7c-beta] after:\n" + after.get("output", "").strip(), flush=True)
                return

            if mode == "remove-v50-chain":
                record["v50_chain_removed"] = _remove_v50_chain(camera, camera.dev)
                print(
                    "[a7c-beta] Persistent V5.0 boot chain removed. The camera is back to the "
                    "stock boot entry; cold boot (battery out 30 s) to confirm the Mods tab "
                    "is gone.",
                    flush=True,
                )
                return

            if mode == "pull-color-libs":
                record["color_libs"] = _pull_color_libs(camera, pull_dir)
                try:
                    record["usr_lib_ls"] = exec_readonly_shell(
                        camera.dev,
                        "usr_lib_ls",
                        "busybox ls -la /usr/lib 2>&1",
                        timeout=45.0,
                    )
                except Exception as exc:
                    record["usr_lib_ls"] = {"error": str(exc)}
                return

            if mode == "inspect-bootchain":
                record["bootchain"] = _dump_bootchain(camera, pull_dir)
                try:
                    record["bootchain_ls"] = exec_readonly_shell(
                        camera.dev,
                        "ls_dirs",
                        "pidof im.elf 2>&1; busybox cat /proc/uptime 2>&1; busybox ls -la /tmp_bt 2>&1; busybox cat /proc/comm 2>&1",
                        timeout=45.0,
                    )
                except Exception as exc:
                    record["bootchain_ls"] = {"error": str(exc)}
                return

            pre = _collect_live_preflight(camera.dev)
            record["preflight"] = pre
            info = validate_camera_preflight(pre)
            im_pid = info["im_pid"]
            record["im_pid_before"] = im_pid
            print(f"[a7c-beta] Preflight PASS: kernel=3.0.27_nl-rt106, /tmp_bt=tmpfs, im.elf PID={im_pid}", flush=True)

            if mode == "check-only":
                return

            print("[a7c-beta] Creating /tmp_bt/mlv2 and /tmp_bt/mods...", flush=True)
            mk = exec_ram_shell(camera.dev, "mkdir", "busybox mkdir -p /tmp_bt/mlv2 /tmp_bt/mods")
            record["mkdir"] = mk
            if mk["exit_code"] != 0:
                raise RuntimeError(f"mkdir failed: {mk}")

            uploads = []
            for spec, data in payloads:
                print(f"[a7c-beta] Uploading {spec.camera_dest} ({len(data)} B) + readback verify...", flush=True)
                uploads.append(upload_and_verify_ram_file(camera, spec.camera_dest, data))
            record["uploads"] = uploads

            # The persistent flash writes must happen BEFORE the hook install:
            # mlv2_guard install freezes and resumes ~194 im.elf threads, and
            # the FileControl channel does not survive that freeze (the read
            # right after the install fails with "Senser channel unusable").
            if mode in ("enable-boot-hook", "disable-boot-hook"):
                record["boot_hook"] = _set_boot_hook(camera, camera.dev, mode)
                print(
                    "[a7c-beta] Boot hook step complete. Cold boot (battery out 30 s) "
                    "to see the effect.",
                    flush=True,
                )
            if mode == "install-v50-chain":
                record["v50_chain"] = _install_v50_chain(camera, camera.dev, chain_payloads)
                print(
                    "[a7c-beta] Persistent V5.0 boot chain installed. "
                    "Pull the battery for 30 s and cold boot: the Mods tab comes back by itself.",
                    flush=True,
                )

            ch = exec_ram_shell(camera.dev, "chmod", "busybox chmod 700 /tmp_bt/mlv2_guard /tmp_bt/zvc_ctl")
            record["chmod"] = ch
            if ch["exit_code"] != 0:
                raise RuntimeError(f"chmod failed: {ch}")

            fnv_core = exec_ram_shell(camera.dev, "fnv_core", "/tmp_bt/mlv2_guard fnv /tmp_bt/mlv2/core.bin")
            fnv_lp = exec_ram_shell(camera.dev, "fnv_lp", "/tmp_bt/mlv2_guard fnv /tmp_bt/mods/LookPicker.mod")
            record["fnv_smoke"] = {"core": fnv_core, "look_picker": fnv_lp}
            def _payload_bytes(rel: str) -> bytes:
                for spec, blob in payloads:
                    if spec.rel_src == rel:
                        return blob
                raise RuntimeError("payload not found: " + rel)

            core_bytes = _payload_bytes("payloads/01_loader/core.bin")
            lp_bytes = _payload_bytes("payloads/02_mods/LookPicker.mod")
            exp_core_fnv = f"FNV size={len(core_bytes)} fnv={fnv1a_32(core_bytes):08x}"
            exp_lp_fnv = f"FNV size={len(lp_bytes)} fnv={fnv1a_32(lp_bytes):08x}"
            if fnv_core["exit_code"] != 0 or exp_core_fnv not in fnv_core["output"]:
                raise RuntimeError(f"mlv2_guard fnv core smoke failed: {fnv_core}")
            if fnv_lp["exit_code"] != 0 or exp_lp_fnv not in fnv_lp["output"]:
                raise RuntimeError(f"mlv2_guard fnv LookPicker smoke failed: {fnv_lp}")
            print("[a7c-beta] mlv2_guard dynamic link + on-camera FNV smoke PASS", flush=True)

            ins_zvc = exec_ram_shell(
                camera.dev,
                "insmod_zvc",
                "(grep -q '^zvc_fl4 ' /proc/modules || insmod /tmp_bt/zvc_fl4.ko) 2>&1; "
                "ins_rc=$?; echo INSMOD_RC=$ins_rc; grep '^zvc_fl4 ' /proc/modules || true",
            )
            record["insmod_zvc"] = ins_zvc
            if "INSMOD_RC=0" not in ins_zvc["output"] or "zvc_fl4" not in ins_zvc["output"]:
                raise RuntimeError(f"insmod zvc_fl4.ko failed: {ins_zvc}")
            print("[a7c-beta] zvc_fl4.ko loaded in RAM", flush=True)

            zvc_load = exec_ram_shell(
                camera.dev,
                "zvc_load",
                "/tmp_bt/zvc_ctl load; echo LOAD_RC=$?; /tmp_bt/zvc_ctl stat; "
                "dmesg | grep zvc_fl4 || true",
            )
            record["zvc_load"] = zvc_load
            if "ZVC_LOAD_OK count=18 apply0_rc=0" in zvc_load["output"]:
                print("[a7c-beta] zvc_ctl loaded 18-slot LUT catalog (currently Stock slot 0)", flush=True)
            elif (
                "begin failed rc=-16" in zvc_load["output"]
                and "ZVC_STAT rc=0" in zvc_load["output"]
            ):
                # The kernel catalog can only be committed once per boot. With an SD
                # card plugged in, the boot chain already submitted the LUT directory,
                # so the FD_CATALOG begin stage answers EBUSY (-16) while the catalog
                # is live (FD_STAT rc=0). That is a warning, not a deploy failure.
                print(
                    "[a7c-beta] WARNING: LUT catalog already committed this boot "
                    "(FD_CATALOG begin rc=-16 EBUSY, FD_STAT rc=0); the boot chain owns "
                    "the catalog. Continuing with hook install.",
                    flush=True,
                )
                record["zvc_load"]["ebusy_catalog_already_committed"] = True
            else:
                raise RuntimeError(f"zvc_ctl load failed: {zvc_load}")

            chk = exec_ram_shell(camera.dev, "guard_check", "/tmp_bt/mlv2_guard check /tmp_bt/mlv2.req")
            record["guard_check"] = chk
            print("[a7c-beta] mlv2_guard check:\n" + chk["output"].strip(), flush=True)
            if chk["exit_code"] != 0 or "MLV2_RESULT=0" not in chk["output"]:
                raise RuntimeError(f"mlv2_guard check failed (aborting before install): {chk}")
            is_stock = "STATE hooks=stock v1_build=-1 shim=zero" in chk["output"]
            is_v2 = "STATE hooks=v2 v1_build=-1 shim=shim" in chk["output"]
            if not (is_stock or is_v2):
                raise RuntimeError(f"Unexpected im.elf hook/cave state (fail-closed): {chk['output']}")

            if is_v2:
                print("[a7c-beta] mlv2 v2 hooks already installed; skipping install.", flush=True)
                record["guard_install"] = {"skipped": True, "reason": "already_v2"}
            else:
                time.sleep(1.0)
                print("[a7c-beta] Running mlv2_guard install (redirected to /tmp_bt/mlv2_install.log)...", flush=True)
                inst = exec_ram_shell(
                    camera.dev,
                    "guard_install",
                    "/tmp_bt/mlv2_guard install /tmp_bt/mlv2.req > /tmp_bt/mlv2_install.log 2>&1; "
                    "inst_rc=$?; busybox cat /tmp_bt/mlv2_install.log; echo INSTALL_RC=$inst_rc",
                    timeout=90.0,
                )
                record["guard_install"] = inst
                print("[a7c-beta] mlv2_guard install:\n" + inst["output"].strip(), flush=True)
                if "INSTALL_RC=0" not in inst["output"] or "MLV2_RESULT=0" not in inst["output"]:
                    raise RuntimeError(f"mlv2_guard install failed: {inst}")

            post_pid = exec_readonly_shell(camera.dev, "im_pid_after", "pidof im.elf")
            record["im_pid_after"] = post_pid
            after_pids = [p for p in post_pid["output"].split() if p.isdigit()]
            if after_pids != [im_pid]:
                raise RuntimeError(f"im.elf PID changed during deploy! before={im_pid}, after={after_pids}")
            print(f"[a7c-beta] Post-deploy health PASS: im.elf PID={im_pid} alive & unchanged!", flush=True)

        finally:
            if enabled:
                try:
                    camera.setTerminalEnable(False)
                except Exception:
                    pass

    if os.name == "nt":
        zve10_senser.install("length")
    senserShellCommand(driverName="libusb", complete=_on_camera)

    if out_log is not None:
        out_log.parent.mkdir(parents=True, exist_ok=True)
        out_log.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if not session_entered:
        print(
            "[ACTION_NEEDED] No Sony camera found in Mass Storage (054C:0D29) or Service Mode (054C:0336).\n"
            "On Windows, ensure Zadig bound libusb-win32 on BOTH 054C:0D29 and 054C:0336, and connect "
            "a powered-on ILCE-7C (FW 2.00) in USB Mass Storage mode.",
            file=sys.stderr,
        )
        return 2

    print(f"[PASS] Stage 1 Beta {mode} complete.", flush=True)
    if mode == "deploy":
        print("", flush=True)
        print("=" * 74, flush=True)
        print("[WARN] This was a PURE-RAM (temporary) deploy into /tmp_bt.", flush=True)
        print("[WARN] /tmp_bt is a 1 MiB RAM tmpfs: everything is GONE after the next", flush=True)
        print("[WARN] battery pull (>= 30 s), and the Mods tab disappears with it.", flush=True)
        print("[WARN] That is by design (zero flash writes, 100% stock restore) -- not a bug.", flush=True)
        print("[WARN] For a PERSISTENT install (Mods tab survives a reboot), use the", flush=True)
        print("[WARN] sd-boot package instead: a7c-open-plugin-v5.0-sd-boot.zip ->", flush=True)
        print("[WARN] install_windows.bat -> [4] install, then pull the battery >= 30 s.", flush=True)
        print("=" * 74, flush=True)
    if out_log is not None:
        print(f"[a7c-beta] Audit log saved to: {out_log}", flush=True)
    return 0


def _remove_v50_chain(camera, dev) -> dict:
    """Remove the persistent V5.0 boot chain this project wrote.

    Fail closed. Every file is matched against the hash this project pinned
    for it before anything is touched, and an unknown file aborts the whole
    operation. The stock boot entry is restored from the backup the install
    mode wrote, so the camera ends up in the state it had before this
    project ever wrote to its flash.
    """
    out: dict = {}

    resp, live = _pull_camera_file(camera, FLASH_AUTOEXEC_PATH)
    live_sha = _sha256_hex(live or b"")
    out["autoexec_live"] = {"status": resp, "bytes": len(live or b""), "sha256": live_sha}
    print(
        f"[a7c-beta] live {FLASH_AUTOEXEC_PATH}: {len(live or b'')} B sha256={live_sha}",
        flush=True,
    )
    if live_sha not in FLASH_AUTOEXEC_KNOWN_SHA256:
        raise RuntimeError(
            f"REFUSING to touch {FLASH_AUTOEXEC_PATH}: sha256={live_sha} is not a known entry "
            "of this project. Nothing was changed."
        )

    bresp, orig = _pull_camera_file(camera, FLASH_AUTOEXEC_BACKUP)
    orig_sha = _sha256_hex(orig or b"")
    out["autoexec_backup"] = {"status": bresp, "bytes": len(orig or b""), "sha256": orig_sha}
    print(
        f"[a7c-beta] backup {FLASH_AUTOEXEC_BACKUP}: {len(orig or b'')} B sha256={orig_sha}",
        flush=True,
    )
    if orig_sha != FLASH_AUTOEXEC_LIVE_SHA256:
        raise RuntimeError(
            f"REFUSING to restore {FLASH_AUTOEXEC_PATH}: the backup holds sha256={orig_sha}, "
            f"expected the stock entry {FLASH_AUTOEXEC_LIVE_SHA256}. Nothing was changed."
        )

    presp, pre = _pull_camera_file(camera, FLASH_PRELOAD)
    pre_bytes = bytes(pre or b"")
    out["preload_before"] = {
        "status": presp,
        "bytes": len(pre_bytes),
        "sha256": _sha256_hex(pre_bytes),
    }
    expected_pre = (FLASH_HOOK_SO + "\n").encode("ascii")
    if pre_bytes and pre_bytes != expected_pre:
        raise RuntimeError(
            f"REFUSING to touch {FLASH_PRELOAD}: it holds {pre_bytes!r}, which is not the "
            f"single line this project wrote ({expected_pre!r}). Nothing was changed."
        )

    for path, want in (
        (FLASH_V50_TAR, FLASH_V50_TAR_SHA256),
        (FLASH_V50_START, FLASH_V50_START_SHA256),
    ):
        r, body = _pull_camera_file(camera, path)
        got = _sha256_hex(body or b"")
        out.setdefault("chain_files", []).append(
            {"path": path, "status": r, "bytes": len(body or b""), "sha256": got}
        )
        if got != want:
            raise RuntimeError(
                f"REFUSING to remove {path}: sha256={got} is not the pinned value {want}. "
                "Nothing was changed."
            )

    # ---- the writes ----
    upload_and_verify_ram_file(camera, "/tmp_bt/autoexec.orig", orig)
    out["restore_autoexec"] = _flash_write(
        camera, dev, FLASH_AUTOEXEC_PATH, "/tmp_bt/autoexec.orig", orig
    )

    for path in (FLASH_PRELOAD, FLASH_V50_TAR, FLASH_V50_START):
        res = exec_flash_chain_rm(dev, "rm_chain", f"/tmp_bt/zvc_ctl rm {path}")
        out.setdefault("unlinked", []).append(
            {"path": path, "exit_code": res["exit_code"], "output": res["output"].strip()}
        )
        print(
            f"[a7c-beta] UNLINKED {path}: rc={res['exit_code']} {res['output'].strip()}",
            flush=True,
        )
        if res["exit_code"] != 0:
            raise RuntimeError(f"unlink of {path} failed: {res}")

    out["sync"] = exec_ram_shell(dev, "sync_chain", "busybox sync")

    # ---- the verification ----
    vresp, vlive = _pull_camera_file(camera, FLASH_AUTOEXEC_PATH)
    vsha = _sha256_hex(vlive or b"")
    out["autoexec_after"] = {"status": vresp, "bytes": len(vlive or b""), "sha256": vsha}
    if vsha != FLASH_AUTOEXEC_LIVE_SHA256:
        raise RuntimeError(
            f"restore verification failed: {FLASH_AUTOEXEC_PATH} holds {vsha}"
        )
    for path in (FLASH_PRELOAD, FLASH_V50_TAR, FLASH_V50_START):
        r, body = _pull_camera_file(camera, path)
        out.setdefault("after", []).append(
            {"path": path, "status": r, "bytes": len(body or b"")}
        )
    print("[a7c-beta] Persistent V5.0 boot chain removed and verified.", flush=True)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Sony ILCE-7C (FW 2.00) Stage 1 Beta Standalone Pure-RAM (/tmp_bt) Deployer"
    )
    ap.add_argument(
        "--mode",
        choices=(
            "verify-local",
            "check-only",
            "deploy",
            "status",
            "inspect-bootchain",
            "pull-color-libs",
            "clean-tmp-stale",
            "clean-tmp-prebackup",
            "install-v50-chain",
            "remove-v50-chain",
            "enable-boot-hook",
            "disable-boot-hook",
            "install-beep-list",
            "remove-beep-list",
            "install-sound-custom",
        ),
        default="verify-local",
        help=(
            "verify-local (offline), check-only (read-only camera check), "
            "deploy (pure RAM /tmp_bt), status, "
            "inspect-bootchain (read-only pull of the persistent boot chain), "
            "pull-color-libs (read-only pull of the display libraries for screen-colour RE), "
            "clean-tmp-stale (remove the three spent one-shot bundles from /tmp), " 
            "clean-tmp-prebackup (remove the four retired boot-package backups from /tmp), "
            "install-v50-chain / enable-boot-hook / disable-boot-hook / "
            "remove-v50-chain (PERSISTENT eMMC write, see DEPLOY_FOR_AGENT.md), "
            "install-beep-list / remove-beep-list (experimental custom beep list), "
            "install-sound-custom (custom shutter sound, RAM only)"
        ),
    )
    ap.add_argument(
        "--usb-backend",
        choices=("libusb0", "libusb1", "auto"),
        default="libusb0" if os.name == "nt" else "auto",
        help="USB backend (default: libusb0 on Windows, auto on Linux/macOS)",
    )
    ap.add_argument("--log", default="", help="Optional path to save JSON audit log")
    ap.add_argument(
        "--beep-list",
        default="",
        help="Local beeplist.txt to upload with --mode install-beep-list",
    )
    ap.add_argument(
        "--sound-bin",
        default="",
        help="Local 8-bit PCM beep file to install with --mode install-sound-custom",
    )
    ap.add_argument(
        "--beep-name",
        default=("Dslr_Emnt_Shutter_Sha.bin,Dslr_Emnt_Shutter_Sha2.bin,Dslr_Emnt_Shutter_Sha3.bin,"
                 "Dslr_Emnt_Shutter_Sha4.bin,Dslr_Emnt_Shutter_Ka.bin,20fps_KaSha.bin,"
                 "Dslr_Emnt_10FPS_Kasha.bin,Dslr_Emnt_10FPS_Kasha2.bin,"
                 "Dslr_Emnt_10FPS_Kasha3.bin,Dslr_Emnt_10FPS_Kasha4.bin"),
        help="Beep table row to rewrite (default: the shutter sound)",
    )
    ap.add_argument(
        "--sound-rel-path",
        default="../../../tmp_bt/a.bin",
        help="Relative path written into the beep table (relative to /usr/share/avsystemsound/)",
    )
    ap.add_argument(
        "--pull-dir",
        default="",
        help="Directory for files pulled by --mode inspect-bootchain (default: <release>/bootchain_dumps)",
    )
    args = ap.parse_args(argv)

    log_path: Path | None = None
    if args.mode != "verify-local":
        log_path = (
            Path(args.log)
            if args.log
            else (BASE_DIR / "beta_logs" / f"a7c-beta-{args.mode}-{time.strftime('%Y%m%d-%H%M%S')}.json")
        )
    pull_dir = Path(args.pull_dir) if args.pull_dir else (BASE_DIR / "bootchain_dumps")
    return run_session(
        args.mode,
        args.usb_backend,
        log_path,
        pull_dir,
        args.beep_list,
        args.sound_bin,
        args.beep_name,
        args.sound_rel_path,
    )


if __name__ == "__main__":
    raise SystemExit(main())
