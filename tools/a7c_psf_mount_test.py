#!/usr/bin/env python3
"""MIT License - Route-A capability test: can we bind-mount over the PSF table?

This is the ONE mutating experiment in the PSF work, and it is deliberately
kept out of tools/a7c_psf_probe.py so that the read-only probe stays strictly
read-only.  It needs the explicit --confirm-mount-test flag.

What it does, in one camera session:

  1. Verifies /version.txt twice (fail closed, ILCE-7C FW 2.00 only).
  2. Captures /proc/mounts before.
  3. Binds /usr/sabin/dcv_psf_table_still.bin ONTO ITSELF.  A self bind
     mount changes nothing at all: the camera keeps reading the very same
     bytes from the very same inode.  It only proves whether the kernel
     lets this process mount on top of a path inside the read-only /usr.
  4. Checks whether the new mount shows up in another process' mount table
     (im.elf) - that answers whether the service shell shares the init
     mount namespace, i.e. whether such an overlay could ever reach the
     imaging stack.
  5. Unmounts and verifies /proc/mounts is byte-identical to step 2.

It never writes a file, never touches flash, and the overlay is gone again
as soon as the camera reboots (or the session ends).

Usage:
    python tools/a7c_psf_mount_test.py --confirm-mount-test
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import a7c_stage0 as stage0  # noqa: E402

PSF_PATH = "/usr/sabin/dcv_psf_table_still.bin"
CONFIRM_FLAG = "--confirm-mount-test"


def exec_shell(dev, tag: str, cmd: str, timeout: float = 30.0) -> dict:
    """Run one shell command with echo markers.

    This deliberately does NOT use stage0.exec_readonly_shell: that helper
    refuses anything that looks like a mount, which is exactly the one
    command this script has to try.  Everything else about the framing is
    identical to the read-only path.
    """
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
        body = bytes(raw)
        m_begin = begin_re.search(body)
        if m_begin:
            m_end = done_re.search(body, m_begin.end())
            if m_end:
                text = body[m_begin.end():m_end.start()].decode("utf-8", errors="replace")
                return {"tag": tag, "cmd": cmd, "exit_code": int(m_end.group(1)),
                        "output": text.replace("\r\n", "\n")}
    raise TimeoutError("timeout waiting for shell frame: %s" % tag)


def mounts_of(dev, tag: str, pid: str = "") -> dict:
    cmd = "busybox cat /proc/%s/mounts" % (pid or "self")
    return exec_shell(dev, tag, cmd, timeout=30.0)


def run(usb_backend: str, out_dir: Path) -> dict:
    backend = stage0.configure_libusb(usb_backend)
    report: dict = {"usb_backend": backend, "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "target": PSF_PATH, "mode": "self bind mount (no bytes change)"}
    state: dict = {}
    entered = False

    def _on_camera(camera):
        nonlocal entered
        entered = True
        stage0.set_terminal_timeout(camera, 30000)
        version = stage0.verify_a7c_firmware_twice(camera)
        report["version_txt"] = version.decode("ascii")
        print("[mount-test] firmware verified twice: %s" % report["version_txt"], flush=True)

        enabled = False
        try:
            camera.setTerminalEnable(True)
            enabled = True
            time.sleep(0.8)
            stage0._drain_terminal(camera.dev, 0.7)
            dev = camera.dev

            before = mounts_of(dev, "mounts_before")
            state["before"] = before
            report["mounts_before_lines"] = len(before["output"].splitlines())

            im_pid = exec_shell(dev, "im_pid", "pidof im.elf").get("output", "").strip().split()
            im_pid = im_pid[0] if im_pid and im_pid[0].isdigit() else ""
            report["im_pid"] = im_pid
            if im_pid:
                other = mounts_of(dev, "mounts_im", im_pid)
                state["other_before"] = other
                same_ns = other["output"].strip() == before["output"].strip()
                report["same_mount_namespace_as_im_elf"] = same_ns
                print("[mount-test] service shell and im.elf share the mount table: %s" % same_ns,
                      flush=True)

            print("[mount-test] attempting self bind mount ...", flush=True)
            mount_res = exec_shell(
                dev, "mount_attempt",
                "mount -o bind %s %s" % (PSF_PATH, PSF_PATH), timeout=30.0)
            if mount_res["exit_code"] != 0:
                # busybox builds differ on long options; retry the GNU spelling
                alt = exec_shell(
                    dev, "mount_attempt2",
                    "mount --bind %s %s" % (PSF_PATH, PSF_PATH), timeout=30.0)
                report["mount_alt_exit_code"] = alt["exit_code"]
                report["mount_alt_output"] = alt["output"].strip()
                if alt["exit_code"] == 0:
                    mount_res = alt
            state["mount"] = mount_res
            report["mount_exit_code"] = mount_res["exit_code"]
            report["mount_output"] = mount_res["output"].strip()
            print("[mount-test] mount rc=%d %s" % (
                mount_res["exit_code"], mount_res["output"].strip()), flush=True)

            after = mounts_of(dev, "mounts_after")
            state["after"] = after
            mounted_now = any(PSF_PATH in line for line in after["output"].splitlines())
            report["psf_path_mounted_after"] = mounted_now
            if im_pid:
                other_after = mounts_of(dev, "mounts_im_after", im_pid)
                report["psf_path_visible_in_im_elf"] = any(
                    PSF_PATH in line for line in other_after["output"].splitlines())

            umount_res = exec_shell(
                dev, "umount_attempt",
                "umount %s" % PSF_PATH, timeout=30.0)
            report["umount_exit_code"] = umount_res["exit_code"]
            report["umount_output"] = umount_res["output"].strip()

            final = mounts_of(dev, "mounts_final")
            report["mounts_restored"] = (final["output"].strip() == before["output"].strip())
            print("[mount-test] umount rc=%d, mount table restored: %s" % (
                umount_res["exit_code"], report["mounts_restored"]), flush=True)
        finally:
            if enabled:
                try:
                    camera.setTerminalEnable(False)
                except Exception:
                    pass

    stage0._open_senser_session(_on_camera)
    if not entered:
        raise SystemExit("Camera session was not entered.")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "psf-mount-test.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Route-A bind-mount capability test")
    ap.add_argument(CONFIRM_FLAG, dest="confirm", action="store_true",
                    help="required: this test performs a real mount on the camera")
    ap.add_argument("--usb-backend", default="libusb0", choices=["auto", "libusb0", "libusb1"])
    ap.add_argument("--out-dir", default=str(ROOT / ".lab" / "logs" / "psf-mount-test"))
    args = ap.parse_args(argv)
    if not args.confirm:
        print("refusing to run without %s" % CONFIRM_FLAG, file=sys.stderr)
        return 2
    report = run(args.usb_backend, Path(args.out_dir))
    print("")
    print("[mount-test] mount rc        : %s" % report.get("mount_exit_code"))
    print("[mount-test] path mounted    : %s" % report.get("psf_path_mounted_after"))
    print("[mount-test] visible in im.elf: %s" % report.get("psf_path_visible_in_im_elf"))
    print("[mount-test] mount table restored: %s" % report.get("mounts_restored"))
    print("[mount-test] report: %s" % (Path(args.out_dir) / "psf-mount-test.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
