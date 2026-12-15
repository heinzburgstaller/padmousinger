"""evdev discovery, uinput output, and the daemon event lifecycle."""

from __future__ import annotations

import dataclasses
import errno
import logging
import selectors
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

from .config import ClickSource, Config
from .errors import DeviceDisconnected, DeviceError, DeviceNotFound
from .logic import ActivationState, AxisRange, MouseState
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
        mapping.axis for mapping in config.axis_mappings + config.relative_mappings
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


def open_gamepads(
    config: Config, *, known_paths: frozenset[str] = frozenset()
) -> list[object]:
    """Open every new compatible gamepad, or only an explicitly configured one."""
    explicit = config.device_path.lower() != "auto"
    paths = [config.device_path] if explicit else input_device_paths()
    devices = []
    permission_error: PermissionError | None = None
    for path in paths:
        if path in known_paths:
            continue
        try:
            device = evdev.InputDevice(path)
        except PermissionError as exc:
            # Another device may still be accessible and compatible. If none
            # is, surface this instead of retrying forever with a misleading
            # "no gamepad" message.
            permission_error = exc
            continue
        except OSError as exc:
            if explicit and exc.errno in (errno.ENOENT, errno.ENODEV):
                raise DeviceNotFound(f"Gamepad {path} is not available") from exc
            continue
        if not explicit and device.name == config.output_name:
            device.close()
            continue
        try:
            validate_gamepad(device, config)
        except PermissionError as exc:
            device.close()
            permission_error = exc
        except (DeviceError, OSError):
            device.close()
            if explicit:
                raise
        else:
            devices.append(device)
    if devices or known_paths:
        return devices
    if permission_error is not None:
        raise permission_error
    raise DeviceNotFound(
        "No connected gamepad has all configured buttons and axes; "
        "run --list-devices and check the mapping"
    )


def open_gamepad(config: Config) -> object:
    """Open one gamepad for compatibility with single-device callers."""
    devices = open_gamepads(config)
    first = devices[0]
    for device in devices[1:]:
        device.close()
    return first


def wait_for_gamepad(config: Config, stop: threading.Event) -> object | None:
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
            isinstance(exc, OSError) and exc.errno in (errno.ENOENT, errno.ENODEV)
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
        previous_tick: float | None = None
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
                    if state.config.grab_in_mouse_mode and was_active != state.active:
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
        mapping.axis for mapping in config.axis_mappings + config.relative_mappings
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


@dataclasses.dataclass
class _GamepadContext:
    source_path: str
    device: object
    activation: ActivationState
    grabbed: bool = False


def _is_activation_event(config: Config, event: object) -> bool:
    return (
        getattr(event, "type", None) == ecodes.EV_KEY
        and getattr(event, "code", None) in config.activation_buttons
    )


def _activate_gamepad(
    context: _GamepadContext, config: Config, output: UInput
) -> MouseState:
    ranges, initial_values = _axis_state(context.device, config)
    state = MouseState(config, ranges, initial_values)
    try:
        if config.grab_in_mouse_mode:
            _set_gamepad_grab(context.device, True)
            context.grabbed = True
        state.activate(output)
    except Exception:
        try:
            state.shutdown(output)
        finally:
            context.activation.reset()
            if context.grabbed:
                try:
                    context.device.ungrab()
                except (OSError, EOFError):
                    pass
                context.grabbed = False
        raise
    return state


def _handle_gamepad_event(
    context: _GamepadContext,
    event: object,
    contexts: dict[str, _GamepadContext],
    owner: _GamepadContext | None,
    state: MouseState | None,
    config: Config,
    output: UInput,
    quiesce: Callable[[_GamepadContext], None],
) -> tuple[_GamepadContext | None, MouseState | None]:
    """Arbitrate activation and route output events from the owning gamepad."""
    if not _is_activation_event(config, event):
        if context is owner and state is not None:
            state.handle_event(event, output)
        return owner, state

    was_active = context.activation.active
    context.activation.handle_event(
        event, allow_activation=owner is None or context is owner
    )

    if owner is not None:
        if context is owner and was_active and not context.activation.active:
            if state is not None:
                state.shutdown(output)
            # Events drained before the ungrab belong to the ending session.
            # Fresh events arriving after this transition remain eligible.
            quiesce(owner)
            if owner.grabbed:
                _set_gamepad_grab(owner.device, False)
                owner.grabbed = False
            LOG.info(
                "Mouse mode deactivated by gamepad %s (%s)",
                owner.device.path,
                owner.device.name,
            )
            return None, None
        return owner, state

    if not was_active and context.activation.active:
        new_state = _activate_gamepad(context, config, output)
        for other in contexts.values():
            if other is not context:
                other.activation.reset()
        LOG.info(
            "Mouse mode activated by gamepad %s (%s)",
            context.device.path,
            context.device.name,
        )
        return context, new_state
    return None, None


def run_devices(config: Config, output: UInput, stop: threading.Event) -> None:
    """Monitor all compatible gamepads and run one owner-scoped mouse session."""
    selector = selectors.DefaultSelector()
    contexts: dict[str, _GamepadContext] = {}
    owner: _GamepadContext | None = None
    state: MouseState | None = None
    next_scan = 0.0
    next_tick: float | None = None
    previous_tick: float | None = None
    reported_wait = False

    def remove(context: _GamepadContext) -> None:
        contexts.pop(context.source_path, None)
        try:
            selector.unregister(context.device.fd)
        except (KeyError, ValueError, OSError):
            pass
        if context.grabbed:
            try:
                context.device.ungrab()
            except (OSError, EOFError):
                # Closing the evdev device is the grab-release fallback.
                pass
            context.grabbed = False
        try:
            context.device.close()
        except OSError:
            pass

    def quiesce_nonowners(previous_owner: _GamepadContext) -> None:
        """Drain a finished session's queues without allowing a handoff."""
        for context in list(contexts.values()):
            if context is previous_owner:
                continue
            try:
                while (event := context.device.read_one()) is not None:
                    if _is_activation_event(config, event):
                        context.activation.handle_event(event, allow_activation=False)
            except (DeviceDisconnected, OSError, EOFError) as exc:
                LOG.warning("Gamepad disconnected: %s", exc)
                remove(context)

    try:
        while not stop.is_set():
            now = time.monotonic()
            if now >= next_scan:
                try:
                    new_devices = open_gamepads(config, known_paths=frozenset(contexts))
                except DeviceNotFound as exc:
                    if not contexts and not reported_wait:
                        LOG.info("%s; waiting for a gamepad", exc)
                        reported_wait = True
                else:
                    for index, device in enumerate(new_devices):
                        context = _GamepadContext(
                            str(device.path), device, ActivationState(config)
                        )
                        try:
                            selector.register(device.fd, selectors.EVENT_READ, context)
                        except Exception:
                            for pending in new_devices[index:]:
                                try:
                                    pending.close()
                                except OSError:
                                    pass
                            raise
                        contexts[context.source_path] = context
                        LOG.info("Discovered gamepad %s (%s)", device.path, device.name)
                    if contexts:
                        reported_wait = False
                next_scan = time.monotonic() + DEVICE_RETRY_SECONDS

            now = time.monotonic()
            deadline = next_scan
            if state is not None and next_tick is not None:
                deadline = min(deadline, next_tick)
            timeout = min(max(0.0, deadline - now), config.tick_interval)
            ready = selector.select(timeout)
            # Consume pending non-owner activation attempts before an owner
            # deactivation/disconnect in the same readiness batch. Otherwise
            # stale queued events could look like a fresh handoff request.
            ready.sort(key=lambda item: item[0].data is owner)
            for key, _ in ready:
                context = key.data
                if contexts.get(context.source_path) is not context:
                    continue
                try:
                    while True:
                        event = context.device.read_one()
                        if event is None:
                            break
                        owner, state = _handle_gamepad_event(
                            context,
                            event,
                            contexts,
                            owner,
                            state,
                            config,
                            output,
                            quiesce_nonowners,
                        )
                        if state is None:
                            next_tick = None
                            previous_tick = None
                        elif next_tick is None:
                            next_tick = time.monotonic()
                            previous_tick = None
                except DeviceDisconnected as exc:
                    LOG.warning("%s", exc)
                except (OSError, EOFError) as exc:
                    LOG.warning("Gamepad disconnected: %s", exc)
                else:
                    continue

                if owner is context:
                    if state is not None:
                        state.shutdown(output)
                    # Quiesce before closing the owner and exposing an idle session.
                    quiesce_nonowners(context)
                    owner = None
                    state = None
                    next_tick = None
                    previous_tick = None
                remove(context)

            now = time.monotonic()
            if state is not None and next_tick is not None and now >= next_tick:
                elapsed = (
                    config.tick_interval
                    if previous_tick is None
                    else now - previous_tick
                )
                previous_tick = now
                state.tick(output, elapsed)
                next_tick = now + config.tick_interval
    finally:
        try:
            if state is not None:
                state.shutdown(output)
        finally:
            try:
                for context in list(contexts.values()):
                    remove(context)
            finally:
                selector.close()


def run_daemon(config: Config, stop: threading.Event) -> None:
    output = create_output(config)
    try:
        run_devices(config, output, stop)
    finally:
        output.close()
