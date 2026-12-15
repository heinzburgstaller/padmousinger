# Testing

[← Back to README](../README.md) · [Installation](installation.md) ·
[Troubleshooting](troubleshooting.md)

## Unit, integration, and installer tests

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
full-tilt acceleration, dynamic gamepad grabbing and its cleanup, device
discovery, output capabilities, and the real selector-based event loop with fake
gamepads. Multi-gamepad cases cover ownership and handoff, cross-device chord
rejection, non-owner isolation, hotplugging, path reuse, disconnects, and
shutdown. Installer tests cover interactive configuration replacement/backup
behavior and staging of the DS4 hidraw udev rule and its uninstall lifecycle.

## End-to-end uinput test

The E2E tests create **virtual gamepads**, start the real daemon, discover and
grab its shared virtual input output, inject events, and verify kernel-level
mouse and keyboard events. Coverage includes digital and analog-trigger mouse
clicks, keyboard buttons and the Super alias, HAT arrows, analog-volume repeats,
full-tilt wheel acceleration, and cleanup. A second source-device observer
checks that the owner's ordinary gamepad events are suppressed during mouse mode
and restored afterward. The tests need no physical controller or display server
and do not move the desktop cursor because they grab the output device first.

A multi-gamepad E2E case also verifies first-chord ownership, ignored input from
an ungrabbed non-owner, owner-only control and grabbing, and a new owner using a
fresh chord after the previous owner deactivates, all through the same persistent
virtual output.

The E2E suite is opt-in and skips when `/dev/uinput` or a newly created virtual
device is missing or inaccessible:

```bash
PADMOUSINGER_E2E=1 .venv/bin/pytest -m e2e -s
```

To run the E2E suite as root in one command:

```bash
sudo env PADMOUSINGER_E2E=1 .venv/bin/pytest -m e2e -s
```

Depending on udev permissions, it may need to run as root or with the
[non-root permissions](installation.md#optional-non-root-operation). Do not run
another padmousinger instance with the same test output name; test names include
a unique suffix to avoid normal collisions.
