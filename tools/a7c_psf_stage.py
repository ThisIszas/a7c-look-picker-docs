#!/usr/bin/env python3
"""MIT License - Stage a modified DCV PSF table onto the camera (RAM only).

Route A, second generation.  The pipeline in av-cam.bin reads its
point-spread-function bank from /usr/sabin/dcv_psf_table_still.bin.  Route A
covers that path with a bind mount of a table that lives in RAM, so the
camera never writes a single byte to flash and the overlay disappears on the
next reboot.

How the table gets onto the camera:

  1. the camera's own table is read back through FileControl READ and is
     used as the base, so the staged table always matches the bytes the
     body actually ships with,
  2. the table is written into a tmpfs with ONE FileControl WRITE
     (pFunc 0xff01, cmd 1) - the same call the ZV-E10 toolkit uses for
     /setting/zvc uploads,
  3. if the camera refuses that path, the table is pushed through the
     service shell in octal chunks (busybox printf %b) as a fallback,
  4. the staged file is read back and hashed BEFORE the mount is attempted,
  5. the bind mount is verified twice: through FileControl READ of the
     real /usr path, and through /proc/<im.elf pid>/mounts.

Safety invariants:

  * /version.txt is verified twice and must equal the ILCE-7C FW 2.00
     string, otherwise the tool aborts,
  * the work file must land on a tmpfs (/tmp_network, /tmp_bt).  /tmp on
     this body is persistent eMMC, so it is refused,
  * the stock table in /usr is never modified - it is only covered,
  * --unmount takes the overlay down again.

Usage:
    python tools/a7c_psf_stage.py --confirm-stage-test \
        --kernel lowpass --strength 60 --sigma-x 2.4 --sigma-y 2.4
    python tools/a7c_psf_stage.py --confirm-stage-test --unmount
    python tools/a7c_psf_stage.py --confirm-stage-test \
        --table .lab/dcv_psf/soft_s60.bin
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import a7c_dcv_psf as psf  # noqa: E402
import a7c_stage0 as stage0  # noqa: E402
from a7c_psf_mount_test import PSF_PATH, exec_shell  # noqa: E402

WORK_DIRS = ("/tmp_network", "/tmp_bt")
STAGE_NAME = "psf.bin"
CONFIRM_FLAG = "--confirm-stage-test"
SHELL_CHUNK = 256          # bytes per shell frame in the fallback writer
NEEDED_KIB = 96            # 57,848 bytes plus margin


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------
# work directory
# --------------------------------------------------------------------------

def _df_available_kib(output: str) -> int:
    """Return the available KiB from a 'df -k' line, or -1."""
    for line in reversed([ln for ln in output.splitlines() if ln.strip()]):
        parts = line.split()
        if len(parts) >= 4 and parts[3].isdigit():
            return int(parts[3])
    return -1


def _mount_info(mounts_output: str, path: str) -> dict:
    """Return {fstype, size_kib} for one mount point of /proc/mounts."""
    for line in mounts_output.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[1] == path:
            opts = parts[3]
            m = re.search(r"size=(\d+)k", opts)
            return {"fstype": parts[2], "size_kib": int(m.group(1)) if m else -1}
    return {"fstype": "", "size_kib": -1}


def pick_work_dir(dev) -> tuple:
    """Return (path, report) for the first tmpfs that can hold the table.

    The service shell has no df (not even busybox df), so the capacity comes
    from /proc/mounts and, when available, from 'busybox df -k'.
    """
    mounts = exec_shell(dev, "mounts", "busybox cat /proc/mounts", timeout=25.0)
    mounts_out = mounts.get("output", "")
    tried = []
    for cand in WORK_DIRS:
        tag = "chk_" + cand.strip("/").replace("/", "_")
        res = exec_shell(dev, tag,
                         "test -d %s && echo yes || echo no" % cand, timeout=20.0)
        exists = "yes" in (res.get("output") or "")
        df = exec_shell(dev, "df_" + tag,
                        "busybox df -k %s 2>/dev/null || df -k %s 2>/dev/null || echo no-df"
                        % (cand, cand), timeout=20.0)
        avail = _df_available_kib(df.get("output", ""))
        info = _mount_info(mounts_out, cand)
        entry = {"path": cand, "exists": exists, "fstype": info["fstype"],
                 "size_kib": info["size_kib"], "available_kib": avail}
        tried.append(entry)
        if not exists:
            continue
        if info["fstype"] != "tmpfs":
            continue
        if avail >= NEEDED_KIB or (avail < 0 and info["size_kib"] >= NEEDED_KIB) \
                or (avail < 0 and info["size_kib"] < 0):
            return cand, tried
    return None, tried


# --------------------------------------------------------------------------
# transfer
# --------------------------------------------------------------------------

def write_via_filecontrol(camera, path: str, blob: bytes) -> tuple:
    """One FileControl WRITE (pFunc 0xff01, cmd 1) carries the whole file."""
    try:
        camera.writeFile(path, blob)
        return True, "FileControl WRITE 0xff01/cmd1"
    except Exception as exc:                      # noqa: BLE001 - reported, not raised
        return False, "%s: %s" % (type(exc).__name__, exc)


def write_via_shell(dev, path: str, blob: bytes) -> tuple:
    """Fallback: push the file through the service shell in octal chunks."""
    res = exec_shell(dev, "w_rm", "rm -f %s" % path, timeout=20.0)
    if res["exit_code"] != 0:
        return False, "rm failed: %s" % res["output"].strip()[-200:]
    total = (len(blob) + SHELL_CHUNK - 1) // SHELL_CHUNK
    for idx in range(total):
        part = blob[idx * SHELL_CHUNK:(idx + 1) * SHELL_CHUNK]
        esc = "".join("\\%03o" % b for b in part)
        cmd = "printf '%%b' '%s' >> %s" % (esc, path)
        res = exec_shell(dev, "w%d" % idx, cmd, timeout=30.0)
        if res["exit_code"] != 0:
            return False, ("chunk %d/%d failed: %s"
                           % (idx + 1, total, res["output"].strip()[-200:]))
    return True, "service shell, %d chunks of %d bytes" % (total, SHELL_CHUNK)


# --------------------------------------------------------------------------
# table preparation
# --------------------------------------------------------------------------

def build_table(kernel: str, strength: int, sigma_x: float, sigma_y: float,
                stock_blob: bytes) -> bytes:
    if kernel == "lowpass":
        target = ("lowpass", psf.kernel_lowpass(sigma_x, sigma_y))
    elif kernel == "ring":
        target = ("ring", psf.kernel_ring(1.1, 2.8, 1.6))
    elif kernel == "sharp":
        target = ("sharp", [[1.6]])
    else:
        raise SystemExit("unsupported kernel %r" % kernel)
    return psf.build_table(stock_blob, "blend", target, strength)


def describe(stock_blob: bytes, table_blob: bytes) -> dict:
    stock = psf.parse_table(stock_blob)
    built = psf.parse_table(table_blob)
    changed = sum(1 for a, b in zip(stock["slots"], built["slots"]) if a != b)
    max_delta = max((abs(x - y) for a, b in zip(stock["slots"], built["slots"])
                      for x, y in zip(a, b)), default=0)
    return {
        "changed_slots": changed,
        "total_slots": psf.NUM_SLOTS,
        "max_abs_delta": max_delta,
        "header_identical": built["header"] == stock["header"],
    }


# --------------------------------------------------------------------------
# camera sessions
# --------------------------------------------------------------------------

def run_stage(usb_backend: str, kernel: str, strength: int, sigma_x: float,
              sigma_y: float, table_path: str | None, work: str | None,
              keep_mounted: bool) -> dict:
    backend = stage0.configure_libusb(usb_backend)
    report: dict = {
        "usb_backend": backend,
        "kernel": kernel,
        "strength": strength,
        "sigma_x": sigma_x,
        "sigma_y": sigma_y,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "target_path": PSF_PATH,
        "steps": [],
    }
    entered = False

    def _step(name: str, rc: int, note: str = "") -> None:
        report["steps"].append({"name": name, "rc": rc, "note": note})
        print("[stage] %-20s rc=%d %s" % (name, rc, note), flush=True)

    def _on_camera(camera):
        nonlocal entered
        entered = True
        stage0.set_terminal_timeout(camera, 30000)
        report["version_txt"] = stage0.verify_a7c_firmware_twice(camera).decode("ascii")
        print("[stage] firmware verified twice: %s" % report["version_txt"], flush=True)

        resp, stock = stage0.read_path_filecontrol(camera, PSF_PATH)
        if not stock or len(stock) != psf.TOTAL_BYTES:
            raise RuntimeError("cannot read the stock table: status=%r len=%r"
                               % (resp, len(stock) if stock else 0))
        report["camera_stock_sha256"] = sha(stock)
        report["camera_stock_bytes"] = len(stock)

        if table_path:
            table_blob = Path(table_path).read_bytes()
            if len(table_blob) != psf.TOTAL_BYTES:
                raise RuntimeError("table file is %d bytes, expected %d"
                                   % (len(table_blob), psf.TOTAL_BYTES))
            if table_blob[:psf.HEADER_BYTES] != stock[:psf.HEADER_BYTES]:
                raise RuntimeError("table file header differs from the camera's own header")
            report["source"] = "prebuilt file %s" % table_path
        else:
            table_blob = build_table(kernel, strength, sigma_x, sigma_y, stock)
            report["source"] = "built from the camera's own stock table"
        report.update(describe(stock, table_blob))
        expected = sha(table_blob)
        report["expected_sha256"] = expected

        enabled = False
        try:
            camera.setTerminalEnable(True)
            enabled = True
            time.sleep(0.8)
            stage0._drain_terminal(camera.dev, 0.7)
            dev = camera.dev

            # clean slate: drop an overlay left over from an earlier run
            pre = exec_shell(dev, "pre_umount", "umount %s" % PSF_PATH, timeout=25.0)
            _step("pre_umount", pre["exit_code"], pre["output"].strip()[-120:])

            if work:
                workdir = work
                report["work_dir"] = workdir
            else:
                workdir, tried = pick_work_dir(dev)
                report["work_dirs_tried"] = tried
                if workdir is None:
                    raise RuntimeError("no tmpfs work directory with %d KiB free: %r"
                                       % (NEEDED_KIB, tried))
                report["work_dir"] = workdir
            staged = "%s/%s" % (workdir.rstrip("/"), STAGE_NAME)

            ok, how = write_via_filecontrol(camera, staged, table_blob)
            report["transfer"] = how
            if ok:
                _step("write_filecontrol", 0, how)
            else:
                _step("write_filecontrol", 1, how)
                ok2, how2 = write_via_shell(dev, staged, table_blob)
                report["transfer_fallback"] = how2
                if not ok2:
                    raise RuntimeError("no transfer path worked: %s / %s" % (how, how2))
                _step("write_shell", 0, how2)

            resp2, back = stage0.read_path_filecontrol(camera, staged)
            got = sha(back) if back else None
            report["staged_sha256"] = got
            report["staged_bytes"] = len(back) if back else 0
            if got != expected:
                raise RuntimeError("staged file hash mismatch: %s != %s" % (got, expected))
            _step("staged_readback", 0, "sha256 %s" % got[:16])

            mount = exec_shell(dev, "mount", "mount -o bind %s %s" % (staged, PSF_PATH),
                               timeout=30.0)
            if mount["exit_code"] != 0:
                alt = exec_shell(dev, "mount2", "mount --bind %s %s" % (staged, PSF_PATH),
                                 timeout=30.0)
                if alt["exit_code"] == 0:
                    mount = alt
            report["mount_rc"] = mount["exit_code"]
            report["mount_output"] = mount["output"].strip()
            _step("mount", mount["exit_code"], mount["output"].strip()[-120:])
            if mount["exit_code"] != 0:
                raise RuntimeError("bind mount failed: %s" % mount["output"].strip())

            resp3, mounted = stage0.read_path_filecontrol(camera, PSF_PATH)
            mgot = sha(mounted) if mounted else None
            report["psf_path_sha256"] = mgot
            report["psf_path_matches_staged"] = (mgot == expected)
            _step("psf_path_readback", 0 if mgot == expected else 1, "sha256 %s" % (mgot or "none")[:16])

            im_pid = exec_shell(dev, "im_pid", "pidof im.elf").get("output", "").strip().split()
            im_pid = im_pid[0] if im_pid and im_pid[0].isdigit() else ""
            report["im_pid"] = im_pid
            if im_pid:
                mtab = exec_shell(dev, "im_mounts",
                                  "busybox cat /proc/%s/mounts" % im_pid, timeout=30.0)
                visible = any(PSF_PATH in ln for ln in mtab["output"].splitlines())
                report["visible_in_im_elf"] = visible
                _step("im_elf_mounts", 0 if visible else 1,
                      "overlay visible to im.elf: %s" % visible)

            if not keep_mounted:
                un = exec_shell(dev, "umount", "umount %s" % PSF_PATH, timeout=30.0)
                report["umount_rc"] = un["exit_code"]
                _step("umount", un["exit_code"], un["output"].strip()[-120:])
        finally:
            if enabled:
                try:
                    camera.setTerminalEnable(False)
                except Exception:
                    pass

    stage0._open_senser_session(_on_camera)
    if not entered:
        raise SystemExit("Camera session was not entered.")
    return report


def run_unmount(usb_backend: str) -> dict:
    backend = stage0.configure_libusb(usb_backend)
    report: dict = {"usb_backend": backend, "action": "unmount",
                    "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")}
    entered = False

    def _on_camera(camera):
        nonlocal entered
        entered = True
        stage0.set_terminal_timeout(camera, 30000)
        report["version_txt"] = stage0.verify_a7c_firmware_twice(camera).decode("ascii")
        enabled = False
        try:
            camera.setTerminalEnable(True)
            enabled = True
            time.sleep(0.8)
            stage0._drain_terminal(camera.dev, 0.7)
            res = exec_shell(camera.dev, "umount", "umount %s" % PSF_PATH, timeout=30.0)
            report["umount_rc"] = res["exit_code"]
            report["umount_output"] = res["output"].strip()
            print("[stage] umount rc=%d %s" % (res["exit_code"], report["umount_output"]),
                  flush=True)
        finally:
            if enabled:
                try:
                    camera.setTerminalEnable(False)
                except Exception:
                    pass

    stage0._open_senser_session(_on_camera)
    if not entered:
        raise SystemExit("Camera session was not entered.")
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Stage a modified DCV PSF table (RAM only)")
    ap.add_argument(CONFIRM_FLAG, dest="confirm", action="store_true",
                    help="required: this stages and mounts a modified table")
    ap.add_argument("--kernel", default="lowpass", choices=["lowpass", "ring", "sharp"])
    ap.add_argument("--strength", type=int, default=25)
    ap.add_argument("--sigma-x", type=float, default=2.2)
    ap.add_argument("--sigma-y", type=float, default=2.2)
    ap.add_argument("--table", default=None,
                    help="stage a prebuilt table file instead of building one")
    ap.add_argument("--work-dir", default=None)
    ap.add_argument("--unmount", action="store_true")
    ap.add_argument("--umount-after", action="store_true",
                    help="take the overlay down again in the same run")
    ap.add_argument("--usb-backend", default="libusb0", choices=["auto", "libusb0", "libusb1"])
    ap.add_argument("--out-dir", default=str(ROOT / ".lab" / "logs" / "psf-stage"))
    args = ap.parse_args(argv)
    if not args.confirm:
        print("refusing to run without %s" % CONFIRM_FLAG, file=sys.stderr)
        return 2

    if args.unmount:
        report = run_unmount(args.usb_backend)
    else:
        report = run_stage(args.usb_backend, args.kernel, args.strength,
                           args.sigma_x, args.sigma_y, args.table,
                           args.work_dir, not args.umount_after)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "psf-stage.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("[stage] report: %s" % (out_dir / "psf-stage.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
