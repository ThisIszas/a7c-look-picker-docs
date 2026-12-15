#!/usr/bin/env python3
"""MIT License - Read-only probe for the Sony ILCE-7C FW 2.00 DCV PSF route.

One camera session, zero writes, three answers that decide the whole feature:

  1. Does the live /usr/sabin/dcv_psf_table_still.bin match the table we
     extracted from the flash dump (sha256 77c918e7...)?  If not, every
     offset we derived offline is void.
  2. How is /usr mounted right now?  The dump said "ro"; the live mount
     options decide whether a bind mount over a file inside /usr could ever
     be attempted.
  3. Which process maps the av-cam ORIL image, and is that mapping writable?
     The image holds the only copy of the /usr/sabin path table, so a
     writable mapping decides whether the path can be redirected in RAM.

Everything here is a Sony FileControl READ (0xFF01) or a read-only
service-shell query; the stage 0 command guard is reused unchanged, so
anything mutating stays blocked by construction.

Usage:
    python tools/a7c_psf_probe.py --out-dir .lab/logs/psf-probe
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import a7c_dcv_psf as psf  # noqa: E402
import a7c_stage0 as stage0  # noqa: E402

PSF_PATH = "/usr/sabin/dcv_psf_table_still.bin"
STOCK_SHA256 = "77c918e79530f330ec46783af1fcd5ed5d849555e0aa7e244728cc8ce6c0f6b9"
# The three 黑柔 levels the module builds on the camera (see docs/PSF_MIST_5.1.md).
LEVEL_SHA256 = {
    "weak (弱)": "d2f574f6e3263e315e796f518fa81d8b9f38d895ff33e1d5e3a394b935422dde",
    "mid (中)": "9026a3776147ff2d3cd8e3c5339ffdfd6417aec20b37ccfbecd75d9ae963840e",
    "strong (高)": "a900aaf397efd849de9bb02a9856cdc1bdaafe64c448242a489000fb4f950167",
}
AVCAM_ORIL_BASE = 0x635C6000  # the ORIL image load base seen in the file header

READONLY_QUERIES = (
    ("proc_mounts", "busybox cat /proc/mounts"),
    ("usr_mount", "busybox grep -F ' /usr ' /proc/mounts"),
    ("sabin_listing", "ls -l /usr/sabin"),
    ("psf_stat", "ls -l /usr/sabin/dcv_psf_table_still.bin"),
    ("psf_mods_dir", "ls -l /tmp_bt/mods"),
    ("psf_mod_log", "busybox cat /tmp_bt/mods/psf_table.log"),
    ("psf_stage_dir", "ls -l /tmp_bt/psf"),
    ("avcam_pids", "busybox grep -l av-cam /proc/*/maps 2>&1"),
    ("avcam_pids2", "busybox grep -l 635c6 /proc/*/maps 2>&1"),
    ("proc_count", "ls /proc | busybox grep -c '^[0-9]'"),
    ("proc_list", "for p in /proc/[0-9]*; do busybox cat $p/comm 2>/dev/null; done"),
    ("im_pid", "pidof im.elf"),
    ("oril_scan", "for p in /proc/[0-9]*; do busybox grep -H 635c6 $p/maps 2>/dev/null; done"),
    ("avcam_scan", "for p in /proc/[0-9]*; do busybox grep -H av-cam $p/maps 2>/dev/null; done"),
    ("self_maps", "busybox cat /proc/self/maps"),
    ("whoami", "busybox id"),
    ("self_status", "busybox cat /proc/self/status"),
    ("modules", "busybox cat /proc/modules"),
    ("liro_proc", "ls -l /proc/liro 2>&1"),
    ("liro_start", "busybox cat /proc/liro/start 2>&1"),
    ("iomem", "busybox cat /proc/iomem"),
)


def maps_report(maps_text: str) -> dict:
    """Summarise the ORIL region and every av-cam mapping of one process."""
    regions = []
    for line in maps_text.splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        try:
            start = int(parts[0].split("-")[0], 16)
            end = int(parts[0].split("-")[1], 16)
        except (IndexError, ValueError):
            continue
        path = parts[5] if len(parts) > 5 else ""
        regions.append((start, end, parts[1], path))

    oril = None
    for start, end, perms, path in regions:
        if start <= AVCAM_ORIL_BASE < end:
            oril = {"start": start, "end": end, "perms": perms, "path": path}
            break
    named = [{"start": s, "end": e, "perms": p, "path": q}
             for s, e, p, q in regions if "av-cam" in q]
    return {
        "oril_region": oril,
        "oril_writable": bool(oril and "w" in oril["perms"]),
        "avcam_named_regions": named,
        "region_count": len(regions),
    }


def run_probe(usb_backend: str, out_dir: Path) -> dict:
    backend = stage0.configure_libusb(usb_backend)
    report: dict = {"usb_backend": backend, "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")}
    captured: dict = {}
    maps: dict = {}
    entered = False

    def _on_camera(camera):
        nonlocal entered
        entered = True
        stage0.set_terminal_timeout(camera, 30000)
        version = stage0.verify_a7c_firmware_twice(camera)
        captured["version_txt"] = version.decode("ascii")
        print("[probe] firmware verified twice: %s" % captured["version_txt"], flush=True)

        resp, data = stage0.read_path_filecontrol(camera, PSF_PATH)
        entry = {"status": resp, "bytes": len(data) if data else 0}
        if data:
            digest = hashlib.sha256(data).hexdigest()
            entry["sha256"] = digest
            entry["matches_dump_stock"] = (digest == STOCK_SHA256)
            entry["active_level"] = next((k for k, v in LEVEL_SHA256.items() if v == digest), None)
            try:
                info = psf.parse_table(data)
                entry["parses"] = True
                entry["header_sha256"] = hashlib.sha256(info["header"]).hexdigest()
            except psf.TableError as exc:
                entry["parses"] = False
                entry["parse_error"] = str(exc)
            print("[probe] live table: %d bytes, sha256 %s%s%s" % (
                len(data), digest[:16],
                "  MATCHES dump stock" if digest == STOCK_SHA256 else "  DIFFERS from dump stock",
                ("  ACTIVE LEVEL: %s" % entry["active_level"]) if entry["active_level"] else ""),
                flush=True)
        captured["psf_filecontrol"] = entry

        enabled = False
        try:
            camera.setTerminalEnable(True)
            enabled = True
            time.sleep(0.8)
            stage0._drain_terminal(camera.dev, 0.7)
            for tag, cmd in READONLY_QUERIES:
                try:
                    captured[tag] = stage0.exec_readonly_shell(camera.dev, tag, cmd, timeout=30.0)
                except Exception as exc:
                    captured[tag] = {"tag": tag, "cmd": cmd, "exit_code": -1,
                                     "output": "", "error": str(exc)}

            pids = set()
            for tag in ("avcam_pids", "avcam_pids2"):
                for m in re.finditer(r"/proc/(\d+)/maps", captured.get(tag, {}).get("output", "")):
                    pids.add(m.group(1))
            report["avcam_pids"] = sorted(pids)
            for pid in sorted(pids):
                try:
                    res = stage0.exec_readonly_shell(
                        camera.dev, "maps_" + pid, "busybox cat /proc/%s/maps" % pid, timeout=30.0)
                    maps[pid] = maps_report(res["output"])
                except Exception as exc:
                    maps[pid] = {"error": str(exc)}
        finally:
            if enabled:
                try:
                    camera.setTerminalEnable(False)
                except Exception:
                    pass

    stage0._open_senser_session(_on_camera)
    if not entered:
        raise SystemExit("Camera session was not entered; check USB mode and the libusb binding.")

    report["captured"] = captured
    report["maps"] = maps
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "psf-probe.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for tag in ("proc_mounts", "usr_mount", "sabin_listing", "psf_stat",
                "psf_mods_dir", "psf_mod_log", "psf_stage_dir"):
        if tag in captured:
            (out_dir / (tag + ".txt")).write_text(captured[tag].get("output", ""), encoding="utf-8")
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ILCE-7C DCV PSF read-only probe")
    ap.add_argument("--usb-backend", default="libusb0", choices=["auto", "libusb0", "libusb1"])
    ap.add_argument("--out-dir", default=str(ROOT / ".lab" / "logs" / "psf-probe"))
    args = ap.parse_args(argv)

    report = run_probe(args.usb_backend, Path(args.out_dir))

    print("")
    print("[probe] av-cam pids : %s" % (report["avcam_pids"] or "none found"))
    for pid, info in report["maps"].items():
        print("[probe] pid %s ORIL region: %s" % (pid, info.get("oril_region")))
        print("[probe] pid %s writable   : %s" % (pid, info.get("oril_writable")))
    cap = report["captured"]
    if "psf_filecontrol" in cap:
        print("[probe] live table matches dump stock: %s"
              % cap["psf_filecontrol"].get("matches_dump_stock"))
    print("[probe] report: %s" % (Path(args.out_dir) / "psf-probe.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
