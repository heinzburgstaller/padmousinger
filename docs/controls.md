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

Press the complete chord to turn mouse mode on; release every button, then
press the full chord again to turn it off. A partial release followed by
re-pressing one button does not toggle the mode, which prevents accidental
changes while adjusting your grip. Set `activation_mode = hold` to activate
mouse mode only while **all** chord buttons are held instead.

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
does not auto-repeat clicks. In hold mode, releasing any activation button stops
movement and releases any held virtual mouse button. Disconnect and normal
service shutdown also release held clicks and keyboard keys.

With `activation_mode = toggle` (the shipped default), pressing the complete
chord turns mouse mode on and releasing the buttons leaves it on. Release
**every** activation button, then press the complete chord again to turn it
off. A partial release followed by re-pressing one button does not toggle it,
which prevents accidental changes while adjusting your grip. Turning mouse mode
off releases held clicks and keyboard keys and resets acceleration.

With `activation_mode = hold`, mouse mode is active only while **all** chord
buttons are held; releasing any one of them deactivates the mode.

### Grabbing and limitations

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
selected evdev interface; a separate input interface can still receive events.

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
The built-in defaults leave these optional mappings empty for compatibility
with existing configurations.
