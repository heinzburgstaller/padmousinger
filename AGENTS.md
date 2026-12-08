# AGENTS.md

## Project overview

- `padmousinger` is a Python 3.10+ Linux daemon that turns a gamepad chord,
  analog stick, and two buttons into a virtual mouse.
- It reads physical input with evdev and emits mouse events with uinput, so it
  works independently of X11 or Wayland.
- The only runtime dependency is `evdev>=1.6,<2`.

## Useful files

- `padmousinger.py`: compatibility launcher for source and installed execution.
- `padmousinger/config.py`: configuration models, parsing, and validation.
- `padmousinger/logic.py`: pure mouse/keyboard state machine and axis normalization.
- `padmousinger/service.py`: device discovery, event loop, grabbing, reconnects,
  and output lifecycle.
- `padmousinger/cli.py`: command-line arguments, signals, and exit handling.
- `padmousinger/errors.py`, `padmousinger/utils.py`: shared exceptions and helpers.
- `padmousinger.ini`: documented example configuration.
- `padmousinger.service`, `install.sh`, `uninstall.sh`: system-service setup.
- `README.md` and `docs/`: linked user-facing behavior, configuration,
  installation, testing, and troubleshooting documentation.
- `tests/`: unit, integration, installer, and opt-in uinput E2E coverage.

## Development conventions

- Keep `MouseState` independent of real devices. Device I/O and grab lifecycle
  belong in the runtime functions; `run_daemon()` owns reconnect and outer
  cleanup behavior.
- Preserve button releases and device cleanup on deactivation, disconnect, and
  shutdown. Closing an evdev device is the fallback for releasing its grab.
- Configuration rejects unknown sections and options. A new setting requires
  coordinated changes to `DEFAULTS`, `Config`, parsing, the sample INI, README,
  and `tests/helpers.py` when tests construct `Config` directly.
- Do not add display-server dependencies; input and output intentionally operate
  at the kernel input layer.

## Tests

Install dependencies and run the unprivileged suite:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest -m 'not e2e'
```

Run the real uinput E2E test separately:

```bash
PADMOUSINGER_E2E=1 .venv/bin/pytest -m e2e -s
```

The E2E test may require root or suitable input/uinput permissions. It creates
virtual devices and must not race another padmousinger instance using the same
output name.

## Controller-input suppression

The current design uses dynamic `EVIOCGRAB`: grab the selected source device
when mouse mode activates and ungrab when it deactivates. It suppresses other
evdev/joydev consumers, but cannot recall activation-boundary events, replay
state hidden during a grab, or cover hidraw and separate input interfaces.

### Optional future path

For **strictly zero leaked activation input and clean controller state across
transitions**, consider permanently grabbing the physical controller and
creating a virtual gamepad. Forward ordinary input while mouse mode is inactive;
stop forwarding and neutralize the virtual device while it is active.

That larger design needs explicit handling for controller discovery and
identity, duplicate physical/virtual devices, held buttons and axis rest values,
reconnects, force feedback, and clients that bypass evdev through hidraw.
