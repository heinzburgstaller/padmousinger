# Controls

[← Back to README](../README.md) · [Configuration](configuration.md) ·
[Troubleshooting](troubleshooting.md)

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

### Clicks, hold mode, and toggle mode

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
selected evdev interface; applications using hidraw/HIDAPI or a separate input
interface can still receive controller input.

> **Controller differences:** XInput-style controllers commonly expose R2 as
> digital `BTN_TR2`, while a DualShock 4 exposes it as analog `ABS_RZ`. The
> default `BTN_TR2 | ABS_RZ` accepts either source. Digital sources are pressed
> at value `1`; analog sources are pressed whenever their raw value is above
> `0`, independently of movement deadzones.

## Shipped keyboard, media, and mouse controls

The customizable [`padmousinger.ini`](../padmousinger.ini) uses `ABS_X`/`ABS_Y`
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
[Keyboard, media-key, and mouse mappings](configuration.md#keyboard-media-key-and-mouse-mappings).
The built-in defaults leave these optional mappings empty for compatibility
with existing configurations.
