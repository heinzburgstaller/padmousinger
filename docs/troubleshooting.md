# Troubleshooting

[← Back to README](../README.md) · [Controls](controls.md) ·
[Configuration](configuration.md) · [Installation](installation.md)

## Find your controller's event names

Install and run `evtest`:

```bash
sudo apt-get install evtest
sudo evtest
```

Select the gamepad, then move the sticks and D-pad and press buttons. The
reported `BTN_*` and `ABS_*` names can be copied into the configuration. A D-pad
may appear as `BTN_DPAD_*` buttons or as `ABS_HAT0X`/`ABS_HAT0Y` values of `-1`,
`0`, and `1`. The daemon checks required controls, including optional keyboard
mapping sources, while allowing unavailable click alternatives to remain
unadvertised when another source in the same `|` group is present.

## Common issues

- **No gamepad found:** check `--list-devices`, the configured mapping, USB or
  Bluetooth connection, and service logs. The daemon waits for a compatible
  device at boot and reconnects after disconnects.
- **A required button is missing:** inspect the pad with `evtest`; use a
  `BTN_* | ABS_*` click group when different controllers expose the same trigger
  as a digital button or an analog axis. At least one alternative must be
  available.
- **Permission denied:** use the default root service or configure
  [udev and group access](installation.md#optional-non-root-operation) for both
  the gamepad and `/dev/uinput`.
- **Cannot grab the gamepad:** another process may hold its exclusive grab.
  Stop the conflicting input remapper, or set `grab_in_mouse_mode = false` if
  simultaneous gamepad and mouse input is intentional.
- **Gamepad input still reaches an application:** check that grabbing is
  enabled and review the service logs. Activation-boundary events can precede
  the grab, and hidraw/HIDAPI or separate input interfaces are not covered. See
  [grabbing and limitations](controls.md#grabbing-and-limitations).
- **An application retains a stuck gamepad control:** dynamic grabbing does not
  replay releases or axis centering hidden during the grab. Press/release or
  recenter the affected control again after leaving mouse mode.
- **A configured keyboard control is rejected:** check that its source is not
  also an activation/click button or pointer axis, and that no target key is
  assigned more than once.
- **The D-pad does nothing:** use `evtest` to determine whether it reports
  `BTN_DPAD_*` buttons for `button_map` or `ABS_HAT0X`/`ABS_HAT0Y` values for
  `axis_map`.
- **Start does not toggle GNOME's keyboard:** configure the
  `org.gnome.settings-daemon.plugins.media-keys on-screen-keyboard` shortcut as
  shown in [GNOME on-screen keyboard](configuration.md#gnome-on-screen-keyboard),
  focus a text field, and check GNOME Accessibility settings.
- **Volume repeats too quickly or slowly:** increase
  `keyboard.axis_repeat_interval` to slow repeats or decrease it to speed them
  up; `keyboard.axis_repeat_delay` controls the initial delay.
- **Wheel scrolling is too fast or slow:** adjust `mouse.speed` for ordinary
  analog scrolling and `mouse.max_speed` for sustained full-tilt scrolling.
  `mouse.acceleration_time` controls how quickly the higher cap is reached.
  Increase `mouse.response_curve` for finer partial-tilt control, or adjust
  `mouse.deadzone` to change how early scrolling starts.
- **Pointer moves by itself:** increase `deadzone` to compensate for stick
  drift, then restart the service.
- **Wrong stick or direction:** verify the configured `move_x_axis` and
  `move_y_axis` with `evtest` and use the inversion options if needed.
- **Movement speed feels wrong:** adjust `speed` for initial movement,
  `max_speed` for sustained movement, and `response_curve` for small-tilt
  precision. `updates_per_second` controls smoothness, not overall speed. See
  [analog speed and acceleration](configuration.md#analog-speed-and-acceleration).
