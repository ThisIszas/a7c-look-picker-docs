#!/bin/sh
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
TAR_SHA=15cdcdd8088e3b4b72f74bdd16b00e7160dbf77855e8583698ccf291daa9a905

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

install_artifact core.bin          "$RAM/mlv2/core.bin"         644 b04154aefd95cf86994b870f52034f5b66786a41b8d743e3dd472765cb830d2f
install_artifact mlv2.req          "$RAM/mlv2.req"              644 eb695f15331cedb0bb83944df8ce5edb05a8b2aa5d634ef0c4bd4e29778ff83c
install_artifact mlv2_guard        "$RAM/mlv2_guard"            700 f31dd44b4998af4787d807fc737c4656eec2463ab20742797ddf2be9459ca5b5
install_artifact LookPicker.mod    "$RAM/mods/LookPicker.mod"   644 98f4b4738c35ee5670efc8a13a83bb19b6dbbbaa4444913f24b1c48087ed14de
install_artifact MenuTouchFull.mod "$RAM/mods/MenuTouchFull.mod" 644 2737a87ff12e72cd8436384da0f1ed60081822b7fde71b9834fdf29b93c65e2e
install_artifact AspectCrop.mod      "$RAM/mods/AspectCrop.mod"      644 a03b643dd2c9d3bfaf3ad611d2a969665fa7523f4fe9a0d15aa6097b9cb1c8e7
install_artifact ShutterSound.mod   "$RAM/mods/ShutterSound.mod"   644 80c356b1768e7ac004567eda609c6c894ac6f89983bdcedfd7159101bd02be6d
install_artifact FocusBracket.mod  "$RAM/mods/FocusBracket.mod"  644 85bd300114b9d590b24540a4466fb4dcee16eea333b877a19396987958f18740
install_artifact ScreenCal.mod    "$RAM/mods/ScreenCal.mod"    644 72f8e76f7c2dd22dd0010fc0dacf57a9e75255971ee1d2bad5a7629201fc4258
install_artifact zvc_fl4.ko        "$RAM/zvc_fl4.ko"            644 cc8bc5de7c0db6a613d11c8b2556f6ad621f3a865814607bc5153db853649963
install_artifact zvc_ctl           "$RAM/zvc_ctl"               700 244c48ef266fbd0e588a4184ed90453398aa13f56e625a4577a0c79642e79c8b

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
