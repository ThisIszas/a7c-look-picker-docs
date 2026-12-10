#!/bin/sh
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
    "09472a22b20253d1e654e0045ca86f9efd71868626f0570c45e7c0477ab09924 "*)
        "$BB" sh /tmp/a7c-v50-start.sh &
        echo "A7C_V50_LAUNCHED" >> /tmp/a7c-v50-hit.log 2>&1
        ;;
    *)
        echo "A7C_V50_LOADER_PIN_MISMATCH got=$h" >> /tmp/a7c-v50-hit.log 2>&1
        ;;
esac
exit 0
