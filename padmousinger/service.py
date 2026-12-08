"""evdev discovery, uinput output, and the daemon event lifecycle."""

from __future__ import annotations

import errno
import logging
import selectors
import sys
import threading
import time
from pathlib import Path
from typing import Optional, TextIO

from .config import ClickSource, Config
from .errors import DeviceDisconnected, DeviceError, DeviceNotFound
from .logic import AxisRange, MouseState
from .utils import (
    PROGRAM,
    UInput,
    _capability_codes,
    _require_evdev,
    ecodes,
    evdev,
)


DEVICE_RETRY_SECONDS = 2.0
LOG = logging.getLogger(PROGRAM)


def validate_gamepad(device: object, config: Config) -> None:
    capabilities = device.capabilities()
    keys = _capability_codes(capabilities, ecodes.EV_KEY)
    axes = _capability_codes(capabilities, ecodes.EV_ABS)
    required_keys = set(config.activation_buttons).union(
        mapping.source for mapping in config.button_mappings
    )
    required_axes = {config.move_x_axis, config.move_y_axis}.union(
        mapping.axis
        for mapping in config.axis_mappings + config.relative_mappings
    )
    missing_keys = sorted(required_keys - keys)
    missing_axes = sorted(required_axes - axes)

    def available(source: ClickSource) -> bool:
        if source.event_type == ecodes.EV_KEY:
            return source.code in keys
        return source.code in axes

    missing_click_groups = [
        setting
        for setting, sources in (
            ("mapping.left_click_button", config.left_click_sources),
            ("mapping.right_click_button", config.right_click_sources),
        )
        if not any(available(source) for source in sources)
    ]
    if missing_keys or missing_axes or missing_click_groups:
        missing = []
        if missing_keys:
            missing.append(f"buttons {missing_keys}")
        if missing_axes:
            missing.append(f"axes {missing_axes}")
        missing.extend(f"{setting} alternatives" for setting in missing_click_groups)
        raise DeviceError(
            f"{device.path} ({device.name}) lacks required {' and '.join(missing)}"
        )


def input_device_paths() -> list[str]:
    """Return all event nodes, including nodes the current user cannot read."""
    return sorted(str(path) for path in Path("/dev/input").glob("event*"))


def open_gamepad(config: Config) -> object:
    """Open an explicit gamepad or discover the first compatible one."""
    if config.device_path.lower() != "auto":
        try:
            device = evdev.InputDevice(config.device_path)
        except OSError as exc:
            if exc.errno in (errno.ENOENT, errno.ENODEV):
                raise DeviceNotFound(
                    f"Gamepad {config.device_path} is not available"
                ) from exc
            raise
        try:
            validate_gamepad(device, config)
        except Exception:
            device.close()
            raise
        return device

    permission_error: Optional[PermissionError] = None
    for path in input_device_paths():
        try:
            device = evdev.InputDevice(path)
        except PermissionError as exc:
            # Another device may still be accessible and compatible. If none
            # is, surface this instead of retrying forever with a misleading
            # "no gamepad" message.
            permission_error = exc
            continue
        except OSError:
            continue
        if device.name == config.output_name:
            device.close()
            continue
        try:
            validate_gamepad(device, config)
        except PermissionError as exc:
            device.close()
            permission_error = exc
        except (DeviceError, OSError):
            device.close()
        else:
            return device
    if permission_error is not None:
        raise permission_error
    raise DeviceNotFound(
        "No connected gamepad has all configured buttons and axes; "
        "run --list-devices and check the mapping"
    )


def wait_for_gamepad(config: Config, stop: threading.Event) -> Optional[object]:
    reported_wait = False
    while not stop.is_set():
        try:
            return open_gamepad(config)
        except DeviceNotFound as exc:
            if not reported_wait:
                LOG.info("%s; waiting for a gamepad", exc)
                reported_wait = True
            stop.wait(DEVICE_RETRY_SECONDS)
    return None


def list_devices(stream: TextIO = sys.stdout) -> None:
    _require_evdev()
    paths = input_device_paths()
    if not paths:
        print("No evdev input devices found under /dev/input.", file=stream)
        return
    for path in paths:
        try:
            device = evdev.InputDevice(path)
        except OSError as exc:
            print(f"{path}: unavailable ({exc})", file=stream)
            continue
        try:
            print(f"{device.path}: {device.name}", file=stream)
        finally:
            device.close()


def create_output(config: Config) -> UInput:
    output_keys = {ecodes.BTN_LEFT, ecodes.BTN_RIGHT}
    output_keys.update(mapping.target for mapping in config.button_mappings)
    output_keys.update(mapping.target for mapping in config.axis_mappings)
    output_relative = {ecodes.REL_X, ecodes.REL_Y}
    output_relative.update(mapping.target for mapping in config.relative_mappings)
    try:
        # MouseState generates key repeats as release/press pairs. Leaving
        # EV_REP disabled prevents the kernel from adding another repeat stream.
        return UInput(
            {
                ecodes.EV_REL: sorted(output_relative),
                ecodes.EV_KEY: sorted(output_keys),
            },
            name=config.output_name,
        )
    except Exception as exc:
        # python-evdev's UInputError does not inherit from OSError.
        if evdev is not None and isinstance(exc, evdev.uinput.UInputError):
            raise DeviceError(
                f"Cannot create virtual mouse/keyboard {config.output_name!r}: {exc}"
            ) from exc
        raise


def _set_gamepad_grab(device: object, grab: bool) -> None:
    """Change the source grab, preserving useful error categories."""
    try:
        if grab:
            device.grab()
        else:
            device.ungrab()
    except (OSError, EOFError) as exc:
        if isinstance(exc, EOFError) or (
            isinstance(exc, OSError)
            and exc.errno in (errno.ENOENT, errno.ENODEV)
        ):
            raise DeviceDisconnected(f"Gamepad disconnected: {exc}") from exc
        if grab and isinstance(exc, OSError) and exc.errno == errno.EBUSY:
            raise DeviceError(
                "Cannot grab gamepad for mouse mode: another process holds "
                f"its exclusive grab: {exc}"
            ) from exc
        action = "grab gamepad for mouse mode" if grab else "release gamepad grab"
        raise DeviceError(f"Cannot {action}: {exc}") from exc


def run_device(
    device: object,
    state: MouseState,
    output: UInput,
    stop: threading.Event,
) -> None:
    """Process one connected gamepad until stopped or disconnected."""
    selector = selectors.DefaultSelector()
    grabbed = False
    try:
        selector.register(device.fd, selectors.EVENT_READ)
        next_tick = time.monotonic()
        previous_tick: Optional[float] = None
        while not stop.is_set():
            timeout = max(0.0, next_tick - time.monotonic())
            ready = selector.select(timeout)
            if ready:
                while True:
                    event = device.read_one()
                    if event is None:
                        break
                    was_active = state.active
                    state.handle_event(event, output)
                    if (
                        state.config.grab_in_mouse_mode
                        and was_active != state.active
                    ):
                        _set_gamepad_grab(device, state.active)
                        grabbed = state.active
            now = time.monotonic()
            if now >= next_tick:
                elapsed = (
                    state.config.tick_interval
                    if previous_tick is None
                    else now - previous_tick
                )
                previous_tick = now
                state.tick(output, elapsed)
                next_tick = now + state.config.tick_interval
    except (OSError, EOFError) as exc:
        raise DeviceDisconnected(f"Gamepad disconnected: {exc}") from exc
    finally:
        selector.close()
        if grabbed:
            try:
                device.ungrab()
            except (OSError, EOFError):
                # Closing the device in run_daemon releases a lingering grab.
                pass


def _axis_state(
    device: object, config: Config
) -> tuple[dict[int, AxisRange], dict[int, int]]:
    ranges: dict[int, AxisRange] = {}
    values: dict[int, int] = {}
    axes = {config.move_x_axis, config.move_y_axis}.union(
        mapping.axis
        for mapping in config.axis_mappings + config.relative_mappings
    )
    available_axes = _capability_codes(device.capabilities(), ecodes.EV_ABS)
    axes.update(
        source.code
        for source in config.left_click_sources + config.right_click_sources
        if source.event_type == ecodes.EV_ABS and source.code in available_axes
    )
    for axis in sorted(axes):
        try:
            info = device.absinfo(axis)
        except (OSError, EOFError) as exc:
            raise DeviceDisconnected(
                f"Gamepad disconnected during initialization: {exc}"
            ) from exc
        if info is None:
            raise DeviceError(f"Cannot read current state of axis {axis}")
        ranges[axis] = AxisRange(info.min, info.max)
        values[axis] = info.value
    return ranges, values


def run_daemon(config: Config, stop: threading.Event) -> None:
    output = create_output(config)
    try:
        while not stop.is_set():
            device = wait_for_gamepad(config, stop)
            if device is None:
                break
            state: Optional[MouseState] = None
            try:
                ranges, initial_values = _axis_state(device, config)
                state = MouseState(config, ranges, initial_values)
                LOG.info("Using gamepad %s (%s)", device.path, device.name)
                run_device(device, state, output, stop)
            except DeviceDisconnected as exc:
                LOG.warning("%s", exc)
            finally:
                if state is not None:
                    state.shutdown(output)
                device.close()
            if not stop.is_set():
                LOG.info("Gamepad processing stopped; waiting to reconnect")
                stop.wait(DEVICE_RETRY_SECONDS)
    finally:
        output.close()
