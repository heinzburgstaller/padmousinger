# padmousinger

Control a Linux mouse and keyboard with a gamepad using a configurable button
chord in hold or toggle mode. An analog stick moves the pointer, configurable
buttons or analog triggers become left and right click, and optional mappings
turn buttons or axis directions into keyboard/media keys or relative mouse
events such as wheel scrolling.

Inspired from https://github.com/tpastorello/gamepad-mouse.

`padmousinger` reads the controller through **evdev** and creates a virtual
mouse/keyboard through **uinput**. Events therefore enter at the kernel input
layer and work under **X11 and Wayland**, including display-manager login
screens, without a GUI helper.

## Features

- Configurable simultaneous activation chord with hold and toggle modes.
- Analog pointer movement with deadzones, response curves, hold acceleration,
  direction inversion, and configurable update rates.
- Left/right clicks from digital buttons or analog triggers, including
  click-and-drag and cleanup on deactivation, owner disconnect, and shutdown.
- Optional keyboard, media-key, D-pad, wheel, and other relative-mouse mappings.
- Automatic monitoring of all fully compatible gamepads, or pinned single-device
  selection with an explicit path.
- One global mouse mode owned by the first gamepad to complete the chord while
  idle, with a shared persistent virtual output.
- Dynamic grabbing of only the owning gamepad while mouse mode is active.
- Installer-managed DS4 hidraw restrictions that keep Steam on grabbable evdev.
- Validated configuration and automated tests.

The project is based on the evdev/uinput approach in the inspiring
[gamepad-mouse](https://github.com/tpastorello/gamepad-mouse) project, but adds a simultaneous activation chord, analog
stick movement, configurable keyboard/media-key mappings, a validated
configuration file, and automated tests.

## Quick start

Install padmousinger as a system service:

```bash
cd padmousinger
sudo ./install.sh
```

See [Requirements and installation](docs/installation.md) for prerequisites,
manual running, service management, non-root operation, and uninstallation. The
[controls guide](docs/controls.md) explains the default activation chord and all
shipped mappings. To customize behavior, edit the configuration as described in
the [configuration guide](docs/configuration.md).

## Documentation

- [Controls](docs/controls.md) — default and shipped controls, activation modes,
  multi-controller ownership, clicks, grabbing, and controller limitations.
- [Installation](docs/installation.md) — requirements, system service, manual
  running, service management, non-root operation, and uninstallation.
- [Configuration](docs/configuration.md) — defaults, option reference, movement,
  mappings, GNOME on-screen keyboard setup, discovery, and validation.
- [Testing](docs/testing.md) — unit, integration, installer, and opt-in uinput
  end-to-end tests.
- [Troubleshooting](docs/troubleshooting.md) — discovering controller events and
  solving common setup, input, and movement problems.

## License

MIT — see [LICENSE](LICENSE).
