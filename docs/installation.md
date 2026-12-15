# Installation

[← Back to README](../README.md) · [Controls](controls.md) ·
[Configuration](configuration.md) · [Troubleshooting](troubleshooting.md)

## Requirements

- Linux with evdev and uinput support
- Python 3.10 or newer
- `python-evdev` (`python3-evdev` on Debian, Ubuntu, and Pop!_OS)
- systemd and udev for the supplied service and installer

No display server, physical mouse, or physical keyboard is required to emit
input events. Desktop-specific actions such as GNOME's on-screen keyboard
naturally require a running desktop session.

## Install as a system service

```bash
cd padmousinger
sudo ./install.sh
```

The installer:

1. installs `python3-evdev` on apt-based systems;
2. loads `uinput` and configures it to load at boot;
3. installs the Python package under `/usr/local/lib/padmousinger/` and the
   compatibility launcher at `/usr/local/bin/padmousinger.py`;
4. installs `/etc/padmousinger/padmousinger.ini`; if a different configuration
   already exists, shows a diff and asks before replacing it;
5. installs a targeted DualShock 4 udev rule that keeps Steam and other
   evdev-capable clients off the physical controller's hidraw interface;
6. validates the configuration; and
7. enables and starts `padmousinger.service`.

The default service runs as root because it must read `/dev/input/event*` and
write `/dev/uinput`.

For DualShock 4 and DS4 Slim controllers (`054c:05c4` and `054c:09cc`, over USB
or Bluetooth), the installed `/etc/udev/rules.d/61-padmousinger-ds4.rules`
removes the desktop-user hidraw grant from Valve's standard Steam rule and sets
those hidraw nodes to root-only. Steam can then fall back to the physical DS4's
evdev interface, which padmousinger can grab in mouse mode. The controller's
PlayStation identity is unchanged; no virtual Xbox controller is created.

This is a system-wide restriction on hidraw devices with the matched DS4 IDs,
not a Steam-specific setting. Virtual devices deliberately reusing those IDs can
also match. Other applications that require direct DS4 hidraw access
and HIDAPI-specific features may be affected. The separate evdev gamepad,
motion-sensor, and touchpad interfaces are not removed.

Permissions cannot revoke a hidraw descriptor that Steam already has open. If
Steam or an already-connected DS4 was in use during installation, fully restart
Steam or disconnect and reconnect the controller once. Subsequent connections
and reboots apply the rule automatically. Uninstalling removes the rule and
restores Valve's standard hidraw permissions.

An identical existing configuration is left unchanged. When the files differ,
the installer defaults to keeping the existing file; answer `y` to replace it.
A confirmed replacement saves the previous file as
`padmousinger.ini.bak.YYYYMMDD-HHMMSS` in the same directory. If installer input
is not interactive, end-of-input also preserves the existing configuration.

### Manage the service

```bash
sudo systemctl status padmousinger
journalctl -u padmousinger -e
sudo systemctl restart padmousinger
sudo systemctl stop padmousinger
sudo systemctl disable --now padmousinger
```

After editing `/etc/padmousinger/padmousinger.ini`, validate and restart:

```bash
/usr/bin/python3 /usr/local/bin/padmousinger.py \
  --config /etc/padmousinger/padmousinger.ini --check-config
sudo systemctl restart padmousinger
```

Configuration is loaded at startup; it is not hot-reloaded.

## Run manually

Running manually does not install the DS4 hidraw rule described above. Steam's
DS4 HIDAPI path can therefore continue to bypass the evdev grab unless the rule
is installed separately.

Install the dependency with your distribution, or use a virtual environment:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

On minimal Debian/Ubuntu installations, `python3-venv` may need to be installed
first. Then run:

```bash
# With the distro python3-evdev package:
python3 ./padmousinger.py --config ./padmousinger.ini

# Or with the virtual environment:
.venv/bin/python ./padmousinger.py --config ./padmousinger.ini
```

Useful diagnostic commands:

```bash
python3 ./padmousinger.py --list-devices
python3 ./padmousinger.py --config ./padmousinger.ini --check-config
python3 ./padmousinger.py --device /dev/input/by-id/YOUR-PAD \
  --config ./padmousinger.ini --verbose
```

`--device` overrides `device.path` for that invocation and pins padmousinger to
that single gamepad. By contrast, `device.path = auto` monitors all fully
compatible gamepads; see
[automatic discovery](configuration.md#automatic-discovery-and-configuration-validation).

## Optional non-root operation

The supplied udev rule grants the `input` group access to `/dev/uinput`. Your
user also needs read access to each source gamepad used by automatic discovery,
or to the pinned gamepad, commonly through the same group:

```bash
sudo install -m 644 99-padmousinger-uinput.rules \
  /etc/udev/rules.d/99-padmousinger-uinput.rules
sudo udevadm control --reload-rules
sudo udevadm trigger /dev/uinput
sudo usermod -aG input "$USER"
```

Log out and back in after changing group membership. Membership in `input`
allows reading keyboard and other input devices too; review that security
tradeoff before choosing this setup. The system service intentionally does not
install this rule by default.

## Uninstall

Preserve the configuration:

```bash
sudo ./uninstall.sh
```

Also remove the managed configuration file:

```bash
sudo ./uninstall.sh --purge
```

The DS4 udev rule is removed and normal hidraw permissions are restored. If
Steam or the controller was already in use, restart Steam or reconnect the DS4
once to complete that restoration. The `uinput` modules-load file is left in
place because another application may use it; remove
`/etc/modules-load.d/padmousinger-uinput.conf` manually if it is no longer
needed.
