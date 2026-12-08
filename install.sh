#!/usr/bin/env bash
# Install padmousinger as a root-owned system service.
set -euo pipefail

DS4_UDEV_RULE="61-padmousinger-ds4.rules"

# Kept separate from main() so its prompt and backup behavior can be tested
# without root, apt, or systemctl.
install_config() {
    local source_config="$1"
    local target_config="$2"
    local reply=""
    local backup=""

    if [[ ! -e "$target_config" ]]; then
        install -m 644 "$source_config" "$target_config"
        echo "Installed $target_config"
        return
    fi

    if cmp -s "$source_config" "$target_config"; then
        echo "Configuration unchanged: $target_config"
        return
    fi

    echo "Existing configuration differs from $source_config"
    if command -v diff >/dev/null 2>&1; then
        # A differing file makes diff return 1, which is expected here.
        diff -u --label current --label new "$target_config" "$source_config" || true
    fi
    printf "Overwrite %s with the project configuration? [y/N] " "$target_config"
    IFS= read -r reply || true
    echo

    case "$reply" in
        y|Y|yes|YES|Yes)
            backup="${target_config}.bak.$(date +%Y%m%d-%H%M%S)"
            cp -a "$target_config" "$backup"
            install -m 644 "$source_config" "$target_config"
            echo "Replaced configuration; previous version saved to $backup"
            ;;
        *)
            echo "Preserved existing $target_config"
            ;;
    esac
}

# Kept separate from main() so the complete runtime layout can be tested in a
# temporary directory without root, apt, or systemctl.
install_runtime() {
    local source_dir="$1"
    local runtime_dir="$2"
    local launcher_path="$3"

    install -d -m 755 "$runtime_dir/padmousinger" "$(dirname "$launcher_path")"
    install -m 755 "$source_dir/padmousinger.py" "$runtime_dir/padmousinger.py"
    install -m 644 "$source_dir"/padmousinger/*.py "$runtime_dir/padmousinger/"
    ln -sfn "$runtime_dir/padmousinger.py" "$launcher_path"
    echo "Installed runtime files in $runtime_dir"
    echo "Installed launcher $launcher_path"
}

# Kept separate from main() so the managed udev rule can be staged and tested
# without root or changing the host's device permissions.
install_ds4_udev_rule() {
    local source_dir="$1"
    local rules_dir="$2"

    install -d -m 755 "$rules_dir"
    install -m 644 \
        "$source_dir/$DS4_UDEV_RULE" "$rules_dir/$DS4_UDEV_RULE"
    echo "Installed $rules_dir/$DS4_UDEV_RULE"
}

main() {
    if [[ $EUID -ne 0 ]]; then
        echo "Please run as root: sudo ./install.sh" >&2
        exit 1
    fi

    local HERE
    local PYTHON=/usr/bin/python3
    HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

    if [[ ! -x "$PYTHON" ]]; then
        echo "$PYTHON is required." >&2
        exit 1
    fi
    if ! command -v udevadm >/dev/null 2>&1; then
        echo "udevadm is required to install controller permissions." >&2
        exit 1
    fi

    if command -v apt-get >/dev/null 2>&1; then
        echo "==> Installing python3-evdev"
        apt-get update -qq
        apt-get install -y python3-evdev
    elif ! "$PYTHON" -c 'import evdev' >/dev/null 2>&1; then
        echo "Install python-evdev with your distribution's package manager, then retry." >&2
        exit 1
    fi

    echo "==> Enabling the uinput kernel module"
    if ! modprobe uinput; then
        echo "Warning: modprobe uinput failed; check your kernel configuration." >&2
    fi
    echo uinput > /etc/modules-load.d/padmousinger-uinput.conf

    echo "==> Installing runtime files"
    install_runtime \
        "$HERE" /usr/local/lib/padmousinger /usr/local/bin/padmousinger.py
    install -m 644 "$HERE/padmousinger.service" /etc/systemd/system/padmousinger.service
    install -d -m 755 /etc/padmousinger
    install_config "$HERE/padmousinger.ini" /etc/padmousinger/padmousinger.ini

    echo "==> Validating configuration"
    "$PYTHON" /usr/local/bin/padmousinger.py \
        --config /etc/padmousinger/padmousinger.ini --check-config

    echo "==> Keeping DualShock 4 clients on the grabbable evdev interface"
    install_ds4_udev_rule "$HERE" /etc/udev/rules.d
    udevadm control --reload-rules
    udevadm trigger --action=change --subsystem-match=hidraw --settle

    echo "==> Enabling and starting padmousinger.service"
    systemctl daemon-reload
    systemctl enable padmousinger.service
    # restart also starts a new installation and activates upgraded code.
    systemctl restart padmousinger.service
    systemctl --no-pager --lines=0 status padmousinger.service || true

    echo "Installed. Edit /etc/padmousinger/padmousinger.ini, then run:"
    echo "  sudo systemctl restart padmousinger"
    echo "DS4 hidraw is now root-only so Steam can use evdev; uninstalling restores it."
    echo "If Steam or the DS4 was already in use, restart Steam or reconnect the DS4 once."
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
