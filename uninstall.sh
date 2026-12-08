#!/usr/bin/env bash
# Remove the padmousinger service. Pass --purge to remove its configuration too.
set -euo pipefail

DS4_UDEV_RULE="61-padmousinger-ds4.rules"

# Kept separate from main() so removal and udev reload ordering can be tested
# with temporary files and a mock udevadm, without root or host device changes.
remove_ds4_udev_rule() {
    local rules_dir="$1"

    rm -f "$rules_dir/$DS4_UDEV_RULE"
    udevadm control --reload-rules
    udevadm trigger --action=change --subsystem-match=hidraw --settle
}

main() {
    if [[ $EUID -ne 0 ]]; then
        echo "Please run as root: sudo ./uninstall.sh [--purge]" >&2
        exit 1
    fi

    local PURGE=false
    if [[ $# -gt 1 || ( $# -eq 1 && $1 != "--purge" ) ]]; then
        echo "Usage: sudo ./uninstall.sh [--purge]" >&2
        exit 2
    fi
    if [[ $# -eq 1 ]]; then
        PURGE=true
    fi

    local ds4_udev_path="/etc/udev/rules.d/$DS4_UDEV_RULE"
    if [[ -e "$ds4_udev_path" ]] && ! command -v udevadm >/dev/null 2>&1; then
        echo "udevadm is required to restore controller permissions." >&2
        exit 1
    fi

    systemctl disable --now padmousinger.service 2>/dev/null || true

    local ds4_rule_removed=false
    if [[ -e "$ds4_udev_path" ]]; then
        remove_ds4_udev_rule /etc/udev/rules.d
        ds4_rule_removed=true
    fi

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

    if [[ "$ds4_rule_removed" == true ]]; then
        echo "Restored standard DS4 hidraw permissions."
        echo "If Steam or the DS4 was already in use, restart Steam or reconnect the DS4 once."
    fi
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
