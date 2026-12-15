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
  Bluetooth connection, and service logs. Automatic mode monitors every fully
  compatible gamepad; an explicit path monitors only that device. Hotplug
  rescans run roughly every 2 seconds, and the daemon reconnects after
  disconnects.
- **A required button is missing:** inspect the pad with `evtest`; use a
  `BTN_* | ABS_*` click group when different controllers expose the same trigger
  as a digital button or an analog axis. At least one alternative must be
  available. Enabled optional keyboard/mouse mapping sources must also be
  advertised by each fully compatible gamepad.
- **Another gamepad cannot activate or control mouse mode:** the first gamepad
  to complete the chord while idle owns the one global session, and only that
  owner controls or deactivates it. Check the logs for the active controller.
  Other pads remain ungrabbed and are ignored, and their activation attempts
  are not queued. After deactivation or an owner disconnect, make a fresh full
  chord; an already-held chord does not automatically take over. Use an explicit
  path or `--device` to pin one gamepad.
- **Permission denied:** use the default root service or configure
  [udev and group access](installation.md#optional-non-root-operation) for both
  the gamepad and `/dev/uinput`.
- **Cannot grab the gamepad:** another process may hold an exclusive grab on the
  active owner. Only the owner is grabbed; other pads remain ungrabbed. Stop the
  conflicting input remapper, or set `grab_in_mouse_mode = false` if simultaneous
  owner gamepad and mouse input is intentional.
- **Gamepad input still reaches an application:** only the active owner is
  grabbed; non-owning pads intentionally remain available to applications. Check
  that grabbing is enabled and review the service logs for the active controller.
  Activation-boundary events can precede the grab, and separate input interfaces
  are not covered. For a DS4, also check the installed hidraw rule and
  restart/reconnect guidance below. Other hidraw/HIDAPI controller types are not
  covered. See [grabbing and limitations](controls.md#grabbing-and-limitations).
- **An application retains a stuck gamepad control:** dynamic grabbing of the
  owner does not replay releases or axis centering hidden during the grab.
  Press/release or recenter the affected control again after leaving mouse mode.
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

## DS4 input still reaches Steam

The system installer restricts supported physical DS4 hidraw nodes so Steam can
use the grabbable evdev interface instead. First fully restart Steam or reconnect
the controller once; changing permissions cannot revoke an already-open hidraw
descriptor. No Steam controller setting needs to be changed.

Find the current DS4 nodes through `/dev/input/by-id/`, then inspect their
permissions and consumers (replace both `X` values with the actual numbers):

```bash
getfacl /dev/hidrawX
sudo lsof /dev/input/eventX /dev/hidrawX
```

With the rule active, the matched hidraw node is root-only (`0600`) and has no
effective desktop-user `uaccess` ACL. Its evdev node remains available, and the
controller still has its Sony/PlayStation identity. If Steam still holds hidraw
after a restart, reconnect the DS4 and verify that
`/etc/udev/rules.d/61-padmousinger-ds4.rules` exists.

To verify the evdev grab independently, run a second observer without `--grab`:

```bash
sudo evtest /dev/input/eventX
```

For the gamepad that owns mouse mode, new stick and button events should reach
that observer while mouse mode is inactive and stop after the
activation-boundary events when it becomes active. If this observer stops but
Big Picture still reacts, Steam is still using a different input path. Recenter
sticks and release buttons after deactivation to clear any state retained across
the dynamic grab.
