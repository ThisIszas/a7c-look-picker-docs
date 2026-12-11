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
    "b066b23a9bf0b827fadbaa6132d00cc1c2f6b5315e6bcd4f6cd6ee07caaeff6a "*)
        "$BB" sh /tmp/a7c-v50-start.sh &
        echo "A7C_V50_LAUNCHED" >> /tmp/a7c-v50-hit.log 2>&1
        ;;
    *)
        echo "A7C_V50_LOADER_PIN_MISMATCH got=$h" >> /tmp/a7c-v50-hit.log 2>&1
        ;;
esac
exit 0
