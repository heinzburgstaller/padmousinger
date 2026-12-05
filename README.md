# padmousinger

Control a Linux mouse and keyboard with a gamepad using a configurable button
chord in hold or toggle mode. An analog stick moves the pointer, configurable
buttons or analog triggers become left and right click, and optional mappings
turn buttons or axis directions into keyboard/media keys or relative mouse
events such as wheel scrolling.

`padmousinger` reads the controller through **evdev** and creates a virtual
mouse/keyboard through **uinput**. Events therefore enter at the kernel input
layer and work under **X11 and Wayland**, including display-manager login
screens, without a GUI helper.

The project is based on the evdev/uinput approach in the neighboring
`gamepad-mouse` project, but adds a simultaneous activation chord, analog
right-stick movement, configurable keyboard/media-key mappings, a validated
configuration file, and automated tests.

## Default controls

By default, mouse mode is active only while **all** of these buttons are held:

| Control | Linux event |
| --- | --- |
| Right thumbstick button | `BTN_THUMBR` |
| West face button | `BTN_WEST` |
| South face button | `BTN_SOUTH` |
| North face button | `BTN_NORTH` |
| East face button | `BTN_EAST` |

While that chord is active:

| Control | Mouse action |
| --- | --- |
| Right stick (`ABS_RX` / `ABS_RY`) | Analog relative movement |
| `BTN_TR` | Left mouse button |
| `BTN_TR2` or `ABS_RZ` above `0` | Right mouse button |

A quick gamepad press-and-release produces one mouse click: pressing emits a
mouse-button-down event and releasing emits the matching button-up event.
Holding the gamepad control keeps the mouse button held for click-and-drag; it
does not auto-repeat clicks. In hold mode, releasing any activation button stops
movement and releases any held virtual mouse button. Disconnect and normal
service shutdown also release held clicks and keyboard keys.

With `activation_mode = toggle`, pressing the complete chord turns mouse mode
on and releasing the buttons leaves it on. Release **every** activation button,
then press the complete chord again to turn it off. A partial release followed
by re-pressing one button does not toggle it, which prevents accidental changes
while adjusting your grip. Turning mouse mode off releases held clicks and
keyboard keys and resets acceleration.

While mouse mode is inactive, no output events are emitted. The source gamepad is
**not grabbed**, so applications can continue receiving its ordinary gamepad
events. With `device.grab_in_mouse_mode = true` (the default), activating mouse
mode exclusively grabs the selected evdev device. Other evdev and legacy
`/dev/input/js*` clients then stop receiving its ordinary gamepad events until
mouse mode is deactivated. Shutdown and disconnect cleanup also release the
grab. Set the option to `false` to allow gamepad input during mouse mode.

Dynamic grabbing has some boundaries. The event that completes the activation
chord, and events already queued by another application, cannot be recalled.
Applications can also retain stale button or axis state when the matching
release or centering event occurs while grabbed. The grab applies only to the
selected evdev interface; applications using hidraw/HIDAPI or a separate input
interface can still receive controller input.

> **Controller differences:** XInput-style controllers commonly expose R2 as
> digital `BTN_TR2`, while a DualShock 4 exposes it as analog `ABS_RZ`. The
> default `BTN_TR2 | ABS_RZ` accepts either source. Digital sources are pressed
> at value `1`; analog sources are pressed whenever their raw value is above
> `0`, independently of movement deadzones.

### Shipped keyboard, media, and mouse controls

The customizable [`padmousinger.ini`](padmousinger.ini) uses `ABS_X`/`ABS_Y`
for pointer movement and enables these additional mappings while mouse mode is
active:

| Control | Keyboard/media/mouse action |
| --- | --- |
| D-pad (`ABS_HAT0X` / `ABS_HAT0Y`) | Arrow keys |
| South face button (`BTN_SOUTH`) | Enter |
| East face button (`BTN_EAST`) | Escape |
| West face button (`BTN_WEST`) | Space |
| Start (`BTN_START`) | GNOME on-screen keyboard shortcut key |
| Mode/PS/Xbox button (`BTN_MODE`) | Left Super/Meta key |
| Right stick up/down (`ABS_RY`) | Mouse wheel up/down |
| Right stick left/right (`ABS_RX`) | Volume down/up |

D-pad directions and volume repeat while held. Wheel speed follows stick tilt
and accelerates during sustained full tilt for fast long-list scrolling. Every
source and target is configurable; see
[Keyboard, media-key, and mouse mappings](#keyboard-media-key-and-mouse-mappings).
The built-in defaults leave these optional mappings empty for compatibility
with existing configurations.

## Requirements

- Linux with evdev and uinput support
- Python 3.9 or newer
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
3. installs `/usr/local/bin/padmousinger.py`;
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

## Configuration

The shipped [`padmousinger.ini`](padmousinger.ini) contains every option and
comments. The built-in defaults used when options are omitted are:

```ini
[device]
path = auto
grab_in_mouse_mode = true

[mapping]
activation_mode = hold
activation_buttons = BTN_THUMBR, BTN_WEST, BTN_SOUTH, BTN_NORTH, BTN_EAST
move_x_axis = ABS_RX
move_y_axis = ABS_RY
left_click_button = BTN_TR
right_click_button = BTN_TR2 | ABS_RZ

[movement]
deadzone = 0.15
speed = 900
max_speed = 1800
response_curve = 1.5
acceleration_time = 1.2
direction_reset_angle = 60
updates_per_second = 100
invert_x = false
invert_y = false

[keyboard]
button_map =
axis_map =
axis_threshold = 0.5
axis_repeat_delay = 0.4
axis_repeat_interval = 0.15

[mouse]
axis_map =
deadzone = 0.15
speed = 12
max_speed = 60
acceleration_time = 2.0
response_curve = 1.0

[output]
device_name = padmousinger-virtual-mouse
```

| Option | Meaning |
| --- | --- |
| `device.path` | `auto`, an `/dev/input/eventX` path, or preferably a stable `/dev/input/by-id/...` symlink |
| `device.grab_in_mouse_mode` | Exclusively grab the selected evdev gamepad while mouse mode is active; defaults to `true` |
| `mapping.activation_mode` | `hold` while the full chord is held, or `toggle` to latch on each full, rearmed chord press |
| `activation_buttons` | Comma-separated digital buttons forming the activation chord |
| `move_x_axis`, `move_y_axis` | Analog stick axes used for pointer movement |
| `left_click_button`, `right_click_button` | One or more `BTN_*` / `ABS_*` click sources separated by `\|`; any source can press, and all must be released to release |
| `deadzone` | Center travel ignored, from `0` up to (but not including) `1` |
| `speed` | Full-tilt starting speed in relative pixels per second |
| `max_speed` | Full-tilt speed cap after sustained movement; must be at least `speed` |
| `response_curve` | Analog response exponent; `1` is linear and higher values improve small-tilt precision |
| `acceleration_time` | Seconds of sustained movement needed to reach `max_speed` |
| `direction_reset_angle` | Direction change in degrees that restarts acceleration |
| `updates_per_second` | Motion update frequency, from 1 to 1000 Hz |
| `invert_x`, `invert_y` | Reverse the corresponding stick direction |
| `keyboard.button_map` | Comma- or newline-separated `BTN_*:KEY_*` mappings; `SUPER_L` aliases `KEY_LEFTMETA` |
| `keyboard.axis_map` | Comma- or newline-separated `ABS_*-:KEY_*` / `ABS_*+:KEY_*` mappings |
| `keyboard.axis_threshold` | Normalized deflection that activates a keyboard-axis mapping, greater than `0` and at most `1` |
| `keyboard.axis_repeat_delay` | Seconds before a held keyboard-axis key starts repeating; may be `0` |
| `keyboard.axis_repeat_interval` | Seconds between held keyboard-axis repeat key taps; must be greater than `0` |
| `mouse.axis_map` | Comma- or newline-separated `ABS_*-:REL_*+` / `ABS_*+:REL_*-` mappings; either source or target direction may be reversed |
| `mouse.deadzone` | Center travel ignored for relative-mouse mappings, from `0` up to (but not including) `1`; independent of the keyboard threshold |
| `mouse.speed` | Base relative-event rate at full tilt before hold acceleration; must be greater than `0` |
| `mouse.max_speed` | Relative-event rate cap reached after sustained full tilt; must be at least `mouse.speed` |
| `mouse.acceleration_time` | Seconds of continuous full tilt needed to reach `mouse.max_speed`; must be greater than `0` |
| `mouse.response_curve` | Analog relative-event response exponent; `1` is linear and higher values slow partial tilts more |
| `output.device_name` | Name of the virtual evdev input device (at most 79 UTF-8 bytes) |

For example, `right_click_button = BTN_TR2 | ABS_RZ` works with either an
XInput-style digital trigger or a DualShock 4 analog trigger. A `BTN_*` source
is down at value `1` and up at `0`; an `ABS_*` source is down whenever its raw
value is greater than `0`. Alternatives form one OR group: pressing either
source presses the mouse button once, and releasing one source does not release
it while another source remains held. A device needs to advertise at least one
alternative from each click group. Existing single-`BTN_*` settings remain
valid. Click-axis thresholding does not use movement normalization or deadzones.

The daemon reads axis ranges from the actual device, normalizes diagonal
motion, rescales travel beyond the deadzone, and retains fractional pixel
remainders so slow stick movement is not lost.

### Analog speed and acceleration

Stick tilt and sustained movement work together. The deadzone-adjusted tilt is
raised to `response_curve`, so small stick movements remain precise while full
tilt starts at `speed`. Holding approximately the same direction then smoothly
raises the speed toward `max_speed` over `acceleration_time`.

Reducing tilt slows the pointer immediately, even after acceleration. Returning
to the deadzone, deactivating mouse mode, disconnecting, or turning by more than
`direction_reset_angle` resets the acceleration phase. Smaller adjustments do
not reset it. Movement uses elapsed time rather than update counts, so the
response stays consistent across update rates and delayed updates cannot cause
an unbounded jump.

| Desired adjustment | Setting |
| --- | --- |
| Faster long-distance movement | Increase `max_speed` |
| Reach maximum speed sooner | Decrease `acceleration_time` |
| More small-tilt precision | Increase `response_curve` |
| More immediate small-tilt response | Decrease `response_curve` |
| Reset acceleration on smaller turns | Decrease `direction_reset_angle` |

To restore the previous linear behavior without hold acceleration:

```ini
response_curve = 1
max_speed = 900
```

To disable only hold acceleration, set `max_speed` equal to `speed`.

### Keyboard, media-key, and mouse mappings

The optional `[keyboard]` section maps gamepad buttons and axis directions to
Linux `KEY_*` events. The optional `[mouse]` section maps axis directions to
Linux `REL_*` events. These mappings emit input only while mouse mode is active.
Button mappings follow the source press and release, including held keys. Source
key-repeat events (`value = 2`) are ignored. `SUPER_L` (or `KEY_SUPER_L`) is an
alias for evdev's `KEY_LEFTMETA`, so `BTN_MODE:SUPER_L` emits the left
Super/Meta key even though evdev does not define a `KEY_SUPER_L` constant.

```ini
[keyboard]
button_map =
    BTN_SOUTH:KEY_ENTER
    BTN_EAST:KEY_ESC
    BTN_WEST:KEY_SPACE
    BTN_START:KEY_ONSCREEN_KEYBOARD
    BTN_MODE:SUPER_L

axis_map =
    ABS_HAT0Y-:KEY_UP
    ABS_HAT0Y+:KEY_DOWN
    ABS_HAT0X-:KEY_LEFT
    ABS_HAT0X+:KEY_RIGHT
    ABS_RX-:KEY_VOLUMEDOWN
    ABS_RX+:KEY_VOLUMEUP

axis_threshold = 0.5
axis_repeat_delay = 0.4
axis_repeat_interval = 0.15

[mouse]
axis_map =
    ABS_RY-:REL_WHEEL+
    ABS_RY+:REL_WHEEL-
deadzone = 0.15
speed = 12
max_speed = 60
acceleration_time = 2.0
response_curve = 1.0
```

Entries can be separated by newlines, commas, or both. In an axis source, `-`
selects negative travel (normally up or left) and `+` selects positive travel
(normally down or right). Keyboard mappings activate at `axis_threshold`;
relative-mouse mappings use their independent `mouse.deadzone`. Returning
toward neutral deactivates the target. Moving directly between opposite key
mappings releases the old key before pressing the new one.

In a `[mouse]` target, the trailing `+` or `-` is the emitted relative-event
value. `REL_WHEEL+` scrolls up and `REL_WHEEL-` scrolls down. The source and
target directions are independent, so either can be reversed as needed.

Keyboard-axis mappings send an initial key press, then repeat after
`axis_repeat_delay`, spaced by `axis_repeat_interval`. Each repeat is a
release/press pair because libinput-based Wayland compositors discard kernel
`value = 2` repeat events.

Relative-mouse mappings also emit one event as soon as their direction becomes
active. Their base rate scales with deadzone-adjusted tilt:
`mouse.speed * tilt ** mouse.response_curve`. With the shipped `speed = 12` and
`response_curve = 1.0`, full tilt starts at 12 wheel steps per second, while
halfway between the mouse deadzone and full tilt produces 6 steps per second.
Higher response curves provide finer low-tilt control.

At least 95% raw deflection counts as full tilt. Continuously holding full tilt
smoothly accelerates the rate over `mouse.acceleration_time`, reaching
`mouse.max_speed` at actual full deflection. The shipped settings therefore
accelerate from 12 to 60 steps per second over 2 seconds for fast long-list
scrolling. Below full tilt, only analog deflection controls speed. Leaving full
tilt resets acceleration; setting `max_speed = speed` disables it.

Fractional events accumulate between updates so slow scrolling is not lost, and
there is no fixed repeat delay for relative events. The daemon's
`movement.updates_per_second` limits both key-repeat and analog relative-event
frequency. Neutralizing or reversing the axis, leaving mouse mode,
disconnecting, or shutting down releases any held key, stops relative events,
and resets acceleration and fractional progress.

Controllers with digital D-pad buttons can use entries such as
`BTN_DPAD_UP:KEY_UP` in `button_map` instead of HAT-axis entries. Controllers
with HAT axes should use `axis_map` as above.

A source button cannot also be an activation or click button. An axis used for
keyboard or mouse mappings cannot also move the pointer or act as a click
source, and a pointer-movement axis cannot also act as a click source.
Duplicate source controls, duplicate axis directions, and duplicate target keys
are rejected. This is why
the built-in defaults leave the maps empty: the legacy activation chord uses
the face buttons, and its default pointer mapping uses `ABS_RX`/`ABS_RY`.
Existing configurations can enable only the entries whose sources are free.

#### GNOME on-screen keyboard

GNOME provides a **Turn on-screen keyboard on or off** shortcut. The shipped
mapping makes Start emit `KEY_ONSCREEN_KEYBOARD`, but GNOME does not assign that
shortcut by default. Run this once as the logged-in desktop user (not through
`sudo`):

```bash
gsettings set org.gnome.settings-daemon.plugins.media-keys \
  on-screen-keyboard "['XF86OnScreenKeyboard']"
```

Start will then toggle GNOME's Screen Keyboard accessibility setting through
the native shortcut. The daemon does not call GNOME or access the user's
session bus, so this also works with the root-owned system service. On Wayland,
GNOME can still wait for a text field to receive focus before displaying the
keyboard; this is a native accessibility toggle, not an API that forces the
keyboard visible everywhere. Other desktops can map `BTN_START` to a different
key or remove the entry.

Automatic discovery selects the first device with every required button and
axis and at least one available alternative for each click setting. With
multiple controllers, set an explicit `/dev/input/by-id/` path;
`/dev/input/eventX` numbers can change across reboots or reconnects.

Unknown options, unknown event names, duplicate controls, and invalid ranges
are rejected with configuration errors rather than silently ignored.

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

## Tests

Install test dependencies in a virtual environment:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

Run unit and integration tests:

```bash
.venv/bin/pytest -m 'not e2e'
```

These tests need neither root nor hardware. They cover configuration
validation, hold/toggle chord transitions, analog response and hold acceleration,
digital/analog click alternatives and release behavior, HAT and analog-axis
key/wheel mappings, keyboard repeat timing, tilt-proportional wheel speed and
full-tilt acceleration, dynamic
gamepad grabbing and its cleanup, device discovery, output capabilities,
the real selector-based event loop with a fake gamepad, and interactive
installer configuration replacement/backup behavior.

### End-to-end uinput test

The E2E tests create **virtual gamepads**, start the real daemon, discover and
grab its virtual input output, inject events, and verify kernel-level mouse and
keyboard events. Coverage includes digital and analog-trigger mouse clicks,
keyboard buttons and the Super alias, HAT arrows, analog-volume repeats,
full-tilt wheel acceleration, and cleanup. A second source-device observer
checks that
ordinary gamepad events are suppressed during mouse mode and restored afterward.
The tests need no physical controller or display server and do not move the
desktop cursor because they grab the output device first.

It is opt-in and skips when `/dev/uinput` or a newly created virtual device is
missing or inaccessible:

```bash
PADMOUSINGER_E2E=1 .venv/bin/pytest -m e2e -s
```

Depending on udev permissions, it may need to run as root or with the non-root
permissions described above. Do not run another padmousinger instance with the
same test output name; test names include a unique suffix to avoid normal
collisions.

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

## Troubleshooting

- **No gamepad found:** check `--list-devices`, the configured mapping, USB or
  Bluetooth connection, and service logs. The daemon waits for a compatible
  device at boot and reconnects after disconnects.
- **A required button is missing:** inspect the pad with `evtest`; use a
  `BTN_* | ABS_*` click group when different controllers expose the same trigger
  as a digital button or an analog axis. At least one alternative must be
  available.
- **Permission denied:** use the default root service or configure udev and
  group access for both the gamepad and `/dev/uinput`.
- **Cannot grab the gamepad:** another process may hold its exclusive grab.
  Stop the conflicting input remapper, or set `grab_in_mouse_mode = false` if
  simultaneous gamepad and mouse input is intentional.
- **Gamepad input still reaches an application:** check that grabbing is
  enabled and review the service logs. Activation-boundary events can precede
  the grab, and hidraw/HIDAPI or separate input interfaces are not covered.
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
  shown above, focus a text field, and check GNOME Accessibility settings.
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
- **Wrong stick or direction:** verify `ABS_RX`/`ABS_RY` with `evtest` and use
  the inversion options if needed.
- **Movement speed feels wrong:** adjust `speed` for initial movement,
  `max_speed` for sustained movement, and `response_curve` for small-tilt
  precision. `updates_per_second` controls smoothness, not overall speed.

## License

MIT — see [LICENSE](LICENSE).
