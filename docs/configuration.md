# Configuration

[← Back to README](../README.md) · [Controls](controls.md) ·
[Installation](installation.md) · [Troubleshooting](troubleshooting.md)

## Built-in defaults and option reference

The shipped [`padmousinger.ini`](../padmousinger.ini) contains every option and
comments. The built-in defaults used when options are omitted are:

```ini
[device]
path = auto
grab_in_mouse_mode = true

[mapping]
activation_mode = toggle
activation_buttons = BTN_THUMBL, BTN_THUMBR, BTN_TL
move_x_axis = ABS_X
move_y_axis = ABS_Y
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
    BTN_SOUTH:KEY_ENTER
    BTN_EAST:KEY_ESC
    BTN_NORTH:KEY_TAB
    BTN_WEST:KEY_SPACE
    BTN_START:KEY_ONSCREEN_KEYBOARD
    BTN_SELECT:KEY_LEFTSHIFT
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

[output]
device_name = padmousinger-virtual-mouse
```

| Option | Meaning |
| --- | --- |
| `device.path` | `auto` to monitor all fully compatible gamepads, or an explicit `/dev/input/eventX` path / stable `/dev/input/by-id/...` symlink to pin one |
| `device.grab_in_mouse_mode` | Exclusively grab only the owning evdev gamepad while mouse mode is active; defaults to `true` |
| `mapping.activation_mode` | `hold` while the full chord is held, or `toggle` to latch on each full, rearmed chord press |
| `mapping.activation_buttons` | Comma-separated digital buttons forming the activation chord |
| `mapping.move_x_axis`, `mapping.move_y_axis` | Analog stick axes used for pointer movement |
| `mapping.left_click_button`, `mapping.right_click_button` | One or more `BTN_*` / `ABS_*` click sources separated by `\|`; any source can press, and all must be released to release |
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
| `output.device_name` | Name of the one shared, persistent virtual evdev input device (at most 79 UTF-8 bytes) |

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

## Analog speed and acceleration

Stick tilt and sustained movement work together. The deadzone-adjusted tilt is
raised to `response_curve`, so small stick movements remain precise while full
tilt starts at `speed`. Holding approximately the same direction then smoothly
raises the speed toward `max_speed` over `acceleration_time`.

Reducing tilt slows the pointer immediately, even after acceleration. Returning
to the deadzone, deactivating mouse mode, an owner disconnect, or turning by
more than `direction_reset_angle` resets the acceleration phase. Smaller
adjustments do not reset it. Movement uses elapsed time rather than update counts, so the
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

## Keyboard, media-key, and mouse mappings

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
    BTN_NORTH:KEY_TAB
    BTN_WEST:KEY_SPACE
    BTN_START:KEY_ONSCREEN_KEYBOARD
    BTN_SELECT:KEY_LEFTSHIFT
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
frequency. Neutralizing or reversing the axis, leaving mouse mode, an owner
disconnect, or shutting down releases any held key, stops relative events, and
resets acceleration and fractional progress.

Controllers with digital D-pad buttons can use entries such as
`BTN_DPAD_UP:KEY_UP` in `button_map` instead of HAT-axis entries. Controllers
with HAT axes should use `axis_map` as above.

A source button cannot also be an activation or click button. An axis used for
keyboard or mouse mappings cannot also move the pointer or act as a click
source, and a pointer-movement axis cannot also act as a click source.
Duplicate source controls, duplicate axis directions, and duplicate target keys
are rejected. The shipped defaults use the left stick for movement and the
face buttons, D-pad, right stick, and Select/Start/Mode for optional keyboard,
media, and mouse mappings. Existing configurations that used the legacy
activation chord and right-stick movement may need to adjust which controls
they enable.

### GNOME on-screen keyboard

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

## Automatic discovery and configuration validation

`device.path = auto` monitors **all** fully compatible gamepads instead of
selecting only the first one. A fully compatible gamepad advertises every
required activation and movement control, every enabled optional keyboard/mouse
mapping source, and at least one source in each `|` click-alternative group.
An explicit `device.path` or `--device` pins padmousinger to that single gamepad.
Prefer a stable `/dev/input/by-id/` path for explicit selection;
`/dev/input/eventX` numbers can change across reboots or reconnects.

All compatible gamepads share one global mouse mode and one persistent virtual
output. While mouse mode is idle, the first gamepad to complete the chord owns
the session. Only the owner controls mapped outputs or deactivates mouse mode.
In toggle mode, the owner must use the normal rearmed sequence: release every
activation button, then press the full chord again. In hold mode, the session
ends when the owner releases any chord button. Other gamepads remain ungrabbed
and are ignored by padmousinger; when grabbing is enabled, only the owner is
grabbed.

Activation attempts during another owner's session are not queued. After
deactivation or an owner disconnect, the next owner must make a fresh full
chord; chords already held on other pads do not cause an automatic handoff.
Hotplug rescans run roughly every 2 seconds, and logs identify the active
controller.

Unknown options, unknown event names, duplicate controls, and invalid ranges
are rejected with configuration errors rather than silently ignored.
