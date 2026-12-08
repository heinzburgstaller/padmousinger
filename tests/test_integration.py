import errno
import os
import threading
import time
from collections import deque

import pytest
from evdev import ecodes

import padmousinger.config as config_types
import padmousinger.service as pm
from tests.helpers import FakeOutput, absolute, key, make_config


class PipeGamepad:
    """A fake evdev device whose descriptor can wake a real selector."""

    def __init__(self):
        self._read_fd, self._write_fd = os.pipe()
        os.set_blocking(self._read_fd, False)
        os.set_blocking(self._write_fd, False)
        self._events = deque()
        self._lock = threading.Lock()
        self.grab_count = 0
        self.ungrab_count = 0
        self.grabbed = False
        self.grab_error = None
        self.ungrab_error = None

    @property
    def fd(self):
        return self._read_fd

    def pump(self, *events):
        with self._lock:
            self._events.extend(events)
            os.write(self._write_fd, b"x")

    def read_one(self):
        with self._lock:
            if self._events:
                return self._events.popleft()
            while True:
                try:
                    if not os.read(self._read_fd, 4096):
                        break
                except BlockingIOError:
                    break
            return None

    def grab(self):
        if self.grab_error is not None:
            raise self.grab_error
        self.grab_count += 1
        self.grabbed = True

    def ungrab(self):
        if self.ungrab_error is not None:
            raise self.ungrab_error
        self.ungrab_count += 1
        self.grabbed = False

    def close(self):
        os.close(self._read_fd)
        os.close(self._write_fd)


def wait_for(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError("Timed out waiting for virtual mouse event")


def test_real_event_loop_with_fake_gamepad():
    config = make_config(
        speed=100, updates_per_second=100, activation_mode="hold"
    )
    device = PipeGamepad()
    output = FakeOutput()
    state = pm.MouseState(config)
    stop = threading.Event()
    errors = []

    def run():
        try:
            pm.run_device(device, state, output, stop)
        except Exception as exc:  # surfaced in the test thread
            errors.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        for button in config.activation_buttons[:-1]:
            device.pump(key(button))
        device.pump(absolute(config.move_x_axis, 32767))
        time.sleep(0.05)
        assert output.writes == []
        assert device.grab_count == 0

        device.pump(key(config.activation_buttons[-1]))
        wait_for(
            lambda: (ecodes.EV_REL, ecodes.REL_X, 1) in output.writes
        )
        assert device.grabbed
        assert device.grab_count == 1
        device.pump(absolute(config.move_x_axis, 0))

        device.pump(key(config.left_click_sources[0].code))
        wait_for(
            lambda: (ecodes.EV_KEY, ecodes.BTN_LEFT, 1) in output.writes
        )
        device.pump(key(config.left_click_sources[0].code, 0))
        wait_for(
            lambda: (ecodes.EV_KEY, ecodes.BTN_LEFT, 0) in output.writes
        )

        device.pump(key(config.right_click_sources[0].code))
        wait_for(
            lambda: (ecodes.EV_KEY, ecodes.BTN_RIGHT, 1) in output.writes
        )
        device.pump(key(config.activation_buttons[0], 0))
        wait_for(
            lambda: (ecodes.EV_KEY, ecodes.BTN_RIGHT, 0) in output.writes
        )
        wait_for(lambda: not device.grabbed)
        assert not state.held_mouse_buttons
        assert device.grab_count == 1
        assert device.ungrab_count == 1
    finally:
        stop.set()
        thread.join(timeout=2)
        device.close()

    assert not thread.is_alive()
    assert errors == []


def test_real_event_loop_toggle_mode_survives_release_and_cleans_up_on_second_chord():
    config = make_config(activation_mode="toggle", speed=100)
    device = PipeGamepad()
    output = FakeOutput()
    state = pm.MouseState(config)
    stop = threading.Event()
    errors = []

    def run():
        try:
            pm.run_device(device, state, output, stop)
        except Exception as exc:  # surfaced in the test thread
            errors.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        events = [key(button) for button in config.activation_buttons]
        events.extend(key(button, 0) for button in config.activation_buttons)
        events.extend(
            [
                key(config.left_click_sources[0].code),
                absolute(config.move_x_axis, 32767),
            ]
        )
        device.pump(*events)
        wait_for(
            lambda: (ecodes.EV_REL, ecodes.REL_X, 1) in output.writes
        )
        assert state.active
        assert device.grabbed
        assert device.grab_count == 1

        device.pump(*(key(button) for button in config.activation_buttons))
        wait_for(
            lambda: (ecodes.EV_KEY, ecodes.BTN_LEFT, 0) in output.writes
        )
        assert not state.active
        wait_for(lambda: not device.grabbed)
        assert device.grab_count == 1
        assert device.ungrab_count == 1
    finally:
        stop.set()
        thread.join(timeout=2)
        device.close()

    assert not thread.is_alive()
    assert errors == []


def test_real_event_loop_applies_hold_acceleration():
    config = make_config(
        speed=100,
        max_speed=200,
        response_curve=1,
        acceleration_time=0.2,
        updates_per_second=100,
    )
    device = PipeGamepad()
    output = FakeOutput()
    state = pm.MouseState(config)
    stop = threading.Event()
    errors = []

    def run():
        try:
            pm.run_device(device, state, output, stop)
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        events = [key(button) for button in config.activation_buttons]
        events.append(absolute(config.move_x_axis, 32767))
        device.pump(*events)
        wait_for(lambda: bool(output.writes))

        early_start = len(output.writes)
        time.sleep(0.05)
        early_distance = sum(
            value
            for _, code, value in output.writes[early_start:]
            if code == ecodes.REL_X
        )
        # Let the short acceleration phase finish, then sample an equally long
        # late window. The late window must cover more pixels.
        time.sleep(0.35)
        late_start = len(output.writes)
        time.sleep(0.05)
        late_distance = sum(
            value
            for _, code, value in output.writes[late_start:]
            if code == ecodes.REL_X
        )
        assert late_distance > early_distance
    finally:
        stop.set()
        thread.join(timeout=2)
        device.close()

    assert not thread.is_alive()
    assert errors == []
    assert device.grab_count == 1
    assert device.ungrab_count == 1
    assert not device.grabbed


def test_real_event_loop_can_leave_gamepad_ungrabbed():
    config = make_config(grab_in_mouse_mode=False, activation_mode="hold")
    device = PipeGamepad()
    state = pm.MouseState(config)
    output = FakeOutput()
    stop = threading.Event()
    errors = []

    def run():
        try:
            pm.run_device(device, state, output, stop)
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        device.pump(*(key(button) for button in config.activation_buttons))
        wait_for(lambda: state.active)
        assert device.grab_count == 0

        device.pump(key(config.activation_buttons[0], 0))
        wait_for(lambda: not state.active)
        assert device.ungrab_count == 0
    finally:
        stop.set()
        thread.join(timeout=2)
        device.close()

    assert not thread.is_alive()
    assert errors == []


@pytest.mark.parametrize(
    "error, exception, message",
    [
        (
            OSError(errno.EBUSY, "Device or resource busy"),
            pm.DeviceError,
            "another process holds",
        ),
        (
            OSError(errno.ENODEV, "No such device"),
            pm.DeviceDisconnected,
            "disconnected",
        ),
        (EOFError("disconnected"), pm.DeviceDisconnected, "disconnected"),
    ],
)
def test_real_event_loop_reports_grab_failures(error, exception, message):
    config = make_config()
    device = PipeGamepad()
    device.grab_error = error
    state = pm.MouseState(config)
    device.pump(*(key(button) for button in config.activation_buttons))

    try:
        with pytest.raises(exception, match=message):
            pm.run_device(device, state, FakeOutput(), threading.Event())
    finally:
        device.close()

    assert not device.grabbed


def test_real_event_loop_reports_ungrab_failure_and_attempts_cleanup():
    config = make_config(activation_mode="hold")
    device = PipeGamepad()
    device.ungrab_error = OSError(errno.EIO, "I/O error")
    state = pm.MouseState(config)
    device.pump(*(key(button) for button in config.activation_buttons))
    device.pump(key(config.activation_buttons[0], 0))

    try:
        with pytest.raises(pm.DeviceError, match="release gamepad grab"):
            pm.run_device(device, state, FakeOutput(), threading.Event())
    finally:
        device.close()

    assert device.grabbed


class CapabilityGamepad:
    def __init__(self, path, name, keys, axes):
        self.path = path
        self.name = name
        self._capabilities = {
            ecodes.EV_KEY: list(keys),
            ecodes.EV_ABS: [(axis, object()) for axis in axes],
        }
        self.closed = False
        self.axis_queries = []

    def capabilities(self):
        return self._capabilities

    def absinfo(self, axis):
        from types import SimpleNamespace

        self.axis_queries.append(axis)
        if axis == ecodes.ABS_RZ:
            return SimpleNamespace(min=0, max=255, value=0)
        return SimpleNamespace(min=-32768, max=32767, value=0)

    def close(self):
        self.closed = True


def click_codes(config, event_type):
    return {
        source.code
        for source in config.left_click_sources + config.right_click_sources
        if source.event_type == event_type
    }


def all_keys(config):
    return set(config.activation_buttons).union(
        click_codes(config, ecodes.EV_KEY),
        (mapping.source for mapping in config.button_mappings),
    )


def all_axes(config):
    return {config.move_x_axis, config.move_y_axis}.union(
        click_codes(config, ecodes.EV_ABS),
        (
            mapping.axis
            for mapping in config.axis_mappings + config.relative_mappings
        ),
    )


def test_auto_discovery_skips_incompatible_devices_and_virtual_output(monkeypatch):
    config = make_config()
    incompatible = CapabilityGamepad("/dev/input/event0", "other", [], [])
    virtual_output = CapabilityGamepad(
        "/dev/input/event1", config.output_name, all_keys(config), all_axes(config)
    )
    compatible = CapabilityGamepad(
        "/dev/input/event2", "real pad", all_keys(config), all_axes(config)
    )
    devices = {device.path: device for device in (incompatible, virtual_output, compatible)}
    monkeypatch.setattr(pm, "input_device_paths", lambda: list(devices))
    monkeypatch.setattr(pm.evdev, "InputDevice", lambda path: devices[path])

    assert pm.open_gamepad(config) is compatible
    assert incompatible.closed
    assert virtual_output.closed
    assert not compatible.closed


def test_click_alternatives_accept_xinput_or_dualshock_capabilities():
    config = make_config()
    required_keys = all_keys(config)
    required_axes_without_rz = sorted(all_axes(config) - {ecodes.ABS_RZ})
    xinput = CapabilityGamepad(
        "/dev/input/event10",
        "XInput pad",
        required_keys | {ecodes.BTN_TR2},
        required_axes_without_rz,
    )
    dualshock = CapabilityGamepad(
        "/dev/input/event11",
        "DualShock 4",
        required_keys,
        tuple(required_axes_without_rz) + (ecodes.ABS_RZ,),
    )

    pm.validate_gamepad(xinput, config)
    pm.validate_gamepad(dualshock, config)

    ranges, values = pm._axis_state(xinput, config)
    assert ecodes.ABS_RZ not in ranges
    assert ecodes.ABS_RZ not in values
    assert ecodes.ABS_RZ not in xinput.axis_queries
    ranges, values = pm._axis_state(dualshock, config)
    assert ecodes.ABS_RZ in ranges
    assert ecodes.ABS_RZ in values

    incompatible = CapabilityGamepad(
        "/dev/input/event12",
        "missing right trigger",
        required_keys - {ecodes.BTN_TR2},
        required_axes_without_rz,
    )
    with pytest.raises(pm.DeviceError, match="right_click_button alternatives"):
        pm.validate_gamepad(incompatible, config)


def test_explicit_device_must_have_all_configured_controls(monkeypatch):
    config = make_config(device_path="/dev/input/event9")
    device = CapabilityGamepad("/dev/input/event9", "incomplete", [], [])
    monkeypatch.setattr(pm.evdev, "InputDevice", lambda path: device)

    with pytest.raises(pm.DeviceError, match="lacks required"):
        pm.open_gamepad(config)
    assert device.closed


def test_explicit_device_requires_keyboard_and_mouse_mapping_controls(monkeypatch):
    config = make_config(
        device_path="/dev/input/event9",
        button_mappings=(
            config_types.ButtonKeyMapping(ecodes.BTN_SELECT, ecodes.KEY_ENTER),
        ),
        axis_mappings=(
            config_types.AxisKeyMapping(ecodes.ABS_HAT0Y, -1, ecodes.KEY_UP),
        ),
        relative_mappings=(
            config_types.AxisRelativeMapping(ecodes.ABS_Z, -1, ecodes.REL_WHEEL, 1),
        ),
    )
    device = CapabilityGamepad(
        "/dev/input/event9",
        "missing keyboard controls",
        set(config.activation_buttons).union(
            click_codes(config, ecodes.EV_KEY)
        ),
        (config.move_x_axis, config.move_y_axis),
    )
    monkeypatch.setattr(pm.evdev, "InputDevice", lambda path: device)

    with pytest.raises(pm.DeviceError, match="lacks required"):
        pm.open_gamepad(config)
    assert device.closed


def test_axis_state_includes_keyboard_and_mouse_mapping_axes():
    config = make_config(
        axis_mappings=(
            config_types.AxisKeyMapping(ecodes.ABS_HAT0Y, -1, ecodes.KEY_UP),
        ),
        relative_mappings=(
            config_types.AxisRelativeMapping(ecodes.ABS_Z, -1, ecodes.REL_WHEEL, 1),
        ),
    )
    device = CapabilityGamepad(
        "/dev/input/event9", "pad", all_keys(config), all_axes(config)
    )

    ranges, values = pm._axis_state(device, config)

    assert set(ranges) == all_axes(config)
    assert set(values) == all_axes(config)


def test_auto_discovery_reports_when_no_gamepad_matches(monkeypatch):
    monkeypatch.setattr(pm, "input_device_paths", lambda: [])

    with pytest.raises(pm.DeviceNotFound, match="No connected gamepad"):
        pm.open_gamepad(make_config())


def test_list_devices_closes_each_opened_device(monkeypatch):
    import io

    device = CapabilityGamepad("/dev/input/event4", "listed pad", [], [])
    monkeypatch.setattr(pm, "input_device_paths", lambda: [device.path])
    monkeypatch.setattr(pm.evdev, "InputDevice", lambda path: device)
    stream = io.StringIO()

    pm.list_devices(stream)

    assert stream.getvalue() == "/dev/input/event4: listed pad\n"
    assert device.closed


def test_daemon_disconnect_releases_buttons_closes_device_and_reconnects(monkeypatch):
    config = make_config(
        button_mappings=(
            config_types.ButtonKeyMapping(ecodes.BTN_SELECT, ecodes.KEY_ENTER),
        )
    )
    device = CapabilityGamepad(
        "/dev/input/event8", "disconnecting pad", all_keys(config), all_axes(config)
    )
    output = FakeOutput()
    stop = threading.Event()
    open_attempts = []

    def fake_wait(_config, _stop):
        open_attempts.append(True)
        if len(open_attempts) == 1:
            return device
        stop.set()
        return None

    def fake_run(_device, state, mouse_output, _stop):
        for button in config.activation_buttons:
            state.handle_event(key(button), mouse_output)
        state.handle_event(key(config.left_click_sources[0].code), mouse_output)
        state.handle_event(key(ecodes.BTN_SELECT), mouse_output)
        raise pm.DeviceDisconnected("simulated unplug")

    monkeypatch.setattr(pm, "create_output", lambda _config: output)
    monkeypatch.setattr(pm, "wait_for_gamepad", fake_wait)
    monkeypatch.setattr(pm, "run_device", fake_run)
    monkeypatch.setattr(pm, "DEVICE_RETRY_SECONDS", 0)

    pm.run_daemon(config, stop)

    assert len(open_attempts) == 2
    assert device.closed
    assert output.closed
    assert (ecodes.EV_KEY, ecodes.BTN_LEFT, 0) in output.writes
    assert (ecodes.EV_KEY, ecodes.KEY_ENTER, 0) in output.writes


def test_auto_discovery_surfaces_permission_errors(monkeypatch):
    monkeypatch.setattr(pm, "input_device_paths", lambda: ["/dev/input/event0"])

    def deny(_path):
        raise PermissionError(13, "Permission denied", "/dev/input/event0")

    monkeypatch.setattr(pm.evdev, "InputDevice", deny)

    with pytest.raises(PermissionError):
        pm.open_gamepad(make_config())


def test_auto_discovery_can_find_accessible_pad_after_denied_device(monkeypatch):
    config = make_config()
    compatible = CapabilityGamepad(
        "/dev/input/event1", "accessible pad", all_keys(config), all_axes(config)
    )
    monkeypatch.setattr(
        pm,
        "input_device_paths",
        lambda: ["/dev/input/event0", compatible.path],
    )

    def open_device(path):
        if path == "/dev/input/event0":
            raise PermissionError(13, "Permission denied", path)
        return compatible

    monkeypatch.setattr(pm.evdev, "InputDevice", open_device)

    assert pm.open_gamepad(config) is compatible
    assert not compatible.closed


def test_create_output_wraps_evdev_uinput_errors(monkeypatch):
    def fail(*_args, **_kwargs):
        raise pm.evdev.uinput.UInputError("cannot open /dev/uinput")

    monkeypatch.setattr(pm, "UInput", fail)

    with pytest.raises(pm.DeviceError, match="Cannot create virtual mouse"):
        pm.create_output(make_config())


def test_create_output_advertises_configured_keys_and_relative_events(monkeypatch):
    captured = {}

    class FakeUInput:
        def __init__(self, events, name):
            captured["events"] = events
            captured["name"] = name

    monkeypatch.setattr(pm, "UInput", FakeUInput)
    config = make_config(
        button_mappings=(
            config_types.ButtonKeyMapping(ecodes.BTN_SELECT, ecodes.KEY_ENTER),
            config_types.ButtonKeyMapping(
                ecodes.BTN_START, ecodes.KEY_ONSCREEN_KEYBOARD
            ),
        ),
        axis_mappings=(
            config_types.AxisKeyMapping(ecodes.ABS_HAT0X, -1, ecodes.KEY_LEFT),
            config_types.AxisKeyMapping(ecodes.ABS_HAT0X, 1, ecodes.KEY_RIGHT),
            config_types.AxisKeyMapping(ecodes.ABS_Z, -1, ecodes.KEY_VOLUMEUP),
            config_types.AxisKeyMapping(ecodes.ABS_Z, 1, ecodes.KEY_VOLUMEDOWN),
        ),
        relative_mappings=(
            config_types.AxisRelativeMapping(ecodes.ABS_RY, -1, ecodes.REL_WHEEL, 1),
            config_types.AxisRelativeMapping(ecodes.ABS_RY, 1, ecodes.REL_WHEEL, -1),
            config_types.AxisRelativeMapping(ecodes.ABS_RX, -1, ecodes.REL_HWHEEL, -1),
            config_types.AxisRelativeMapping(ecodes.ABS_RX, 1, ecodes.REL_HWHEEL, 1),
        ),
    )

    output = pm.create_output(config)

    assert isinstance(output, FakeUInput)
    assert captured["name"] == config.output_name
    assert set(captured["events"][ecodes.EV_KEY]) == {
        ecodes.BTN_LEFT,
        ecodes.BTN_RIGHT,
        ecodes.KEY_ENTER,
        ecodes.KEY_ONSCREEN_KEYBOARD,
        ecodes.KEY_LEFT,
        ecodes.KEY_RIGHT,
        ecodes.KEY_VOLUMEUP,
        ecodes.KEY_VOLUMEDOWN,
    }
    assert set(captured["events"][ecodes.EV_REL]) == {
        ecodes.REL_X,
        ecodes.REL_Y,
        ecodes.REL_WHEEL,
        ecodes.REL_HWHEEL,
    }
    assert ecodes.EV_REP not in captured["events"]


def test_daemon_initialization_disconnect_reconnects(monkeypatch):
    config = make_config()
    device = CapabilityGamepad(
        "/dev/input/event8", "early disconnect", all_keys(config), all_axes(config)
    )
    output = FakeOutput()
    stop = threading.Event()
    open_attempts = []

    def fail_absinfo(_axis):
        raise OSError(19, "No such device")

    def fake_wait(_config, _stop):
        open_attempts.append(True)
        if len(open_attempts) == 1:
            return device
        stop.set()
        return None

    monkeypatch.setattr(device, "absinfo", fail_absinfo)
    monkeypatch.setattr(pm, "create_output", lambda _config: output)
    monkeypatch.setattr(pm, "wait_for_gamepad", fake_wait)
    monkeypatch.setattr(pm, "DEVICE_RETRY_SECONDS", 0)

    pm.run_daemon(config, stop)

    assert len(open_attempts) == 2
    assert device.closed
    assert output.closed
