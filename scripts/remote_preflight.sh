#!/usr/bin/env bash
# Read-only Linux SBC inventory. Works with Orange Pi and Raspberry Pi.
set -u
export LC_ALL=C

run() {
    printf '\n###'
    printf ' %q' "$@"
    printf '\n'
    if ! command -v "$1" >/dev/null 2>&1; then
        printf 'MISSING: %s\n' "$1"
        return
    fi
    "$@"
    local status=$?
    printf '[exit=%s]\n' "$status"
}

printf 'Read-only preflight; generated on remote host.\n'
run date -Is
run hostname
run id
run hostnamectl
run uname -a
run cat /etc/os-release
run cat /proc/device-tree/model
run uname -m
run free -h
run ip -br addr
run lsusb
run lsusb -t
run cat /proc/asound/cards
run arecord -l
run aplay -l
run v4l2-ctl --list-devices
run ls -l /dev/v4l/by-id /dev/v4l/by-path
for zone in /sys/class/thermal/thermal_zone*; do
    [ -d "$zone" ] || continue
    run cat "$zone/type" "$zone/temp"
done
if command -v vcgencmd >/dev/null 2>&1; then
    run vcgencmd get_throttled
    run vcgencmd measure_temp
fi
run loginctl list-sessions --no-legend
run systemctl get-default
run systemctl is-active display-manager
run dpkg-query -W -f='${binary:Package} ${Version} ${db:Status-Status}\n' raspberrypi-ui-mods labwc wayfire wayvnc realvnc-vnc-server rpi-connect xserver-xorg-core
run pgrep -a -f '(^|/)(labwc|wayfire|wayvnc|Xorg|Xwayland|vncserver|vnc-server|rpi-connect)( |$)'
run journalctl -b -k --no-pager -p warning -n 100
