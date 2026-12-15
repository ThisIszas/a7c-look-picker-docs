#!/usr/bin/env python3
"""Sony ILCE-7C (FW 2.00 / 39119_05.2021111501) Stage 1.4 Pure-RAM (--no-autostart) Deployer.

Strictly enforces AGENTS.md Redlines 1, 2, 3, 4, 5:
  - Pure RAM only: writes ONLY to /tmp_bt (verified 1024 KiB tmpfs), ZERO writes to
    /usr, /system, /tmp (persistent eMMC!), /setting, /etc/ld.so.preload, or flash.
  - Double /version.txt == 39119_05.2021111501 lock (fail-closed).
  - Exact host-side SHA-256 + byte-length lock on all 7 verified Stage 1 artifacts
    (total 147,176 B = 143.7 KiB <= 256 KiB budget).
  - Single persistent, single-threaded USB Service Mode session (libusb-win32 + length framing).
  - Byte-for-byte FileControl READ verification after every FileControl WRITE to /tmp_bt.
  - Smoke-tests mlv2_guard dynamic linking (`fnv`) and read-only `mlv2_guard check` (zero freeze)
    before running `mlv2_guard install` with stdout redirected to /tmp_bt/mlv2_install.log
    (eliminating any PTY deadlock while im.elf threads are briefly frozen).
  - Never creates /tmp_bt/mlv2/qemu-flush-cpu01 on real Cortex-A5 hardware.
  - 100% reversible by removing battery for >= 30s (cold boot restores stock FW 2.00).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import a7c_stage0 as s0  # noqa: E402

ROOT = s0.ROOT
MAX_TOTAL_RAM_BYTES = 256 * 1024  # Hard cap well below 1024 KiB /tmp_bt tmpfs
RAM_DEST_RE = re.compile(r"^/tmp_bt(?:/(?:mlv2|mods))?/[A-Za-z0-9._-]+$")

# Commands allowed during deploy must never touch persistent partitions, flash, or high-risk devices.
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
    re.compile(r"\bmount\b"),
    re.compile(r"\bumount\b"),
    re.compile(r"\bremount\b"),
    re.compile(r"\bdd\b"),
    re.compile(r"\brmmod\b"),
    re.compile(r"\breboot\b"),
    re.compile(r"\bpoweroff\b"),
    re.compile(r"\bhalt\b"),
    re.compile(r"\bexit\b"),
    re.compile(r"qemu-flush-cpu01"),
    re.compile(r"ld\.so\.preload"),
    re.compile(r"zvc-boot"),
)


@dataclass(frozen=True)
class ArtifactSpec:
    rel_src: str
    camera_dest: str
    mode: str
    expected_bytes: int
    expected_sha256: str


# Authoritative Stage 1.1-1.3 all-green verified artifact manifest (2026-12-02).
STAGE1_ARTIFACTS: tuple[ArtifactSpec, ...] = (
    ArtifactSpec(
        rel_src=".lab/builds/mlv2-a7c/mlv2_guard_compact.elf",
        camera_dest="/tmp_bt/mlv2_guard",
        mode="700",
        expected_bytes=13412,
        expected_sha256="f31dd44b4998af4787d807fc737c4656eec2463ab20742797ddf2be9459ca5b5",
    ),
    ArtifactSpec(
        rel_src=".lab/builds/mlv2-a7c/mlv2.req",
        camera_dest="/tmp_bt/mlv2.req",
        mode="644",
        expected_bytes=1216,
        expected_sha256="23f74f817ac28849152af504a07794454b62639f2e7d75f72bb54fa6a1a0c9eb",
    ),
    ArtifactSpec(
        rel_src=".lab/builds/mlv2-a7c/core.bin",
        camera_dest="/tmp_bt/mlv2/core.bin",
        mode="644",
        expected_bytes=10736,
        expected_sha256="b03e908bbf18b308eefd5c5c47ba4fc6fb58222fa98fcffc993cda5d3dfef841",
    ),
    ArtifactSpec(
        rel_src=".lab/builds/mtf-a7c/MenuTouchFull.mod",
        camera_dest="/tmp_bt/mods/MenuTouchFull.mod",
        mode="644",
        expected_bytes=5104,
        expected_sha256="2737a87ff12e72cd8436384da0f1ed60081822b7fde71b9834fdf29b93c65e2e",
    ),
    ArtifactSpec(
        rel_src=".lab/builds/look-a7c/LookPicker.mod",
        camera_dest="/tmp_bt/mods/LookPicker.mod",
        mode="644",
        expected_bytes=62988,
        expected_sha256="98bbd5ca9f86ea3371e06097e3d9a248714c8ed548eb6c9499f42d87fef33b2d",
    ),
    ArtifactSpec(
        rel_src="refs/a7c-look-picker/vendor/zvc_fl4.ko",
        camera_dest="/tmp_bt/zvc_fl4.ko",
        mode="644",
        expected_bytes=14252,
        expected_sha256="cc8bc5de7c0db6a613d11c8b2556f6ad621f3a865814607bc5153db853649963",
    ),
    ArtifactSpec(
        rel_src=".lab/builds/look-a7c/zvc_ctl.elf",
        camera_dest="/tmp_bt/zvc_ctl",
        mode="700",
        expected_bytes=39468,
        expected_sha256="2cbdfe74076db68873080b25b2cbf77988307d5fd372ee1e70e546bb0fc14c54",
    ),
)


def fnv1a_32(data: bytes) -> int:
    h = 2166136261
    for b in data:
        h = ((h ^ b) * 16777619) & 0xFFFFFFFF
    return h


def validate_ram_dest(dest: str) -> None:
    if not isinstance(dest, str) or not RAM_DEST_RE.fullmatch(dest):
        raise ValueError(f"Destination path {dest!r} is outside strict /tmp_bt RAM allowlist")
    if any(seg in ("", ".", "..") for seg in dest.lstrip("/").split("/")):
        raise ValueError(f"Unsafe path segments in {dest!r}")


def validate_ram_command(cmd: str) -> None:
    for pat in FORBIDDEN_DEPLOY_PATTERNS:
        if pat.search(cmd):
            raise ValueError(f"Blocked forbidden deploy command matching {pat.pattern!r}: {cmd!r}")


def load_and_verify_local_artifacts(root: Path = ROOT) -> list[tuple[ArtifactSpec, bytes]]:
    loaded: list[tuple[ArtifactSpec, bytes]] = []
    total = 0
    for spec in STAGE1_ARTIFACTS:
        validate_ram_dest(spec.camera_dest)
        path = root / spec.rel_src
        if not path.is_file():
            raise FileNotFoundError(f"Missing verified Stage 1 artifact: {path}")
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
        raise RuntimeError(f"Total RAM payload {total} exceeds hard limit {MAX_TOTAL_RAM_BYTES}")
    return loaded


def exec_ram_shell(dev, tag: str, cmd: str, timeout: float = 60.0) -> dict:
    """Execute one bounded /tmp_bt RAM-only ash command using echo markers."""
    validate_ram_command(cmd)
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
        if len(raw) > s0.TERMINAL_OUTPUT_LIMIT:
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


def validate_camera_preflight(preflight: dict[str, dict]) -> dict:
    """Fail closed unless live camera matches pure stock ILCE-7C FW 2.00 + /tmp_bt tmpfs."""
    kver = preflight["proc_version"]["output"]
    if s0.EXPECTED_KERNEL_SUBSTR not in kver:
        raise RuntimeError(f"Kernel mismatch: expected {s0.EXPECTED_KERNEL_SUBSTR!r}, got {kver!r}")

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
    """Upload one file into /tmp_bt via FileControl WRITE and verify byte-for-byte via READ."""
    validate_ram_dest(dest)
    camera.writeFile(dest, data)
    resp, readback = s0.read_path_filecontrol(camera, dest)
    if resp not in (0, 1) or readback is None:
        raise RuntimeError(f"FileControl READ verification failed for {dest}: status={resp!r}")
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


def _collect_live_preflight(dev) -> dict[str, dict]:
    out = {
        "proc_version": s0.exec_readonly_shell(dev, "proc_version", "busybox cat /proc/version"),
        "proc_mounts": s0.exec_readonly_shell(dev, "proc_mounts", "busybox cat /proc/mounts"),
        "preload_check": s0.exec_readonly_shell(
            dev, "preload_check", "ls -la /etc/ld.so.preload /setting/zvc 2>&1"
        ),
        "im_pid": s0.exec_readonly_shell(dev, "im_pid", "pidof im.elf"),
        "tmp_bt_before": s0.exec_readonly_shell(dev, "tmp_bt_before", "ls -la /tmp_bt 2>&1"),
        "modules_before": s0.exec_readonly_shell(dev, "modules_before", "busybox cat /proc/modules"),
    }
    pids = [p for p in out["im_pid"]["output"].split() if p.isdigit()]
    if len(pids) == 1:
        out["im_maps"] = s0.exec_readonly_shell(dev, "im_maps", f"busybox cat /proc/{pids[0]}/maps")
    else:
        out["im_maps"] = {"tag": "im_maps", "cmd": "", "exit_code": 1, "output": ""}
    return out


def run_session(mode: str, usb_backend: str, out_log: Path) -> int:
    artifacts = load_and_verify_local_artifacts()
    total_bytes = sum(len(d) for _, d in artifacts)
    print(
        f"[stage1.4] Local manifest verified: {len(artifacts)} files, "
        f"{total_bytes} B ({total_bytes / 1024:.1f} KiB) <= 256 KiB",
        flush=True,
    )

    backend_info = s0.configure_libusb(usb_backend)
    print(f"[stage1.4] Mode={mode} USB backend={backend_info}", flush=True)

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
        s0.set_terminal_timeout(camera, 90000)

        ver = s0.verify_a7c_firmware_twice(camera)
        record["version_txt"] = ver.decode("ascii")
        print(f"[stage1.4] /version.txt verified twice == {record['version_txt']}", flush=True)

        enabled = False
        try:
            camera.setTerminalEnable(True)
            enabled = True
            time.sleep(0.8)
            s0._drain_terminal(camera.dev, 0.7)

            pre = _collect_live_preflight(camera.dev)
            record["preflight"] = pre
            info = validate_camera_preflight(pre)
            im_pid = info["im_pid"]
            record["im_pid_before"] = im_pid
            print(f"[stage1.4] Preflight PASS: kernel=3.0.27_nl-rt106, /tmp_bt=tmpfs, im.elf PID={im_pid}", flush=True)

            if mode == "check-only":
                return

            if mode == "status":
                record["status"] = {
                    "im_pid": s0.exec_readonly_shell(camera.dev, "im_pid", "pidof im.elf"),
                    "modules": s0.exec_readonly_shell(camera.dev, "modules", "busybox cat /proc/modules"),
                    "tmp_bt": s0.exec_readonly_shell(
                        camera.dev, "tmp_bt", "ls -la /tmp_bt /tmp_bt/mlv2 /tmp_bt/mods 2>&1"
                    ),
                    "mod_loader_log": s0.exec_readonly_shell(
                        camera.dev, "mod_loader_log", "busybox cat /tmp_bt/mods/mod_loader.log 2>&1"
                    ),
                    "look_picker_log": s0.exec_readonly_shell(
                        camera.dev, "look_picker_log", "busybox cat /tmp_bt/mods/look_picker.log 2>&1"
                    ),
                    "zvc_stat": s0.exec_readonly_shell(camera.dev, "zvc_stat", "/tmp_bt/zvc_ctl stat 2>&1"),
                    "dmesg_zvc": s0.exec_readonly_shell(
                        camera.dev, "dmesg_zvc", "dmesg | grep zvc_fl4 2>&1"
                    ),
                }
                return

            # --- Pure-RAM deploy strictly under /tmp_bt ---
            print("[stage1.4] Creating /tmp_bt/mlv2 and /tmp_bt/mods...", flush=True)
            mk = exec_ram_shell(camera.dev, "mkdir", "busybox mkdir -p /tmp_bt/mlv2 /tmp_bt/mods")
            record["mkdir"] = mk
            if mk["exit_code"] != 0:
                raise RuntimeError(f"mkdir failed: {mk}")

            # Upload all 7 verified artifacts via FileControl WRITE + byte-for-byte READ verification.
            uploads = []
            for spec, data in artifacts:
                print(
                    f"[stage1.4] Uploading {spec.camera_dest} ({len(data)} B) + readback verify...",
                    flush=True,
                )
                u = upload_and_verify_ram_file(camera, spec.camera_dest, data)
                uploads.append(u)
            record["uploads"] = uploads

            ch = exec_ram_shell(
                camera.dev,
                "chmod",
                "busybox chmod 700 /tmp_bt/mlv2_guard /tmp_bt/zvc_ctl",
            )
            record["chmod"] = ch
            if ch["exit_code"] != 0:
                raise RuntimeError(f"chmod failed: {ch}")

            # Smoke-test mlv2_guard_compact.elf dynamic linking via `fnv` before touching im.elf.
            fnv_core = exec_ram_shell(camera.dev, "fnv_core", "/tmp_bt/mlv2_guard fnv /tmp_bt/mlv2/core.bin")
            fnv_lp = exec_ram_shell(camera.dev, "fnv_lp", "/tmp_bt/mlv2_guard fnv /tmp_bt/mods/LookPicker.mod")
            record["fnv_smoke"] = {"core": fnv_core, "look_picker": fnv_lp}
            exp_core_fnv = f"FNV size={len(artifacts[2][1])} fnv={fnv1a_32(artifacts[2][1]):08x}"
            exp_lp_fnv = f"FNV size={len(artifacts[4][1])} fnv={fnv1a_32(artifacts[4][1]):08x}"
            if fnv_core["exit_code"] != 0 or exp_core_fnv not in fnv_core["output"]:
                raise RuntimeError(f"mlv2_guard fnv core smoke failed: {fnv_core}")
            if fnv_lp["exit_code"] != 0 or exp_lp_fnv not in fnv_lp["output"]:
                raise RuntimeError(f"mlv2_guard fnv LookPicker smoke failed: {fnv_lp}")
            print("[stage1.4] mlv2_guard dynamic link + on-camera FNV smoke PASS", flush=True)

            # Load zvc_fl4.ko + stage 18-slot LUT catalog via zvc_ctl.
            ins_zvc = exec_ram_shell(
                camera.dev,
                "insmod_zvc",
                "(grep -q '^zvc_fl4 ' /proc/modules || insmod /tmp_bt/zvc_fl4.ko) 2>&1; "
                "ins_rc=$?; echo INSMOD_RC=$ins_rc; grep '^zvc_fl4 ' /proc/modules || true",
            )
            record["insmod_zvc"] = ins_zvc
            if "INSMOD_RC=0" not in ins_zvc["output"] or "zvc_fl4" not in ins_zvc["output"]:
                raise RuntimeError(f"insmod zvc_fl4.ko failed: {ins_zvc}")
            print("[stage1.4] zvc_fl4.ko loaded in RAM", flush=True)

            zvc_load = exec_ram_shell(
                camera.dev,
                "zvc_load",
                "/tmp_bt/zvc_ctl load && /tmp_bt/zvc_ctl stat && dmesg | grep zvc_fl4 || true",
            )
            record["zvc_load"] = zvc_load
            if "ZVC_LOAD_OK count=18 apply0_rc=0" not in zvc_load["output"]:
                raise RuntimeError(f"zvc_ctl load failed: {zvc_load}")
            print("[stage1.4] zvc_ctl loaded 18-slot LUT catalog (currently Stock slot 0)", flush=True)

            # Read-only mlv2_guard check (zero freeze) BEFORE install!
            chk = exec_ram_shell(camera.dev, "guard_check", "/tmp_bt/mlv2_guard check /tmp_bt/mlv2.req")
            record["guard_check"] = chk
            print("[stage1.4] mlv2_guard check:\n" + chk["output"].strip(), flush=True)
            if chk["exit_code"] != 0 or "MLV2_RESULT=0" not in chk["output"]:
                raise RuntimeError(f"mlv2_guard check failed (aborting before install): {chk}")
            is_stock = "STATE hooks=stock v1_build=-1 shim=zero" in chk["output"]
            is_v2 = "STATE hooks=v2 v1_build=-1 shim=shim" in chk["output"]
            if not (is_stock or is_v2):
                raise RuntimeError(f"Unexpected im.elf hook/cave state (fail-closed): {chk['output']}")

            if is_v2:
                print("[stage1.4] mlv2 v2 hooks already installed; skipping install.", flush=True)
                record["guard_install"] = {"skipped": True, "reason": "already_v2"}
            else:
                time.sleep(1.0)
                print("[stage1.4] Running mlv2_guard install (redirected to /tmp_bt/mlv2_install.log)...", flush=True)
                inst = exec_ram_shell(
                    camera.dev,
                    "guard_install",
                    "/tmp_bt/mlv2_guard install /tmp_bt/mlv2.req > /tmp_bt/mlv2_install.log 2>&1; "
                    "inst_rc=$?; busybox cat /tmp_bt/mlv2_install.log; echo INSTALL_RC=$inst_rc",
                    timeout=90.0,
                )
                record["guard_install"] = inst
                print("[stage1.4] mlv2_guard install:\n" + inst["output"].strip(), flush=True)
                if "INSTALL_RC=0" not in inst["output"] or "MLV2_RESULT=0" not in inst["output"]:
                    raise RuntimeError(f"mlv2_guard install failed: {inst}")

            # Final post-install health check (same im.elf PID alive, /tmp_bt inventory).
            post_pid = s0.exec_readonly_shell(camera.dev, "im_pid_after", "pidof im.elf")
            post_ls = s0.exec_readonly_shell(
                camera.dev, "tmp_bt_after", "ls -la /tmp_bt /tmp_bt/mlv2 /tmp_bt/mods 2>&1"
            )
            record["im_pid_after"] = post_pid
            record["tmp_bt_after"] = post_ls
            after_pids = [p for p in post_pid["output"].split() if p.isdigit()]
            if after_pids != [im_pid]:
                raise RuntimeError(f"im.elf PID changed during deploy! before={im_pid}, after={after_pids}")
            print(f"[stage1.4] Post-deploy health PASS: im.elf PID={im_pid} alive & unchanged!", flush=True)
        finally:
            if enabled:
                try:
                    camera.setTerminalEnable(False)
                except Exception:
                    pass

    s0._open_senser_session(_on_camera)

    out_log.parent.mkdir(parents=True, exist_ok=True)
    out_log.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if not session_entered:
        print(
            "[ACTION_NEEDED] Camera not found in Sony Service Mode (054C:0336) or Mass Storage (054C:0D29) "
            "with libusb-win32 bound. Connect powered-on a7C in USB Mass Storage mode.",
            file=sys.stderr,
        )
        return 2

    print(f"[PASS] Stage 1.4 {mode} complete. Audit log saved to {out_log}", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Sony ILCE-7C FW 2.00 Stage 1.4 Pure-RAM (/tmp_bt) Deployer")
    ap.add_argument(
        "--mode",
        choices=("check-only", "deploy", "status"),
        default="check-only",
        help="check-only (zero writes), deploy (pure RAM /tmp_bt), or status (read-only logs)",
    )
    ap.add_argument("--usb-backend", choices=("libusb0", "libusb1", "auto"), default="libusb0")
    ap.add_argument("--log", default="", help="Optional path to save JSON audit log")
    args = ap.parse_args(argv)

    log_path = (
        Path(args.log)
        if args.log
        else (ROOT / ".lab" / "logs" / f"stage1-ram-{args.mode}-{time.strftime('%Y%m%d-%H%M%S')}.json")
    )
    return run_session(args.mode, args.usb_backend, log_path)


if __name__ == "__main__":
    raise SystemExit(main())
