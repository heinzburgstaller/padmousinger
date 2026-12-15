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

    def __init__(
        self,
        path="/dev/input/event100",
        name="pipe gamepad",
        keys=(),
        axes=(),
        axis_values=None,
        axis_ranges=None,
    ):
        self._read_fd, self._write_fd = os.pipe()
        os.set_blocking(self._read_fd, False)
        os.set_blocking(self._write_fd, False)
        self._events = deque()
        self._lock = threading.Lock()
        self._disconnected = False
        self.path = path
        self.name = name
        self._capabilities = {
            ecodes.EV_KEY: list(keys),
            ecodes.EV_ABS: [(axis, object()) for axis in axes],
        }
        self._axis_values = dict(axis_values or {})
        self._axis_ranges = dict(axis_ranges or {})
        self.axis_queries = []
        self.closed = False
        self.grab_count = 0
        self.ungrab_count = 0
        self.grabbed = False
        self.grab_error = None
        self.ungrab_error = None

    @property
    def fd(self):
        return self._read_fd

    @property
    def pending_events(self):
        with self._lock:
            return len(self._events)

    def capabilities(self):
        return self._capabilities

    def absinfo(self, axis):
        from types import SimpleNamespace

        if self._disconnected:
            raise OSError(errno.ENODEV, "No such device")
        self.axis_queries.append(axis)
        if axis in self._axis_ranges:
            minimum, maximum = self._axis_ranges[axis]
        elif axis == ecodes.ABS_RZ:
            minimum, maximum = 0, 255
        elif axis in (ecodes.ABS_HAT0X, ecodes.ABS_HAT0Y):
            minimum, maximum = -1, 1
        else:
            minimum, maximum = -32768, 32767
        if axis == ecodes.ABS_RZ or minimum < 0 < maximum:
            default = 0
        else:
            default = (minimum + maximum) // 2
        return SimpleNamespace(
            min=minimum,
            max=maximum,
            value=self._axis_values.get(axis, default),
        )

    def pump(self, *events):
        with self._lock:
            self._events.extend(events)
            os.write(self._write_fd, b"x")

    def disconnect(self):
        with self._lock:
            self._disconnected = True
            os.write(self._write_fd, b"x")

    def read_one(self):
        with self._lock:
            if self._disconnected:
                raise OSError(errno.ENODEV, "No such device")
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
        if self.closed:
            return
        self.closed = True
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
    config = make_config(speed=100, updates_per_second=100, activation_mode="hold")
    device = PipeGamepad()
    output = FakeOutput()
    state = pm.MouseState(config)
    stop = threading.Event()
    errors = []

    def run():
        try:
            pm.run_device(device, state, output, stop)
        except Exception as exc:  # noqa: BLE001  # surfaced in the test thread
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
        wait_for(lambda: (ecodes.EV_REL, ecodes.REL_X, 1) in output.writes)
        assert device.grabbed
        assert device.grab_count == 1
        device.pump(absolute(config.move_x_axis, 0))

        device.pump(key(config.left_click_sources[0].code))
        wait_for(lambda: (ecodes.EV_KEY, ecodes.BTN_LEFT, 1) in output.writes)
        device.pump(key(config.left_click_sources[0].code, 0))
        wait_for(lambda: (ecodes.EV_KEY, ecodes.BTN_LEFT, 0) in output.writes)

        device.pump(key(config.right_click_sources[0].code))
        wait_for(lambda: (ecodes.EV_KEY, ecodes.BTN_RIGHT, 1) in output.writes)
        device.pump(key(config.activation_buttons[0], 0))
        wait_for(lambda: (ecodes.EV_KEY, ecodes.BTN_RIGHT, 0) in output.writes)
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
        except Exception as exc:  # noqa: BLE001  # surfaced in the test thread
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
        wait_for(lambda: (ecodes.EV_REL, ecodes.REL_X, 1) in output.writes)
        assert state.active
        assert device.grabbed
        assert device.grab_count == 1

        device.pump(*(key(button) for button in config.activation_buttons))
        wait_for(lambda: (ecodes.EV_KEY, ecodes.BTN_LEFT, 0) in output.writes)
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
        except Exception as exc:  # noqa: BLE001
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
        except Exception as exc:  # noqa: BLE001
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
        (mapping.axis for mapping in config.axis_mappings + config.relative_mappings),
    )


def test_auto_discovery_skips_incompatible_devices_and_virtual_output(monkeypatch):
    config = make_config()
    incompatible = CapabilityGamepad("/dev/input/event0", "other", [], [])
    virtual_output = CapabilityGamepad(
        "/dev/input/event1", config.output_name, all_keys(config), all_axes(config)
    )
    compatible = CapabilityGamepad(
        "/dev/input/event2", "first real pad", all_keys(config), all_axes(config)
    )
    second_compatible = CapabilityGamepad(
        "/dev/input/event3", "second real pad", all_keys(config), all_axes(config)
    )
    devices = {
        device.path: device
        for device in (
            incompatible,
            virtual_output,
            compatible,
            second_compatible,
        )
    }
    monkeypatch.setattr(pm, "input_device_paths", lambda: list(devices))
    monkeypatch.setattr(pm.evdev, "InputDevice", lambda path: devices[path])

    assert pm.open_gamepads(config) == [compatible, second_compatible]
    assert incompatible.closed
    assert virtual_output.closed
    assert not compatible.closed
    assert not second_compatible.closed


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
        set(config.activation_buttons).union(click_codes(config, ecodes.EV_KEY)),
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
    monkeypatch.setattr(pm, "input_device_paths", list)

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
        activation_mode="hold",
        button_mappings=(
            config_types.ButtonKeyMapping(ecodes.BTN_SELECT, ecodes.KEY_ENTER),
        ),
    )
    device = managed_gamepad(config, "/dev/input/event8", "disconnecting pad")
    with MultiDeviceRuntime(monkeypatch, config, device) as runtime:
        press_chord(device, config)
        device.pump(
            key(config.left_click_sources[0].code),
            key(ecodes.BTN_SELECT),
        )
        wait_for(lambda: (ecodes.EV_KEY, ecodes.KEY_ENTER, 1) in runtime.output.writes)
        runtime.drop(device)
        wait_for(lambda: device.closed)
        wait_for(lambda: (ecodes.EV_KEY, ecodes.BTN_LEFT, 0) in runtime.output.writes)
        wait_for(lambda: (ecodes.EV_KEY, ecodes.KEY_ENTER, 0) in runtime.output.writes)

        replacement = managed_gamepad(config, device.path, "replacement")
        runtime.add(replacement)
        press_chord(replacement, config)
        wait_for(lambda: replacement.grabbed)

    assert device.closed
    assert runtime.output.closed
    assert (ecodes.EV_KEY, ecodes.BTN_LEFT, 0) in runtime.output.writes
    assert (ecodes.EV_KEY, ecodes.KEY_ENTER, 0) in runtime.output.writes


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
    config = make_config(activation_mode="hold")
    device = managed_gamepad(config, "/dev/input/event8", "early disconnect")

    def fail_absinfo(_axis):
        raise OSError(errno.ENODEV, "No such device")

    monkeypatch.setattr(device, "absinfo", fail_absinfo)
    with MultiDeviceRuntime(monkeypatch, config, device) as runtime:
        wait_for(lambda: device in runtime.opened)
        runtime.unpublish(device)
        press_chord(device, config)
        wait_for(lambda: device.closed)

        replacement = managed_gamepad(config, device.path, "replacement")
        runtime.add(replacement)
        press_chord(replacement, config)
        wait_for(lambda: replacement.grabbed)

    assert device.closed
    assert runtime.output.closed


class PausedOwnerOnlySelector:
    """Return only the owner's readiness once, leaving other queues pending."""

    def __init__(self, delegate, owner, pause_requested, paused, resume):
        self.delegate = delegate
        self.owner = owner
        self.pause_requested = pause_requested
        self.paused = paused
        self.resume = resume

    def register(self, fd, events, data=None):
        return self.delegate.register(fd, events, data)

    def unregister(self, fd):
        return self.delegate.unregister(fd)

    def close(self):
        self.delegate.close()

    def select(self, timeout=None):
        ready = self.delegate.select(timeout)
        if self.pause_requested.is_set() and ready:
            self.pause_requested.clear()
            self.paused.set()
            if not self.resume.wait(1):
                raise AssertionError("Timed out waiting to resume selector")
            ready = self.delegate.select(0)
            return [item for item in ready if item[0].data.device is self.owner]
        return ready


class MultiDeviceRuntime:
    """Run the real daemon against a dynamically changing fake input directory."""

    def __init__(self, monkeypatch, config, *devices, expect_errors=False):
        self.config = config
        self.expect_errors = expect_errors
        self.output = FakeOutput()
        self.stop_event = threading.Event()
        self.available = {device.path: device for device in devices}
        self.devices = list(devices)
        self.opened = []
        self.errors = []
        monkeypatch.setattr(pm, "create_output", lambda _config: self.output)
        monkeypatch.setattr(pm, "input_device_paths", lambda: sorted(self.available))
        monkeypatch.setattr(pm, "DEVICE_RETRY_SECONDS", 0.01)

        def open_device(path):
            try:
                device = self.available[path]
            except KeyError as exc:
                raise OSError(errno.ENOENT, "No such device", path) from exc
            self.opened.append(device)
            return device

        monkeypatch.setattr(pm.evdev, "InputDevice", open_device)
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        try:
            pm.run_daemon(self.config, self.stop_event)
        except Exception as exc:  # noqa: BLE001 - surfaced during test cleanup
            self.errors.append(exc)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.stop_event.set()
        self.thread.join(timeout=2)
        for device in self.devices:
            device.close()
        assert not self.thread.is_alive()
        if exc_type is None and not self.expect_errors:
            assert self.errors == []
        return False

    def add(self, device):
        self.available[device.path] = device
        self.devices.append(device)

    def unpublish(self, device):
        self.available.pop(device.path, None)

    def drop(self, device):
        self.unpublish(device)
        device.disconnect()


def managed_gamepad(config, path, name, *, axis_values=None, axis_ranges=None):
    return PipeGamepad(
        path,
        name,
        all_keys(config),
        all_axes(config),
        axis_values=axis_values,
        axis_ranges=axis_ranges,
    )


def press_chord(device, config):
    device.pump(*(key(button) for button in config.activation_buttons))


def release_chord(device, config):
    device.pump(*(key(button, 0) for button in config.activation_buttons))


@pytest.mark.parametrize("activation_mode", ["hold", "toggle"])
def test_second_gamepad_activates_and_non_owner_is_isolated(
    monkeypatch, activation_mode
):
    config = make_config(
        activation_mode=activation_mode,
        speed=100,
        updates_per_second=100,
    )
    first = managed_gamepad(config, "/dev/input/event100", "first")
    second = managed_gamepad(config, "/dev/input/event101", "second")
    with MultiDeviceRuntime(monkeypatch, config, first, second) as runtime:
        press_chord(second, config)
        wait_for(lambda: second.grabbed)
        assert not first.grabbed

        second.pump(absolute(config.move_x_axis, 32767))
        wait_for(lambda: (ecodes.EV_REL, ecodes.REL_X, 1) in runtime.output.writes)
        second.pump(absolute(config.move_x_axis, 0))
        second.pump(
            key(config.left_click_sources[0].code),
            key(ecodes.BTN_SELECT),
        )
        wait_for(
            lambda: (ecodes.EV_KEY, ecodes.KEY_LEFTSHIFT, 1) in runtime.output.writes
        )
        runtime.output.writes.clear()

        # A non-owner chord, click, axis, and release cannot affect the session
        # or release the owner's held click and keyboard key.
        press_chord(first, config)
        first.pump(
            absolute(config.move_x_axis, -32768),
            key(config.left_click_sources[0].code),
            key(ecodes.BTN_SELECT),
        )
        release_chord(first, config)
        first.pump(
            key(config.left_click_sources[0].code, 0),
            key(ecodes.BTN_SELECT, 0),
        )
        wait_for(lambda: not first.pending_events)
        time.sleep(0.02)
        assert runtime.output.writes == []
        assert second.grabbed
        assert not first.grabbed

        # The owner still works after the isolated non-owner input.
        second.pump(absolute(config.move_x_axis, 32767))
        wait_for(lambda: (ecodes.EV_REL, ecodes.REL_X, 1) in runtime.output.writes)
        second.pump(absolute(config.move_x_axis, 0))

        if activation_mode == "hold":
            second.pump(key(config.activation_buttons[0], 0))
        else:
            release_chord(second, config)
            press_chord(second, config)
        wait_for(lambda: not second.grabbed)
        assert (ecodes.EV_KEY, ecodes.BTN_LEFT, 0) in runtime.output.writes
        assert (ecodes.EV_KEY, ecodes.KEY_LEFTSHIFT, 0) in runtime.output.writes

        # The attempted non-owner chord was released, so a fresh chord can claim.
        press_chord(first, config)
        wait_for(lambda: first.grabbed)
        assert not second.grabbed
        first.pump(absolute(config.move_x_axis, 32767))
        wait_for(lambda: (ecodes.EV_REL, ecodes.REL_X, 1) in runtime.output.writes)


def test_chord_cannot_span_gamepads(monkeypatch):
    config = make_config(activation_mode="hold")
    first = managed_gamepad(config, "/dev/input/event100", "first")
    second = managed_gamepad(config, "/dev/input/event101", "second")
    with MultiDeviceRuntime(monkeypatch, config, first, second) as runtime:
        split = len(config.activation_buttons) // 2
        first.pump(*(key(button) for button in config.activation_buttons[:split]))
        second.pump(*(key(button) for button in config.activation_buttons[split:]))
        first.pump(absolute(config.move_x_axis, 32767))
        second.pump(absolute(config.move_x_axis, 32767))
        wait_for(lambda: not first.pending_events and not second.pending_events)
        time.sleep(0.05)
        assert runtime.output.writes == []
        assert not first.grabbed
        assert not second.grabbed


def test_held_non_owner_chord_requires_full_release_before_handoff(monkeypatch):
    config = make_config(activation_mode="hold", speed=100)
    first = managed_gamepad(config, "/dev/input/event100", "first")
    second = managed_gamepad(config, "/dev/input/event101", "second")
    with MultiDeviceRuntime(monkeypatch, config, first, second):
        press_chord(first, config)
        wait_for(lambda: first.grabbed)
        # Queue the non-owner chord and owner release in the same readiness
        # batch. The owner is processed last so the attempt stays suppressed.
        press_chord(second, config)
        first.pump(key(config.activation_buttons[0], 0))
        wait_for(lambda: not first.grabbed)

        # Re-pressing only part of a chord held during the first session is stale.
        second.pump(key(config.activation_buttons[0], 0))
        press_chord(second, config)
        time.sleep(0.05)
        assert not second.grabbed

        release_chord(second, config)
        press_chord(second, config)
        wait_for(lambda: second.grabbed)
        assert not first.grabbed


def test_hotplugged_gamepad_and_reused_path_can_activate(monkeypatch):
    config = make_config(activation_mode="hold")
    first = managed_gamepad(config, "/dev/input/event100", "first")
    with MultiDeviceRuntime(monkeypatch, config, first) as runtime:
        press_chord(first, config)
        wait_for(lambda: first.grabbed)
        second = managed_gamepad(config, "/dev/input/event101", "second")
        runtime.add(second)
        runtime.unpublish(first)
        first.disconnect()
        wait_for(lambda: first.closed)

        press_chord(second, config)
        wait_for(lambda: second.grabbed)
        runtime.drop(second)
        wait_for(lambda: second.closed)

        replacement = managed_gamepad(config, second.path, "replacement")
        runtime.add(replacement)
        press_chord(replacement, config)
        wait_for(lambda: replacement.grabbed)
        assert replacement is not second


def test_owner_disconnect_releases_outputs_and_preserves_other_gamepad(monkeypatch):
    config = make_config(activation_mode="hold")
    owner = managed_gamepad(config, "/dev/input/event100", "owner")
    other = managed_gamepad(config, "/dev/input/event101", "other")
    with MultiDeviceRuntime(monkeypatch, config, owner, other) as runtime:
        owner.pump(*(key(button) for button in config.activation_buttons))
        owner.pump(
            key(config.left_click_sources[0].code),
            key(ecodes.BTN_SELECT),
        )
        wait_for(
            lambda: (ecodes.EV_KEY, ecodes.KEY_LEFTSHIFT, 1) in runtime.output.writes
        )
        runtime.drop(owner)
        wait_for(lambda: owner.closed)
        wait_for(lambda: (ecodes.EV_KEY, ecodes.BTN_LEFT, 0) in runtime.output.writes)
        wait_for(
            lambda: (ecodes.EV_KEY, ecodes.KEY_LEFTSHIFT, 0) in runtime.output.writes
        )

        press_chord(other, config)
        wait_for(lambda: other.grabbed)
        assert not owner.grabbed


def test_idle_disconnect_does_not_interrupt_owner(monkeypatch):
    config = make_config(activation_mode="hold", speed=100)
    owner = managed_gamepad(config, "/dev/input/event100", "owner")
    idle = managed_gamepad(config, "/dev/input/event101", "idle")
    with MultiDeviceRuntime(monkeypatch, config, owner, idle) as runtime:
        press_chord(owner, config)
        wait_for(lambda: owner.grabbed)
        runtime.drop(idle)
        wait_for(lambda: idle.closed)
        owner.pump(absolute(config.move_x_axis, 32767))
        wait_for(lambda: (ecodes.EV_REL, ecodes.REL_X, 1) in runtime.output.writes)
        assert owner.grabbed
        assert not owner.closed


def test_grab_failure_rolls_back_candidate_activation(monkeypatch):
    config = make_config(activation_mode="hold")
    busy = managed_gamepad(config, "/dev/input/event100", "busy")
    busy.grab_error = OSError(errno.EBUSY, "Device or resource busy")
    with MultiDeviceRuntime(monkeypatch, config, busy, expect_errors=True) as runtime:
        press_chord(busy, config)
        wait_for(lambda: runtime.errors)
        assert not busy.grabbed
        assert busy.closed
        assert runtime.output.closed


def test_multi_device_shutdown_closes_every_gamepad_and_releases_output(monkeypatch):
    config = make_config(activation_mode="hold")
    owner = managed_gamepad(config, "/dev/input/event100", "owner")
    idle = managed_gamepad(config, "/dev/input/event101", "idle")
    runtime = MultiDeviceRuntime(monkeypatch, config, owner, idle)
    runtime.thread.start()
    press_chord(owner, config)
    owner.pump(key(config.left_click_sources[0].code))
    wait_for(lambda: (ecodes.EV_KEY, ecodes.BTN_LEFT, 1) in runtime.output.writes)
    runtime.stop_event.set()
    runtime.thread.join(timeout=2)
    assert not runtime.thread.is_alive()
    assert runtime.errors == []
    assert owner.closed
    assert idle.closed
    assert not owner.grabbed
    assert runtime.output.closed
    assert (ecodes.EV_KEY, ecodes.BTN_LEFT, 0) in runtime.output.writes


def test_explicit_path_ignores_other_compatible_gamepads(monkeypatch):
    config = make_config(activation_mode="hold", device_path="/dev/input/event100")
    selected = managed_gamepad(config, config.device_path, "selected")
    other = managed_gamepad(config, "/dev/input/event101", "other")
    with MultiDeviceRuntime(monkeypatch, config, selected, other) as runtime:
        press_chord(other, config)
        time.sleep(0.05)
        assert not other.grabbed
        assert other not in runtime.opened
        assert runtime.output.writes == []

        press_chord(selected, config)
        wait_for(lambda: selected.grabbed)
        assert runtime.opened == [selected]


def test_handoff_uses_new_owner_axis_range_and_snapshot(monkeypatch):
    config = make_config(activation_mode="hold", speed=100)
    first = managed_gamepad(config, "/dev/input/event100", "signed axes")
    second = managed_gamepad(
        config,
        "/dev/input/event101",
        "unsigned axes",
        axis_values={config.move_x_axis: 255},
        axis_ranges={config.move_x_axis: (0, 255)},
    )
    with MultiDeviceRuntime(monkeypatch, config, first, second) as runtime:
        press_chord(first, config)
        wait_for(lambda: first.grabbed)
        first.pump(key(config.activation_buttons[0], 0))
        wait_for(lambda: not first.grabbed)
        runtime.output.writes.clear()

        # The new owner starts fully deflected on a 0..255 axis. Reusing the
        # previous owner's signed range would not produce immediate movement.
        press_chord(second, config)
        wait_for(
            lambda: (ecodes.EV_REL, ecodes.REL_X, 1) in runtime.output.writes,
            timeout=0.2,
        )
        assert second.grabbed


def test_multi_gamepad_ownership_without_grabbing(monkeypatch):
    config = make_config(activation_mode="hold", grab_in_mouse_mode=False, speed=100)
    first = managed_gamepad(config, "/dev/input/event100", "first")
    second = managed_gamepad(config, "/dev/input/event101", "second")
    with MultiDeviceRuntime(monkeypatch, config, first, second) as runtime:
        press_chord(second, config)
        second.pump(absolute(config.move_x_axis, 32767))
        wait_for(lambda: (ecodes.EV_REL, ecodes.REL_X, 1) in runtime.output.writes)
        assert second.grab_count == 0
        second.pump(absolute(config.move_x_axis, 0))

        second.pump(key(config.left_click_sources[0].code))
        wait_for(lambda: (ecodes.EV_KEY, ecodes.BTN_LEFT, 1) in runtime.output.writes)
        second.pump(key(config.activation_buttons[0], 0))
        wait_for(lambda: (ecodes.EV_KEY, ecodes.BTN_LEFT, 0) in runtime.output.writes)

        press_chord(first, config)
        first.pump(absolute(config.move_x_axis, -32768))
        wait_for(lambda: (ecodes.EV_REL, ecodes.REL_X, -1) in runtime.output.writes)
        assert first.grab_count == 0
        assert second.grab_count == 0
        assert first.ungrab_count == 0
        assert second.ungrab_count == 0


@pytest.mark.parametrize("end_session", ["deactivate", "disconnect"])
def test_queued_non_owner_chord_is_not_a_handoff(monkeypatch, end_session):
    config = make_config(activation_mode="hold")
    owner = managed_gamepad(config, "/dev/input/event100", "owner")
    other = managed_gamepad(config, "/dev/input/event101", "other")
    real_selector = pm.selectors.DefaultSelector
    pause_requested = threading.Event()
    paused = threading.Event()
    resume = threading.Event()

    def make_selector():
        return PausedOwnerOnlySelector(
            real_selector(), owner, pause_requested, paused, resume
        )

    monkeypatch.setattr(pm.selectors, "DefaultSelector", make_selector)
    with MultiDeviceRuntime(monkeypatch, config, owner, other) as runtime:
        press_chord(owner, config)
        wait_for(lambda: owner.grabbed)

        pause_requested.set()
        press_chord(other, config)
        wait_for(lambda: paused.is_set())
        if end_session == "deactivate":
            owner.pump(key(config.activation_buttons[0], 0))
        else:
            # Disconnect only after both devices have pending input.
            runtime.drop(owner)
        resume.set()

        if end_session == "deactivate":
            wait_for(lambda: not owner.grabbed)
        else:
            wait_for(lambda: owner.closed)
        wait_for(lambda: not other.pending_events)
        time.sleep(0.05)
        assert not other.grabbed

        release_chord(other, config)
        press_chord(other, config)
        wait_for(lambda: other.grabbed)


def test_fresh_chord_immediately_after_ungrab_can_activate(monkeypatch):
    config = make_config(activation_mode="hold")
    owner = managed_gamepad(config, "/dev/input/event100", "owner")
    other = managed_gamepad(config, "/dev/input/event101", "other")
    real_selector = pm.selectors.DefaultSelector
    pause_requested = threading.Event()
    paused = threading.Event()
    resume = threading.Event()
    injected = False

    def make_selector():
        return PausedOwnerOnlySelector(
            real_selector(), owner, pause_requested, paused, resume
        )

    original_set_grab = pm._set_gamepad_grab

    def inject_fresh_after_ungrab(device, grab):
        nonlocal injected
        original_set_grab(device, grab)
        if device is owner and not grab and not injected:
            injected = True
            # This complete release-and-press sequence is newer than the
            # transition cleanup and must not be suppressed with the old queue.
            release_chord(other, config)
            press_chord(other, config)

    monkeypatch.setattr(pm.selectors, "DefaultSelector", make_selector)
    monkeypatch.setattr(pm, "_set_gamepad_grab", inject_fresh_after_ungrab)
    with MultiDeviceRuntime(monkeypatch, config, owner, other):
        press_chord(owner, config)
        wait_for(lambda: owner.grabbed)

        pause_requested.set()
        press_chord(other, config)
        wait_for(lambda: paused.is_set())
        owner.pump(key(config.activation_buttons[0], 0))
        resume.set()

        wait_for(lambda: other.grabbed)
        assert injected
        assert not owner.grabbed


def test_registration_failure_closes_pending_devices(monkeypatch):
    config = make_config()
    first = managed_gamepad(config, "/dev/input/event100", "first")
    failing = managed_gamepad(config, "/dev/input/event101", "failing")
    pending = managed_gamepad(config, "/dev/input/event102", "pending")
    real_selector = pm.selectors.DefaultSelector

    class FailingSelector:
        def __init__(self):
            self.delegate = real_selector()

        def register(self, fd, events, data=None):
            if data.device is failing:
                raise OSError(errno.EIO, "registration failed")
            return self.delegate.register(fd, events, data)

        def unregister(self, fd):
            return self.delegate.unregister(fd)

        def close(self):
            self.delegate.close()

        def select(self, timeout=None):
            return self.delegate.select(timeout)

    monkeypatch.setattr(pm.selectors, "DefaultSelector", FailingSelector)
    with MultiDeviceRuntime(
        monkeypatch, config, first, failing, pending, expect_errors=True
    ) as runtime:
        wait_for(lambda: runtime.errors)
        assert first.closed
        assert failing.closed
        assert pending.closed
        assert runtime.output.closed


def test_output_release_failure_still_closes_all_gamepads(monkeypatch):
    config = make_config(activation_mode="hold")
    owner = managed_gamepad(config, "/dev/input/event100", "owner")
    idle = managed_gamepad(config, "/dev/input/event101", "idle")
    runtime = MultiDeviceRuntime(monkeypatch, config, owner, idle, expect_errors=True)
    runtime.thread.start()
    press_chord(owner, config)
    owner.pump(key(config.left_click_sources[0].code))
    wait_for(lambda: (ecodes.EV_KEY, ecodes.BTN_LEFT, 1) in runtime.output.writes)

    original_write = runtime.output.write

    def fail_release(event_type, code, value):
        if value == 0:
            raise OSError(errno.EIO, "output release failed")
        original_write(event_type, code, value)

    runtime.output.write = fail_release
    runtime.stop_event.set()
    runtime.thread.join(timeout=2)
    assert not runtime.thread.is_alive()
    assert runtime.errors
    assert owner.closed
    assert idle.closed
    assert not owner.grabbed
    assert runtime.output.closed
