"""Offline unit tests for Stage 1.4 pure-RAM (/tmp_bt) deploy safety guardrails."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import a7c_stage1_ram_deploy as dep  # noqa: E402


class TestStage1RamDeployGuardrails(unittest.TestCase):
    def test_local_artifacts_match_locked_manifest(self) -> None:
        loaded = dep.load_and_verify_local_artifacts(ROOT)
        self.assertEqual(len(loaded), 7)
        total = sum(len(data) for _, data in loaded)
        self.assertEqual(total, 147176)
        self.assertLess(total, dep.MAX_TOTAL_RAM_BYTES)

    def test_ram_dest_allowlist_blocks_persistent_paths(self) -> None:
        for good in (
            "/tmp_bt/mlv2_guard",
            "/tmp_bt/mlv2/core.bin",
            "/tmp_bt/mods/LookPicker.mod",
            "/tmp_bt/zvc_fl4.ko",
        ):
            dep.validate_ram_dest(good)

        for bad in (
            "/tmp/mlv2_guard",
            "/setting/zvc/zvc-boot.sh",
            "/etc/ld.so.preload",
            "/usr/lib/viewUnified2.so",
            "/tmp_bt/../tmp/pwn",
            "/tmp_bt/sub/nested/file",
        ):
            with self.assertRaises(ValueError, msg=f"Should reject {bad}"):
                dep.validate_ram_dest(bad)

    def test_ram_command_guardrail_blocks_unsafe_commands(self) -> None:
        dep.validate_ram_command("busybox mkdir -p /tmp_bt/mlv2 /tmp_bt/mods")
        dep.validate_ram_command("/tmp_bt/mlv2_guard install /tmp_bt/mlv2.req > /tmp_bt/mlv2_install.log 2>&1")
        for bad in (
            "cp /tmp_bt/a /tmp/a",
            "echo x > /etc/ld.so.preload",
            "mount -o remount,rw /usr",
            "dd if=/dev/mem of=/tmp_bt/x bs=4096 count=1",
            "cat /dev/stream",
            "touch /tmp_bt/mlv2/qemu-flush-cpu01",
            "mkdir -p /setting/zvc",
            "rmmod zvc_fl4",
        ):
            with self.assertRaises(ValueError, msg=f"Should block {bad}"):
                dep.validate_ram_command(bad)

    def test_camera_preflight_validation(self) -> None:
        ok_pre = {
            "proc_version": {"output": "Linux version 3.0.27_nl-rt106+ (gcc)"},
            "proc_mounts": {"output": "none /tmp_bt tmpfs rw,sync,dirsync,noatime,size=1024k 0 0\n"},
            "preload_check": {"output": "ls: /etc/ld.so.preload: No such file or directory\nls: /setting/zvc: No such file or directory\n"},
            "im_pid": {"output": "162\n"},
            "im_maps": {
                "output": (
                    "045c7000-045ca000 r-xp 00000000 fc:0f 54785 /usr/lib/libtestcmd.so\n"
                    "06015000-0736b000 r-xp 00000000 fc:0f 54721 /usr/lib/libObj.so\n"
                    "1605d000-16b42000 r-xp 00000000 fc:0f 54859 /usr/lib/viewUnified2.so\n"
                )
            },
        }
        self.assertEqual(dep.validate_camera_preflight(ok_pre), {"im_pid": "162"})

        bad_mounts = dict(ok_pre, proc_mounts={"output": "/dev/nflasha10 /tmp vfat rw 0 0\n"})
        with self.assertRaises(RuntimeError) as ctx:
            dep.validate_camera_preflight(bad_mounts)
        self.assertIn("[ACTION_NEEDED]", str(ctx.exception))
        self.assertIn("Bluetooth", str(ctx.exception))

        import importlib.util

        beta_path = ROOT / "release" / "beta-stage1-ram" / "deploy_a7c_beta.py"
        spec = importlib.util.spec_from_file_location("deploy_a7c_beta", beta_path)
        assert spec is not None and spec.loader is not None
        beta_mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = beta_mod
        spec.loader.exec_module(beta_mod)
        with self.assertRaises(RuntimeError) as beta_ctx:
            beta_mod.validate_camera_preflight(bad_mounts)
        self.assertIn("[ACTION_NEEDED]", str(beta_ctx.exception))
        self.assertIn("Bluetooth", str(beta_ctx.exception))

        bad_preload = dict(ok_pre, preload_check={"output": "-rw-r--r-- 1 0 0 20 /etc/ld.so.preload\n"})
        with self.assertRaises(RuntimeError):
            dep.validate_camera_preflight(bad_preload)


if __name__ == "__main__":
    unittest.main()
