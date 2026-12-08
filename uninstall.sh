#!/usr/bin/env bash
# Remove the padmousinger service. Pass --purge to remove its configuration too.
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
    echo "Please run as root: sudo ./uninstall.sh [--purge]" >&2
    exit 1
fi

PURGE=false
if [[ $# -gt 1 || ( $# -eq 1 && $1 != "--purge" ) ]]; then
    echo "Usage: sudo ./uninstall.sh [--purge]" >&2
    exit 2
fi
if [[ $# -eq 1 ]]; then
    PURGE=true
fi

systemctl disable --now padmousinger.service 2>/dev/null || true
rm -f /etc/systemd/system/padmousinger.service
rm -f /usr/local/bin/padmousinger.py
rm -rf /usr/local/lib/padmousinger
systemctl daemon-reload

if [[ "$PURGE" == true ]]; then
    rm -f /etc/padmousinger/padmousinger.ini
    rmdir /etc/padmousinger 2>/dev/null || true
    echo "Removed the service, executable, and managed configuration."
else
    echo "Removed the service and executable; preserved /etc/padmousinger/padmousinger.ini."
fi

echo "Left /etc/modules-load.d/padmousinger-uinput.conf in place; remove it manually if unused."
