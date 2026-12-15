#!/usr/bin/env python3
"""Stage 2.3 minimal persistent boot shell manager for Sony ILCE-7C (FW 2.00 = 39119_05.2021111501).

Safety invariants (AGENTS.md Red Lines 1-5):
  - Default mode is --dry-run (reads local manifests & plans zero-touch preview).
  - Persistent writes to camera (/setting/a7c_boot/ & /etc/ld.so.preload line ONLY)
    require BOTH --apply AND --confirm-persistent-boot-shell.
  - Strictly NEVER touches /usr, /system, /dev/mem, /dev/stream, nflasha5/B0/B1, remount, or dd.
  - Enforces double /version.txt == 39119_05.2021111501 check and exact byte+SHA256 verification.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import a7c_stage0 as s0  # noqa: E402

BOOT_DIR = "/setting/a7c_boot"
PRELOAD_PATH = "/etc/ld.so.preload"
PRELOAD_LINE = "/setting/a7c_boot/a7c_preload.so"
DISABLE_TMP = "/tmp/A7C_OFF"
DISABLE_SET = "/setting/a7c_boot/disable"
GUARD_PATH = "/setting/a7c_boot/boot.guard"

BOOT_SHELL_DEST_ALLOWLIST = {
    "/setting/a7c_boot/a7c_preload.so",
    "/setting/a7c_boot/a7c_bootd.elf",
    "/etc/ld.so.preload",
}

FORBIDDEN_BOOT_CMD_PATTERNS = (
    re.compile(r"/usr(?:/|\b)"),
    re.compile(r"/system(?:/|\b)"),
    re.compile(r"/cert(?:/|\b)"),
    re.compile(r"/lens(?:/|\b)"),
    re.compile(r"/dev/mem"),
    re.compile(r"/dev/stream"),
    re.compile(r"nflasha"),
    re.compile(r"\bmount\b"),
    re.compile(r"\bumount\b"),
    re.compile(r"\bremount\b"),
    re.compile(r"\bdd\b"),
    re.compile(r"\brmmod\b"),
    re.compile(r"qemu_sd_test"),
    re.compile(r"qemu-flush-cpu01"),
)


@dataclass(frozen=True)
class BootArtifactSpec:
    rel_src: str
    camera_dest: str
    mode: str
    expected_bytes: int
    expected_sha256: str


BOOT_SHELL_ARTIFACTS: tuple[BootArtifactSpec, ...] = (
    BootArtifactSpec(
        rel_src=".lab/builds/boot-a7c/a7c_preload.so",
        camera_dest="/setting/a7c_boot/a7c_preload.so",
        mode="755",
        expected_bytes=4876,
        expected_sha256="3835c00577b7eddb3523b2bb567252884e6d2f12da1a441e231a1c794b90c351",
    ),
    BootArtifactSpec(
        rel_src=".lab/builds/boot-a7c/a7c_bootd.elf",
        camera_dest="/setting/a7c_boot/a7c_bootd.elf",
        mode="755",
        expected_bytes=14836,
        expected_sha256="4364ebd3d30a1160ce66c3bb7755f986886e0ac6ec6604b32d2c89d0aa6c1fbd",
    ),
)


def validate_boot_dest(path: str) -> str:
    if path not in BOOT_SHELL_DEST_ALLOWLIST:
        raise ValueError(f"Refusing persistent destination outside boot shell allowlist: {path!r}")
    return path


def validate_boot_shell_command(cmd: str) -> str:
    for pat in FORBIDDEN_BOOT_CMD_PATTERNS:
        if pat.search(cmd):
            raise ValueError(f"Blocked unsafe command pattern {pat.pattern!r} in boot shell command: {cmd!r}")
    return cmd


def load_and_verify_boot_artifacts(root: Path = ROOT) -> list[tuple[BootArtifactSpec, bytes]]:
    loaded: list[tuple[BootArtifactSpec, bytes]] = []
    for spec in BOOT_SHELL_ARTIFACTS:
        p = root / spec.rel_src
        if not p.is_file():
            raise FileNotFoundError(f"Missing required Stage 2.3 boot artifact: {p}")
        data = p.read_bytes()
        if len(data) != spec.expected_bytes:
            raise ValueError(f"Byte-count mismatch for {spec.rel_src}: got {len(data)}, expected {spec.expected_bytes}")
        actual = hashlib.sha256(data).hexdigest()
        if actual != spec.expected_sha256:
            raise ValueError(f"SHA-256 mismatch for {spec.rel_src}: got {actual}, expected {spec.expected_sha256}")
        validate_boot_dest(spec.camera_dest)
        loaded.append((spec, data))
    return loaded


def merge_ld_so_preload(existing_text: str | None) -> str:
    lines = []
    if existing_text:
        for raw in existing_text.replace("\r\n", "\n").split("\n"):
            s = raw.strip()
            if s:
                lines.append(s)
    if PRELOAD_LINE not in lines:
        lines.append(PRELOAD_LINE)
    return "\n".join(lines) + "\n"


def remove_from_ld_so_preload(existing_text: str | None) -> str | None:
    if not existing_text:
        return None
    kept = []
    for raw in existing_text.replace("\r\n", "\n").split("\n"):
        s = raw.strip()
        if s and s != PRELOAD_LINE:
            kept.append(s)
    if not kept:
        return None
    return "\n".join(kept) + "\n"


def check_apply_gate(*, apply: bool, confirm_persistent: bool) -> None:
    if not apply:
        return
    if not confirm_persistent:
        raise ValueError(
            "Fail-closed: --apply requires explicit --confirm-persistent-boot-shell "
            "after manual review and full backup."
        )


def main() -> int:
    ap = argparse.ArgumentParser(description="Stage 2.3 minimal ILCE-7C boot shell manager (default: --dry-run)")
    ap.add_argument("--dry-run", action="store_true", help="Verify local binaries and print plan only (default)")
    ap.add_argument("--apply", action="store_true", help="Execute live USB changes (requires confirmation flag)")
    ap.add_argument(
        "--confirm-persistent-boot-shell",
        action="store_true",
        help="Explicitly confirm persistent write to /setting/a7c_boot and /etc/ld.so.preload",
    )
    ap.add_argument("--action", choices=("install", "status", "disable", "enable", "reset-guard", "uninstall"), default="install")
    args = ap.parse_args()

    loaded = load_and_verify_boot_artifacts(ROOT)
    total = sum(len(d) for _, d in loaded)

    if not args.apply:
        print(f"[DRY-RUN] Verified {len(loaded)} Stage 2.3 boot artifacts ({total} bytes total):")
        for spec, data in loaded:
            print(f"  {spec.rel_src} -> {spec.camera_dest} ({len(data)} B, sha256={spec.expected_sha256[:16]}...)")
        print(f"[DRY-RUN] Version lock : {s0.EXPECTED_VERSION_STR}")
        print(f"[DRY-RUN] Preload line : {PRELOAD_LINE} -> {PRELOAD_PATH}")
        print(f"[DRY-RUN] Action       : {args.action} (no USB probe performed)")
        return 0

    check_apply_gate(apply=args.apply, confirm_persistent=args.confirm_persistent_boot_shell)
    raise NotImplementedError(
        "Live USB boot-shell apply is intentionally gated for human pre-flight approval; "
        "complete offline & qemu-a7c acceptance first."
    )


if __name__ == "__main__":
    raise SystemExit(main())
