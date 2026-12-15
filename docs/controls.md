# Controls

[← Back to README](../README.md) · [Configuration](configuration.md) ·
[Troubleshooting](troubleshooting.md)

## Default controls

The shipped [`padmousinger.ini`](../padmousinger.ini) defaults to
`activation_mode = toggle` with this activation chord:

| Control | Linux event |
| --- | --- |
| Left thumbstick button | `BTN_THUMBL` |
| Right thumbstick button | `BTN_THUMBR` |
| Left shoulder button | `BTN_TL` |

While mouse mode is idle, press the complete chord to turn it on; the owner then
releases every button and presses the full chord again to turn it off. A partial
release followed by re-pressing one button does not toggle the mode, which
prevents accidental changes while adjusting your grip. Set
`activation_mode = hold` to activate mouse mode only while **all** chord buttons
on the owner are held instead.

While mouse mode is active:

| Control | Mouse action |
| --- | --- |
| Left stick (`ABS_X` / `ABS_Y`) | Analog relative movement |
| `BTN_TR` | Left mouse button |
| `BTN_TR2` or `ABS_RZ` above `0` | Right mouse button |

> **Controller differences:** XInput-style controllers commonly expose R2 as
> digital `BTN_TR2`, while a DualShock 4 exposes it as analog `ABS_RZ`. The
> default `BTN_TR2 | ABS_RZ` accepts either source. Digital sources are pressed
> at value `1`; analog sources are pressed whenever their raw value is above
> `0`, independently of movement deadzones.

> **XInput face-button labeling:** On XInput-style (Xbox) controllers the
> physical North and West face buttons are swapped relative to the Linux evdev
> naming, so `BTN_NORTH` is the physical West (Y) button and `BTN_WEST` is the
> physical North (X) button. The shipped keyboard mappings use the evdev names,
> which match the Linux kernel regardless of controller labeling.

### Clicks, hold mode, and toggle mode

A quick gamepad press-and-release produces one mouse click: pressing emits a
mouse-button-down event and releasing emits the matching button-up event.
Holding the gamepad control keeps the mouse button held for click-and-drag; it
does not auto-repeat clicks. In hold mode, releasing any activation button on
the owner stops movement and releases any held virtual mouse button. Owner
disconnect and normal service shutdown also release held clicks and keyboard
keys.

With `activation_mode = toggle` (the shipped default), pressing the complete
chord turns mouse mode on and releasing the buttons leaves it on. The owner must
release **every** activation button, then press the complete chord again to turn
it off. A partial release followed by re-pressing one button does not toggle it,
which prevents accidental changes while adjusting your grip. Turning mouse mode
off releases held clicks and keyboard keys and resets acceleration.

With `activation_mode = hold`, mouse mode is active only while **all** chord
buttons on the owner are held; releasing any one of them deactivates the mode.

### Automatic discovery and controller ownership

With `device.path = auto`, padmousinger monitors all fully compatible gamepads;
an explicit `device.path` or `--device` pins one gamepad. Hotplug rescans run
roughly every 2 seconds, and logs identify the active controller.

All source gamepads share one global mouse mode and one persistent virtual
output. While mouse mode is idle, the first gamepad to complete the chord owns
the session. Only the owner controls mouse mode or deactivates it, using the
mode-specific rules above. Other gamepads remain ungrabbed and are ignored by
padmousinger during the session.

Activation attempts on non-owning pads are not queued. After deactivation or an
owner disconnect, the next session requires a fresh full chord; a chord already
held on another pad does not automatically take over.

### Grabbing and limitations

While mouse mode is inactive, no output events are emitted and no source
gamepad is grabbed, so applications can continue receiving ordinary gamepad
events. With `device.grab_in_mouse_mode = true` (the default), activating mouse
mode exclusively grabs only the owning evdev device. Other evdev and legacy
`/dev/input/js*` clients then stop receiving the owner's ordinary gamepad events
until mouse mode is deactivated. Non-owning pads remain ungrabbed. Shutdown and
owner-disconnect cleanup also release the grab. Set the option to `false` to
leave the owner ungrabbed and allow its gamepad input during mouse mode.

Dynamic grabbing has some boundaries. The event that completes the activation
chord, and events already queued by another application, cannot be recalled.
Applications can also retain stale button or axis state from the owner when the
matching release or centering event occurs while grabbed. The grab applies only
to the owner's evdev interface; a separate input interface can still receive
events.

The system installer also installs `61-padmousinger-ds4.rules` for DualShock 4
and DS4 Slim controllers (`054c:05c4` and `054c:09cc`, over USB or Bluetooth).
It removes desktop-user access to their physical hidraw interfaces, preventing
Steam's HIDAPI path from bypassing the evdev grab. The controller keeps its
PlayStation identity and evdev capabilities; no Xbox-style device is created.
Other evdev-capable applications can use the same interface, but hidraw-only
applications and HIDAPI-specific features may be affected. Uninstalling restores
the standard permissions. Manual execution without `install.sh` does not apply
this rule, and other hidraw controller types retain the general bypass
limitation.

## Shipped keyboard, media, and mouse controls

The shipped [`padmousinger.ini`](../padmousinger.ini) uses `ABS_X`/`ABS_Y`
for pointer movement and enables these additional mappings while mouse mode is
active:

| Control | Keyboard/media/mouse action |
| --- | --- |
| D-pad (`ABS_HAT0X` / `ABS_HAT0Y`) | Arrow keys |
| South face button (`BTN_SOUTH`) | Enter |
| East face button (`BTN_EAST`) | Escape |
| North face button (`BTN_NORTH`) | Tab |
| West face button (`BTN_WEST`) | Space |
| Start (`BTN_START`) | GNOME on-screen keyboard shortcut key |
| Select (`BTN_SELECT`) | Left Shift |
| Mode/PS/Xbox button (`BTN_MODE`) | Left Super/Meta key |
| Right stick up/down (`ABS_RY`) | Mouse wheel up/down |
| Right stick left/right (`ABS_RX`) | Volume down/up |

D-pad directions and volume repeat while held. Wheel speed follows stick tilt
and accelerates during sustained full tilt for fast long-list scrolling. Every
source and target is configurable; see
[Keyboard, media-key, and mouse mappings](configuration.md#keyboard-media-key-and-mouse-mappings).
