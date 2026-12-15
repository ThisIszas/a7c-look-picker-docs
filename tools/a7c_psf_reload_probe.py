#!/usr/bin/env python3
"""MIT License - Probe when the imaging pipeline reads the DCV PSF table.

The open question for the SD-card distribution form is whether av-cam reads
/usr/sabin/dcv_psf_table_still.bin once at pipeline init or again for every
still capture.  The answer decides everything:

  * re-read per capture  -> a bind mount at runtime is enough and a live
    menu switch is possible,
  * read once at init     -> the overlay has to be mounted before the
    imaging pipeline starts, which is exactly what a boot-time (SD card)
    hook is for.

How this measures it: the bind mount points at a file on tmpfs.  tmpfs
updates the access time of an inode when it is read, and metadata reads
(stat) do not touch it.  So the tool takes a timestamp, the operator takes
a picture, and the tool takes a second timestamp.  If the access time moved,
the pipeline read the table during the shot.

The tool never writes to the camera: it only reads /proc/mounts, the stat
data of the staged file and the hash of the mounted path.

Usage:
    python tools/a7c_psf_reload_probe.py --label before
    # operator takes a picture
    python tools/a7c_psf_reload_probe.py --label after
"""
from __future__ import annotations

import argparse
import hashlib
import json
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


def _parse_stat(out: str) -> dict:
    """Parse 'busybox stat -c %x|%y|%s|%i' output."""
    fields = out.strip().split("|")
    if len(fields) < 4:
        return {}
    return {"atime": fields[0], "mtime": fields[1],
            "size": fields[2], "inode": fields[3]}


def run(usb_backend: str, label: str, out_dir: Path) -> dict:
    backend = stage0.configure_libusb(usb_backend)
    report: dict = {"usb_backend": backend, "label": label,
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
            dev = camera.dev

            mounts = exec_shell(dev, "mounts", "busybox cat /proc/mounts", timeout=25.0)
            report["psf_path_mounted"] = any(
                PSF_PATH in ln for ln in mounts["output"].splitlines())
            print("[probe] %s mounted: %s" % (PSF_PATH, report["psf_path_mounted"]),
                  flush=True)

            # Ordering matters, because every read of the mounted file
            # updates its access time - including our own reads:
            #
            #   label "before": read first, then stat  -> the baseline is
            #       taken after our own read, so only a later reader can move
            #       the access time,
            #   any other label: stat first, then read  -> the measurement is
            #       taken before this session touches the file, so it still
            #       reflects the state left behind by the shot.
            def _read_psf():
                resp, data = stage0.read_path_filecontrol(camera, PSF_PATH)
                report["psf_path_sha256"] = (hashlib.sha256(data).hexdigest()
                                             if data else None)
                report["psf_path_bytes"] = len(data) if data else 0
                print("[probe] %s -> %s bytes sha256 %s"
                      % (PSF_PATH, report["psf_path_bytes"],
                         (report["psf_path_sha256"] or "none")[:16]), flush=True)

            def _stat_staged():
                for cand in WORK_DIRS:
                    p = "%s/%s" % (cand.rstrip("/"), STAGE_NAME)
                    res = exec_shell(dev, "stat_" + cand.strip("/").replace("/", "_"),
                                     "busybox stat -c '%%x|%%y|%%s|%%i' %s 2>/dev/null || echo nostat"
                                     % p, timeout=20.0)
                    info = _parse_stat(res.get("output", ""))
                    if info:
                        report["staged_path"] = p
                        report["staged_stat"] = info
                        print("[probe] %s atime=%s mtime=%s inode=%s"
                              % (p, info.get("atime"), info.get("mtime"),
                                 info.get("inode")), flush=True)
                        return
                report["staged_stat"] = {}
                print("[probe] no staged file found in %r" % (WORK_DIRS,), flush=True)

            if label == "before":
                _read_psf()
                _stat_staged()
            else:
                _stat_staged()
                _read_psf()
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
    ap = argparse.ArgumentParser(description="DCV PSF table reload probe (read only)")
    ap.add_argument("--label", default="snap", help="name of this snapshot")
    ap.add_argument("--usb-backend", default="libusb0", choices=["auto", "libusb0", "libusb1"])
    ap.add_argument("--out-dir", default=str(ROOT / ".lab" / "logs" / "psf-reload-probe"))
    args = ap.parse_args(argv)

    report = run(args.usb_backend, args.label, Path(args.out_dir))
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / ("atime-%s.json" % args.label)).write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # compare against the other label when it exists
    other = out_dir / "atime-before.json"
    if args.label != "before" and other.is_file():
        prev = json.loads(other.read_text(encoding="utf-8"))
        prev_atime = (prev.get("staged_stat") or {}).get("atime")
        now_atime = (report.get("staged_stat") or {}).get("atime")
        report["prev_atime"] = prev_atime
        report["atime_changed"] = (prev_atime != now_atime)
        (out_dir / "atime-%s.json" % args.label).write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print("[probe] access time before=%s after=%s -> changed: %s"
              % (prev_atime, now_atime, report["atime_changed"]))
        print("[probe] %s" % ("the pipeline re-read the table during the shot"
                              if report["atime_changed"]
                              else "no re-read observed; the table is likely loaded at init"))
    print("[probe] report: %s" % (out_dir / ("atime-%s.json" % args.label)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
