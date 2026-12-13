
#!/usr/bin/env python3
"""Build the persistent a7c V5.0 boot chain artifacts.

Outputs (release/beta-stage1-ram/payloads/01_loader/):
    a7c-v50.tar          deterministic bundle with the RAM payloads
    a7c-v50-start.sh     camera side loader (busybox ash)
    autoexec.v50.sh      new /etc/autoexec.sh (the ld.so hook entry)

The tar is built deterministically (fixed mtime/uid/gid/mode, sorted order),
so its SHA-256 is stable and can be pinned by the loader, and the loader
SHA-256 can be pinned by autoexec.v50.sh.
"""
import hashlib
import io
import pathlib
import sys
import tarfile

REPO = pathlib.Path(__file__).resolve().parents[1]
REL = REPO / "release" / "beta-stage1-ram"
OUT = REL / "payloads" / "01_loader"

# (member name in tar, source file, camera destination, mode)
ARTIFACTS = [
    ("core.bin", REL / "payloads/01_loader/core.bin", "/tmp_bt/mlv2/core.bin", 0o644),
    ("mlv2.req", REL / "payloads/01_loader/mlv2.req", "/tmp_bt/mlv2.req", 0o644),
    ("mlv2_guard", REL / "payloads/01_loader/mlv2_guard_compact.elf", "/tmp_bt/mlv2_guard", 0o700),
    ("LookPicker.mod", REL / "payloads/02_mods/LookPicker.mod", "/tmp_bt/mods/LookPicker.mod", 0o644),
    ("MenuTouchFull.mod", REL / "payloads/02_mods/MenuTouchFull.mod", "/tmp_bt/mods/MenuTouchFull.mod", 0o644),
    ("AspectCrop.mod", REL / "payloads/02_mods/AspectCrop.mod", "/tmp_bt/mods/AspectCrop.mod", 0o644),
    ("ShutterSound.mod", REL / "payloads/02_mods/ShutterSound.mod", "/tmp_bt/mods/ShutterSound.mod", 0o644),
    ("FocusBracket.mod", REL / "payloads/02_mods/FocusBracket.mod", "/tmp_bt/mods/FocusBracket.mod", 0o644),
    ("ScreenCal.mod", REL / "payloads/02_mods/ScreenCal.mod", "/tmp_bt/mods/ScreenCal.mod", 0o644),
    ("zvc_fl4.ko", REL / "payloads/03_lut_kernel/zvc_fl4.ko", "/tmp_bt/zvc_fl4.ko", 0o644),
    ("zvc_ctl", REL / "payloads/03_lut_kernel/zvc_ctl.elf", "/tmp_bt/zvc_ctl", 0o700),
]

LOADER_TEMPLATE = r'''#!/bin/sh
# a7c-v50-start.sh - stage the a7c V5.0 bundle into the RAM tmpfs and install
# the mlv2 hooks, so the Mods tab is back on every cold boot.
#
# Started by /etc/autoexec.sh (the ld.so hook entry) and by the deploy tool.
# Every step is fail safe: a problem is logged and the camera keeps booting.
set -uf
umask 077
export PATH=/usr/bin:/bin:/sbin:/usr/sbin
BB=/bin/busybox
RAM=/tmp_bt
LOG=/tmp/a7c-v50.log
SRC=/tmp/a7c-v50.tar
STAGE=$RAM/a7c-v50-stage
COPY=$RAM/a7c-v50.copy
LOCK=$RAM/a7c-v50.lock
TAR_SHA=@@TAR_SHA@@

exec >>"$LOG" 2>&1
echo "A7C_V50_BEGIN uptime=$("$BB" cat /proc/uptime)"

hash_is() {
    test -f "$1" && test ! -L "$1" || return 1
    hash_line=$("$BB" sha256sum "$1" 2>/dev/null) || hash_line=
    case "$hash_line" in
        "$2 "*) return 0;;
    esac
    hash_line=$(/usr/bin/openssl dgst -sha256 "$1" 2>/dev/null) || return 1
    case "$hash_line" in
        "*$2") return 0;;
    esac
    return 1
}

# One instance per boot.
"$BB" mkdir "$LOCK" 2>/dev/null || { echo "A7C_V50_ALREADY_RUNNING"; exit 0; }

# The Bluetooth service mounts /tmp_bt on demand, so wait for it.
i=0
while ! test -d "$RAM"; do
    i=$((i+1))
    test "$i" -ge 90 && { echo "A7C_V50_NO_TMPFS"; exit 0; }
    "$BB" sleep 1
done
# The staged bundle plus its copies need more than the default 1 MiB.
"$BB" mount -o remount,size=8192k "$RAM" 2>/dev/null || true

hash_is "$SRC" "$TAR_SHA" || { echo "A7C_V50_BAD_BUNDLE"; exit 0; }
"$BB" cat "$SRC" > "$COPY" || { echo "A7C_V50_COPY_FAIL"; exit 0; }
hash_is "$COPY" "$TAR_SHA" || { echo "A7C_V50_COPY_HASH"; exit 0; }
"$BB" mkdir -p "$STAGE" || { echo "A7C_V50_STAGE_DIR"; exit 0; }
"$BB" tar -xf "$COPY" -C "$STAGE" || { echo "A7C_V50_EXTRACT"; exit 0; }

"$BB" mkdir -p "$RAM/mlv2" "$RAM/mods" || { echo "A7C_V50_MKDIR"; exit 0; }

install_artifact() {
    hash_is "$STAGE/$1" "$4" || { echo "A7C_V50_BAD_ARTIFACT $1"; exit 0; }
    "$BB" cp "$STAGE/$1" "$2" || { echo "A7C_V50_COPY_ARTIFACT $1"; exit 0; }
    "$BB" chmod "$3" "$2" || { echo "A7C_V50_CHMOD $1"; exit 0; }
    hash_is "$2" "$4" || { echo "A7C_V50_BAD_COPY $1"; exit 0; }
}

install_artifact core.bin          "$RAM/mlv2/core.bin"         644 @@SHA_CORE@@
install_artifact mlv2.req          "$RAM/mlv2.req"              644 @@SHA_REQ@@
install_artifact mlv2_guard        "$RAM/mlv2_guard"            700 @@SHA_GUARD@@
install_artifact LookPicker.mod    "$RAM/mods/LookPicker.mod"   644 @@SHA_LP@@
install_artifact MenuTouchFull.mod "$RAM/mods/MenuTouchFull.mod" 644 @@SHA_MT@@
install_artifact AspectCrop.mod      "$RAM/mods/AspectCrop.mod"      644 @@SHA_AC@@
install_artifact ShutterSound.mod   "$RAM/mods/ShutterSound.mod"   644 @@SHA_SS@@
install_artifact FocusBracket.mod  "$RAM/mods/FocusBracket.mod"  644 @@SHA_FB@@
install_artifact ScreenCal.mod    "$RAM/mods/ScreenCal.mod"    644 @@SHA_SC@@
install_artifact zvc_fl4.ko        "$RAM/zvc_fl4.ko"            644 @@SHA_KO@@
install_artifact zvc_ctl           "$RAM/zvc_ctl"               700 @@SHA_CTL@@

# The LUT kernel and the 18 slot catalog. The catalog can only be committed
# once per boot, so a failure here is not fatal.
"$BB" grep -q '^zvc_fl4 ' /proc/modules 2>/dev/null || "$BB" insmod "$RAM/zvc_fl4.ko" 2>&1
"$RAM/zvc_ctl" load 2>&1 || echo "A7C_V50_ZVC_LOAD_RC=$?"

find_im_pid() {
    IM_PID=
    set +f
    for p in /proc/[0-9]*/comm; do
        test -r "$p" || continue
        IFS= read -r c < "$p" || continue
        if test "$c" = "im.elf"; then
            p=${p#/proc/}
            IM_PID=${p%/comm}
            break
        fi
    done
    set -f
    test -n "$IM_PID" || return 1
    MAPS=/proc/$IM_PID/maps
    test -r "$MAPS" || return 1
    "$BB" grep -q '/usr/lib/libObj\.so$' "$MAPS" || return 1
    "$BB" grep -q '/usr/lib/viewUnified2\.so$' "$MAPS" || return 1
    return 0
}

waited=0
while ! find_im_pid; do
    waited=$((waited+1))
    test "$waited" -ge 120 && { echo "A7C_V50_IM_NOT_READY"; exit 0; }
    "$BB" sleep 1
done
echo "A7C_V50_IM_READY pid=$IM_PID waited=$waited s"

threads_of() {
    test -r /proc/$IM_PID/status || { echo 0; return 0; }
    while IFS= read -r line; do
        case "$line" in
            Threads:*) set -- $line; echo $2; return 0;;
        esac
    done < /proc/$IM_PID/status
    echo 0
}

# Let im.elf settle before the hooks are installed.
prev=$(threads_of)
stable=0
n=0
while test "$n" -lt 20; do
    "$BB" sleep 1
    cur=$(threads_of)
    case "$cur" in ''|*[!0-9]*) cur=0;; esac
    if test "$cur" -ge 174 && test "$cur" = "$prev"; then
        stable=$((stable+1))
        test "$stable" -ge 2 && break
    else
        stable=0
    fi
    prev=$cur
    n=$((n+1))
done

"$RAM/mlv2_guard" check "$RAM/mlv2.req" > "$RAM/mlv2_check.log" 2>&1
echo "A7C_V50_CHECK_RC=$?"
if "$BB" grep -q 'hooks=v2' "$RAM/mlv2_check.log"; then
    echo "A7C_V50_ALREADY_INSTALLED"
else
    "$RAM/mlv2_guard" install "$RAM/mlv2.req" > "$RAM/mlv2_install.log" 2>&1
    echo "A7C_V50_INSTALL_RC=$?"
    "$BB" cat "$RAM/mlv2_install.log"
fi
echo "A7C_V50_DONE uptime=$("$BB" cat /proc/uptime)"
'''

AUTOEXEC_TEMPLATE = r'''#!/bin/sh
# /etc/autoexec.sh - Sony ILCE-7C FW 2.00 boot hook entry.
#
# The ld.so hook (a6400-autoexec.so) execs this file in the early boot. It
# hands over to the a7c V5.0 loader, which stages the bundle into the RAM
# tmpfs and installs the mlv2 hooks, so the Mods tab is there on every cold
# boot instead of only right after a USB deploy.
#
# The loader runs in the background: this file must never delay or block the
# camera boot. Any problem is logged and the camera boots normally.
set -uf
BB=/bin/busybox
echo "hit $$ uptime=$("$BB" cat /proc/uptime)" >> /tmp/a7c-v50-hit.log 2>&1
h=$("$BB" sha256sum /tmp/a7c-v50-start.sh 2>/dev/null) || h=
case "$h" in
    "@@SHA_LOADER@@ "*)
        "$BB" sh /tmp/a7c-v50-start.sh &
        echo "A7C_V50_LAUNCHED" >> /tmp/a7c-v50-hit.log 2>&1
        ;;
    *)
        echo "A7C_V50_LOADER_PIN_MISMATCH got=$h" >> /tmp/a7c-v50-hit.log 2>&1
        ;;
esac
exit 0
'''


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_tar() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tf:
        for name, src, _dst, _mode in sorted(ARTIFACTS, key=lambda a: a[0]):
            data = src.read_bytes()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = 0
            info.mode = 0o644
            info.uid = 0
            info.gid = 0
            info.uname = ""
            info.gname = ""
            info.type = tarfile.REGTYPE
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    tar_bytes = build_tar()
    tar_sha = sha256(tar_bytes)
    (OUT / "a7c-v50.tar").write_bytes(tar_bytes)

    loader = LOADER_TEMPLATE
    loader = loader.replace("@@TAR_SHA@@", tar_sha)
    for name, src, _dst, _mode in ARTIFACTS:
        key = {
            "core.bin": "@@SHA_CORE@@",
            "mlv2.req": "@@SHA_REQ@@",
            "mlv2_guard": "@@SHA_GUARD@@",
            "LookPicker.mod": "@@SHA_LP@@",
            "MenuTouchFull.mod": "@@SHA_MT@@",
            "AspectCrop.mod": "@@SHA_AC@@",
            "ShutterSound.mod": "@@SHA_SS@@",
            "FocusBracket.mod": "@@SHA_FB@@",
            "ScreenCal.mod": "@@SHA_SC@@",
            "zvc_fl4.ko": "@@SHA_KO@@",
            "zvc_ctl": "@@SHA_CTL@@",
        }[name]
        loader = loader.replace(key, sha256(src.read_bytes()))
    assert "@@" not in loader, "unreplaced loader placeholder"
    loader_bytes = loader.encode("utf-8")
    (OUT / "a7c-v50-start.sh").write_bytes(loader_bytes)

    autoexec = AUTOEXEC_TEMPLATE.replace("@@SHA_LOADER@@", sha256(loader_bytes))
    assert "@@" not in autoexec, "unreplaced autoexec placeholder"
    autoexec_bytes = autoexec.encode("utf-8")
    (OUT / "autoexec.v50.sh").write_bytes(autoexec_bytes)

    print("a7c-v50.tar        %7d  %s" % (len(tar_bytes), sha256(tar_bytes)))
    print("a7c-v50-start.sh  %7d  %s" % (len(loader_bytes), sha256(loader_bytes)))
    print("autoexec.v50.sh   %7d  %s" % (len(autoexec_bytes), sha256(autoexec_bytes)))
    for name, src, _dst, _mode in ARTIFACTS:
        print("  member %-18s %7d  %s" % (name, src.stat().st_size, sha256(src.read_bytes())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
