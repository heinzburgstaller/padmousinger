# Installation

[← Back to README](../README.md) · [Controls](controls.md) ·
[Configuration](configuration.md) · [Troubleshooting](troubleshooting.md)

## Requirements

- Linux with evdev and uinput support
- Python 3.10 or newer
- `python-evdev` (`python3-evdev` on Debian, Ubuntu, and Pop!_OS)
- systemd for the supplied service and installer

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
5. validates the configuration; and
6. enables and starts `padmousinger.service`.

The default service runs as root because it must read `/dev/input/event*` and
write `/dev/uinput`.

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

`--device` overrides `device.path` for that invocation.

## Optional non-root operation

The supplied udev rule grants the `input` group access to `/dev/uinput`. Your
user also needs read access to the source gamepad, commonly through the same
group:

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

The `uinput` modules-load file is left in place because another application may
use it; remove `/etc/modules-load.d/padmousinger-uinput.conf` manually if it is
no longer needed.
