# -*- coding: utf-8 -*-
"""Guardrail: the deploy tool pins must match the payloads that ship with it.

This project shipped a release where deploy_a7c_beta.py pinned the size and
the SHA-256 of an older build of ScreenCal.mod and LookPicker.mod, so
--mode verify-local aborted before it could touch the camera. The pins were
never re-synced after the payload files were replaced, and nothing in CI
compared the pins with the files, so the broken package passed every check.

This test is that missing check:

  * every payload file has to be pinned with its real size and SHA-256,
  * every module has to be pinned (the RAM path shipped only four of the six
    modules, so Aspect Crop and Shutter Sound never reached the camera),
  * the boot bundle (a7c-v50.tar) has to carry the same bytes,
  * the camera side loader has to pin the same hashes,
  * the flash constants and the manifest have to match the files on disk.
"""
import hashlib
import re
import tarfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REL = ROOT / "release" / "beta-stage1-ram"
PAYLOADS = REL / "payloads"
TOOL = REL / "deploy_a7c_beta.py"
MANIFEST = REL / "MANIFEST.sha256"

PIN_RE = re.compile(
    r'rel_src="([^"]+)",\s*camera_dest="([^"]+)",\s*mode="([^"]+)",\s*'
    r'expected_bytes=(\d+),\s*expected_sha256="([0-9a-f]{64})"',
    re.S)

# The tar member name is not always the file name.
MEMBER_SOURCE = {
    "mlv2_guard": "payloads/01_loader/mlv2_guard_compact.elf",
    "zvc_ctl": "payloads/03_lut_kernel/zvc_ctl.elf",
}

def member_source(name):
    if name in MEMBER_SOURCE:
        return MEMBER_SOURCE[name]
    for sub in ("payloads/02_mods/", "payloads/01_loader/", "payloads/03_lut_kernel/"):
        rel = sub + name
        if (REL / rel).is_file():
            return rel
    return None


MODULES = (
    "AspectCrop.mod",
    "FocusBracket.mod",
    "LookPicker.mod",
    "MenuTouchFull.mod",
    "ScreenCal.mod",
    "ShutterSound.mod",
)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pins():
    text = TOOL.read_text(encoding="utf-8")
    return {m.group(1): (int(m.group(4)), m.group(5)) for m in PIN_RE.finditer(text)}


def payload_files():
    out = []
    for p in sorted(PAYLOADS.rglob("*")):
        if p.is_file() and p.name != "NOTICE_MIT.txt":
            out.append(p.relative_to(REL).as_posix())
    return out


class PayloadPins(unittest.TestCase):
    def test_every_payload_file_is_pinned_with_the_real_hash(self):
        pinned = pins()
        self.assertTrue(pinned, "no PayloadSpec entries found in the deploy tool")
        for rel in payload_files():
            self.assertIn(rel, pinned, "%s is not pinned by the deploy tool" % rel)
            size, digest = pinned[rel]
            path = REL / rel
            self.assertEqual(size, path.stat().st_size, "wrong pinned size for %s" % rel)
            self.assertEqual(digest, sha256(path), "wrong pinned SHA-256 for %s" % rel)

    def test_all_six_modules_are_pinned(self):
        pinned = pins()
        mods = sorted(k for k in pinned if k.startswith("payloads/02_mods/"))
        self.assertEqual(len(mods), 6,
                         "the RAM path must ship every module, got %s" % ", ".join(mods))
        for name in MODULES:
            self.assertTrue(any(k.endswith("/" + name) for k in mods),
                            "%s is not pinned" % name)

    def test_boot_bundle_carries_the_same_bytes(self):
        tar_path = REL / "payloads/01_loader/a7c-v50.tar"
        with tarfile.open(tar_path) as tf:
            members = {m.name: tf.extractfile(m).read()
                       for m in tf.getmembers() if m.isfile()}
        self.assertTrue(members, "the boot bundle is empty")
        for name, data in members.items():
            rel = member_source(name)
            self.assertIsNotNone(rel, "bundle member %s has no source file" % name)
            self.assertEqual(data, (REL / rel).read_bytes(),
                             "bundle member %s is stale" % name)

    def test_loader_pins_the_bundle_members(self):
        loader = (REL / "payloads/01_loader/a7c-v50-start.sh").read_text(encoding="utf-8")
        found = re.findall(r"install_artifact (\S+) \S+ (\d+) ([0-9a-f]{64})", loader)
        self.assertTrue(found, "the loader installs nothing")
        for name, _mode, digest in found:
            rel = member_source(name)
            if rel is None:
                continue
            self.assertEqual(digest, sha256(REL / rel),
                             "loader pins a stale %s" % name)

    def test_flash_constants_match_the_files(self):
        text = TOOL.read_text(encoding="utf-8")
        consts = {
            "FLASH_V50_TAR_SHA256": "payloads/01_loader/a7c-v50.tar",
            "FLASH_V50_START_SHA256": "payloads/01_loader/a7c-v50-start.sh",
            "FLASH_AUTOEXEC_V50_SHA256": "payloads/01_loader/autoexec.v50.sh",
        }
        for const, rel in consts.items():
            m = re.search(r'%s = "([0-9a-f]{64})"' % const, text)
            self.assertIsNotNone(m, "%s is missing" % const)
            self.assertEqual(m.group(1), sha256(REL / rel), "%s is stale" % const)

    def test_manifest_matches_disk_and_covers_the_payloads(self):
        listed = {}
        for line in MANIFEST.read_text(encoding="utf-8").splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2:
                listed[parts[1].strip()] = parts[0]
        self.assertGreaterEqual(len(listed), 70, "the manifest lost its coverage")
        for rel, digest in listed.items():
            path = REL / rel
            self.assertTrue(path.is_file(), "%s is listed but missing" % rel)
            self.assertEqual(digest, sha256(path), "manifest hash is stale for %s" % rel)
        for rel in payload_files():
            self.assertIn(rel, listed, "%s is not in the manifest" % rel)


if __name__ == "__main__":
    unittest.main()
