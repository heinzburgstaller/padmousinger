"""Opt-in end-to-end coverage using real evdev/uinput devices.

Run with PADMOUSINGER_E2E=1. No physical gamepad or display server is needed.
The virtual output mouse is grabbed before events are injected so the test does
not move a desktop cursor.
"""

import os
import select
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from evdev import UInput, ecodes
import evdev


pytestmark = pytest.mark.e2e

if os.environ.get("PADMOUSINGER_E2E") != "1":
    pytest.skip(
        "uinput E2E is opt-in; set PADMOUSINGER_E2E=1 to run it",
        allow_module_level=True,
    )
if not Path("/dev/uinput").exists():
    pytest.skip("/dev/uinput is unavailable", allow_module_level=True)
if not os.access("/dev/uinput", os.R_OK | os.W_OK):
    pytest.skip("/dev/uinput is not writable by this user", allow_module_level=True)


ROOT = Path(__file__).resolve().parents[1]
ACTIVATION = (
    ecodes.BTN_THUMBR,
    ecodes.BTN_WEST,
    ecodes.BTN_SOUTH,
    ecodes.BTN_NORTH,
    ecodes.BTN_EAST,
)


def find_device(name, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for path in evdev.list_devices():
            try:
                device = evdev.InputDevice(path)
            except PermissionError:
                sysfs_name = Path(
                    f"/sys/class/input/{Path(path).name}/device/name"
                )
                try:
                    matches = sysfs_name.read_text(encoding="utf-8").strip() == name
                except OSError:
                    matches = False
                if matches:
                    pytest.skip(
                        f"Virtual device {path} exists but is not readable; "
                        "run the E2E test as root or configure input-group access"
                    )
                continue
            except OSError:
                continue
            if device.name == name:
                return device
            device.close()
        time.sleep(0.05)
    # On a normal unprivileged desktop, udev may create a virtual mouse as
    # root:input without granting this user read access. Confirm that specific
    # condition through sysfs instead of reporting it as a missing device.
    for event_path in Path("/sys/devices/virtual/input").glob("input*/event*"):
        try:
            matches = (event_path.parent / "name").read_text(
                encoding="utf-8"
            ).strip() == name
        except OSError:
            continue
        if matches:
            device_path = Path("/dev/input") / event_path.name
            if device_path.exists() and not os.access(device_path, os.R_OK):
                pytest.skip(
                    f"Virtual device {device_path} exists but is not readable; "
                    "run the E2E test as root or configure input-group access"
                )
    raise AssertionError(f"Virtual input device {name!r} did not appear")


def emit(device, event_type, code, value):
    device.write(event_type, code, value)
    device.syn()


def read_available(device, timeout=0):
    readable, _, _ = select.select([device.fd], [], [], timeout)
    if not readable:
        return []
    try:
        return list(device.read())
    except BlockingIOError:
        return []


def drain(device):
    events = []
    while True:
        batch = read_available(device, 0.02)
        if not batch:
            return events
        events.extend(batch)


def wait_for_event(device, predicate, timeout=4):
    deadline = time.monotonic() + timeout
    seen = []
    while time.monotonic() < deadline:
        for event in read_available(device, 0.1):
            seen.append((event.type, event.code, event.value))
            if predicate(event):
                return event
    raise AssertionError(f"Expected input event not received; last events: {seen[-20:]}")


def wait_for_key(device, code, value, timeout=4):
    return wait_for_event(
        device,
        lambda event: (
            event.type == ecodes.EV_KEY
            and event.code == code
            and event.value == value
        ),
        timeout,
    )


def test_real_daemon_with_virtual_gamepad_and_mouse(tmp_path):
    suffix = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
    source_name = f"padmousinger-test-gamepad-{suffix}"
    output_name = f"padmousinger-test-mouse-{suffix}"
    source = UInput(
        {
            ecodes.EV_KEY: list(ACTIVATION) + [ecodes.BTN_TR, ecodes.BTN_TR2],
            ecodes.EV_ABS: [
                (
                    ecodes.ABS_RX,
                    evdev.AbsInfo(0, -32768, 32767, 0, 0, 0),
                ),
                (
                    ecodes.ABS_RY,
                    evdev.AbsInfo(0, -32768, 32767, 0, 0, 0),
                ),
                (
                    ecodes.ABS_RZ,
                    evdev.AbsInfo(0, 0, 255, 0, 0, 0),
                ),
            ],
        },
        name=source_name,
    )
    process = None
    output = None
    observer = None
    try:
        source_info = find_device(source_name)
        source_path = source_info.path
        source_info.close()
        config_path = tmp_path / "e2e.ini"
        config_path.write_text(
            f"""
[device]
path = {source_path}
grab_in_mouse_mode = true
[mapping]
activation_mode = hold
activation_buttons = BTN_THUMBR, BTN_WEST, BTN_SOUTH, BTN_NORTH, BTN_EAST
move_x_axis = ABS_RX
move_y_axis = ABS_RY
left_click_button = BTN_TR
right_click_button = BTN_TR2 | ABS_RZ
[movement]
deadzone = 0
speed = 600
updates_per_second = 60
[keyboard]
button_map =
axis_map =
[mouse]
axis_map =
[output]
device_name = {output_name}
""",
            encoding="utf-8",
        )
        process = subprocess.Popen(
            [
                sys.executable,
                str(ROOT / "padmousinger.py"),
                "--config",
                str(config_path),
            ],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        output = find_device(output_name)
        output.grab()
        drain(output)
        # Allow the daemon to open the source and initialize its axis state.
        time.sleep(0.2)
        observer = evdev.InputDevice(source_path)
        drain(observer)

        for button in ACTIVATION[:-1]:
            emit(source, ecodes.EV_KEY, button, 1)
        emit(source, ecodes.EV_ABS, ecodes.ABS_RX, 32767)
        emit(source, ecodes.EV_KEY, ecodes.BTN_TR, 1)
        emit(source, ecodes.EV_KEY, ecodes.BTN_TR, 0)
        time.sleep(0.15)
        inactive_events = drain(output)
        assert not any(
            event.type in (ecodes.EV_REL, ecodes.EV_KEY)
            for event in inactive_events
        ), "Incomplete chord must not emit mouse movement or clicks"
        inactive_source_events = {
            (event.type, event.code, event.value)
            for event in drain(observer)
        }
        assert (ecodes.EV_ABS, ecodes.ABS_RX, 32767) in inactive_source_events
        assert (ecodes.EV_KEY, ecodes.BTN_TR, 1) in inactive_source_events
        assert (ecodes.EV_KEY, ecodes.BTN_TR, 0) in inactive_source_events

        emit(source, ecodes.EV_KEY, ACTIVATION[-1], 1)
        wait_for_event(
            output,
            lambda event: (
                event.type == ecodes.EV_REL
                and event.code == ecodes.REL_X
                and event.value > 0
            ),
        )
        emit(source, ecodes.EV_ABS, ecodes.ABS_RX, 0)

        emit(source, ecodes.EV_KEY, ecodes.BTN_TR, 1)
        wait_for_event(
            output,
            lambda event: (
                event.type == ecodes.EV_KEY
                and event.code == ecodes.BTN_LEFT
                and event.value == 1
            ),
        )
        emit(source, ecodes.EV_KEY, ecodes.BTN_TR, 0)
        wait_for_event(
            output,
            lambda event: (
                event.type == ecodes.EV_KEY
                and event.code == ecodes.BTN_LEFT
                and event.value == 0
            ),
        )

        # DualShock-style analog R2 uses the same right-click alternative group.
        emit(source, ecodes.EV_ABS, ecodes.ABS_RZ, 1)
        wait_for_event(
            output,
            lambda event: (
                event.type == ecodes.EV_KEY
                and event.code == ecodes.BTN_RIGHT
                and event.value == 1
            ),
        )
        emit(source, ecodes.EV_ABS, ecodes.ABS_RZ, 0)
        wait_for_event(
            output,
            lambda event: (
                event.type == ecodes.EV_KEY
                and event.code == ecodes.BTN_RIGHT
                and event.value == 0
            ),
        )

        # Discard the activation-boundary events that preceded the grab, then
        # verify that new source events reach only the virtual mouse.
        drain(observer)
        drain(output)
        emit(source, ecodes.EV_ABS, ecodes.ABS_RX, 32767)
        wait_for_event(
            output,
            lambda event: (
                event.type == ecodes.EV_REL
                and event.code == ecodes.REL_X
                and event.value > 0
            ),
        )
        emit(source, ecodes.EV_ABS, ecodes.ABS_RX, 0)

        # Releasing the chord while right-click is held must synthesize release.
        emit(source, ecodes.EV_KEY, ecodes.BTN_TR2, 1)
        wait_for_event(
            output,
            lambda event: (
                event.type == ecodes.EV_KEY
                and event.code == ecodes.BTN_RIGHT
                and event.value == 1
            ),
        )
        active_source_events = drain(observer)
        assert not any(
            event.type in (ecodes.EV_KEY, ecodes.EV_ABS)
            for event in active_source_events
        ), "Grabbed gamepad events must not reach another evdev client"

        emit(source, ecodes.EV_KEY, ACTIVATION[0], 0)
        wait_for_event(
            output,
            lambda event: (
                event.type == ecodes.EV_KEY
                and event.code == ecodes.BTN_RIGHT
                and event.value == 0
            ),
        )
        time.sleep(0.1)
        emit(source, ecodes.EV_KEY, ecodes.BTN_TR2, 0)
        wait_for_event(
            observer,
            lambda event: (
                event.type == ecodes.EV_KEY
                and event.code == ecodes.BTN_TR2
                and event.value == 0
            ),
        )

        # A real SIGTERM while a click is held must synthesize button-up before
        # the daemon closes its virtual mouse.
        emit(source, ecodes.EV_KEY, ACTIVATION[0], 1)
        emit(source, ecodes.EV_KEY, ecodes.BTN_TR, 1)
        wait_for_event(
            output,
            lambda event: (
                event.type == ecodes.EV_KEY
                and event.code == ecodes.BTN_LEFT
                and event.value == 1
            ),
        )
        process.terminate()
        wait_for_event(
            output,
            lambda event: (
                event.type == ecodes.EV_KEY
                and event.code == ecodes.BTN_LEFT
                and event.value == 0
            ),
        )
        process.wait(timeout=5)
        assert process.returncode == 0
        emit(source, ecodes.EV_KEY, ecodes.BTN_TR, 0)
        wait_for_event(
            observer,
            lambda event: (
                event.type == ecodes.EV_KEY
                and event.code == ecodes.BTN_TR
                and event.value == 0
            ),
        )
    finally:
        if process is not None:
            if process.poll() is None:
                process.terminate()
            try:
                logs, _ = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                logs, _ = process.communicate(timeout=5)
            if process.returncode != 0:
                print(logs)
        if output is not None:
            try:
                output.ungrab()
            except OSError:
                pass
            output.close()
        if observer is not None:
            observer.close()
        for button in ACTIVATION:
            try:
                emit(source, ecodes.EV_KEY, button, 0)
            except OSError:
                pass
        try:
            emit(source, ecodes.EV_ABS, ecodes.ABS_RZ, 0)
        except OSError:
            pass
        source.close()

    assert process.returncode == 0


def test_real_daemon_keyboard_mappings_repeat_and_cleanup(tmp_path):
    suffix = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
    source_name = f"padmousinger-test-keyboard-gamepad-{suffix}"
    output_name = f"padmousinger-test-keyboard-output-{suffix}"
    activation = (ecodes.BTN_THUMBL, ecodes.BTN_THUMBR, ecodes.BTN_TL)

    def centered():
        return evdev.AbsInfo(128, 0, 255, 0, 0, 0)

    source = UInput(
        {
            ecodes.EV_KEY: list(activation)
            + [
                ecodes.BTN_TR,
                ecodes.BTN_TR2,
                ecodes.BTN_SOUTH,
                ecodes.BTN_START,
                ecodes.BTN_MODE,
            ],
            ecodes.EV_ABS: [
                (ecodes.ABS_X, centered()),
                (ecodes.ABS_Y, centered()),
                (ecodes.ABS_RX, centered()),
                (ecodes.ABS_RY, centered()),
                (ecodes.ABS_HAT0Y, evdev.AbsInfo(0, -1, 1, 0, 0, 0)),
            ],
        },
        name=source_name,
    )
    process = None
    output = None
    try:
        source_info = find_device(source_name)
        source_path = source_info.path
        source_info.close()
        config_path = tmp_path / "keyboard-e2e.ini"
        config_path.write_text(
            f"""
[device]
path = {source_path}
grab_in_mouse_mode = true
[mapping]
activation_mode = hold
activation_buttons = BTN_THUMBL, BTN_THUMBR, BTN_TL
move_x_axis = ABS_X
move_y_axis = ABS_Y
left_click_button = BTN_TR
right_click_button = BTN_TR2
[movement]
deadzone = 0
updates_per_second = 10
[keyboard]
button_map =
    BTN_SOUTH:KEY_ENTER
    BTN_START:KEY_ONSCREEN_KEYBOARD
    BTN_MODE:SUPER_L
axis_map =
    ABS_HAT0Y-:KEY_UP
    ABS_HAT0Y+:KEY_DOWN
    ABS_RY-:KEY_VOLUMEUP
    ABS_RY+:KEY_VOLUMEDOWN
axis_repeat_delay = 0.1
axis_repeat_interval = 0.05
[mouse]
axis_map =
    ABS_RX-:REL_WHEEL+
    ABS_RX+:REL_WHEEL-
deadzone = 0.15
speed = 12
max_speed = 60
acceleration_time = 0.2
response_curve = 1.0
[output]
device_name = {output_name}
""",
            encoding="utf-8",
        )
        process = subprocess.Popen(
            [
                sys.executable,
                str(ROOT / "padmousinger.py"),
                "--config",
                str(config_path),
            ],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        output = find_device(output_name)
        output.grab()
        drain(output)
        time.sleep(0.2)

        for button in activation:
            emit(source, ecodes.EV_KEY, button, 1)

        for button, target in (
            (ecodes.BTN_SOUTH, ecodes.KEY_ENTER),
            (ecodes.BTN_START, ecodes.KEY_ONSCREEN_KEYBOARD),
            (ecodes.BTN_MODE, ecodes.KEY_LEFTMETA),
        ):
            emit(source, ecodes.EV_KEY, button, 1)
            wait_for_key(output, target, 1)
            emit(source, ecodes.EV_KEY, button, 0)
            wait_for_key(output, target, 0)

        emit(source, ecodes.EV_ABS, ecodes.ABS_HAT0Y, -1)
        wait_for_key(output, ecodes.KEY_UP, 1)
        # Repeats are release/press pairs because libinput ignores value=2.
        wait_for_key(output, ecodes.KEY_UP, 0)
        wait_for_key(output, ecodes.KEY_UP, 1)
        emit(source, ecodes.EV_ABS, ecodes.ABS_HAT0Y, 0)
        wait_for_key(output, ecodes.KEY_UP, 0)

        emit(source, ecodes.EV_ABS, ecodes.ABS_RY, 0)
        wait_for_key(output, ecodes.KEY_VOLUMEUP, 1)
        emit(source, ecodes.EV_ABS, ecodes.ABS_RY, 128)
        wait_for_key(output, ecodes.KEY_VOLUMEUP, 0)
        emit(source, ecodes.EV_ABS, ecodes.ABS_RY, 255)
        wait_for_key(output, ecodes.KEY_VOLUMEDOWN, 1)

        emit(source, ecodes.EV_ABS, ecodes.ABS_RX, 255)
        wait_for_event(
            output,
            lambda event: (
                event.type == ecodes.EV_REL
                and event.code == ecodes.REL_WHEEL
                and event.value == -1
            ),
        )
        # At 10 updates/s, the accelerated 60-step/s cap emits multi-step events.
        wait_for_event(
            output,
            lambda event: (
                event.type == ecodes.EV_REL
                and event.code == ecodes.REL_WHEEL
                and event.value <= -4
            ),
        )

        # Deactivation must synthesize key-up and stop key/wheel repeat streams.
        emit(source, ecodes.EV_KEY, activation[0], 0)
        wait_for_key(output, ecodes.KEY_VOLUMEDOWN, 0)
        time.sleep(0.15)
        assert not any(
            event.type in (ecodes.EV_KEY, ecodes.EV_REL)
            for event in drain(output)
        )
    finally:
        if process is not None:
            if process.poll() is None:
                process.terminate()
            try:
                logs, _ = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                logs, _ = process.communicate(timeout=5)
            if process.returncode != 0:
                print(logs)
        if output is not None:
            try:
                output.ungrab()
            except OSError:
                pass
            output.close()
        for button in activation + (
            ecodes.BTN_SOUTH,
            ecodes.BTN_START,
            ecodes.BTN_MODE,
        ):
            try:
                emit(source, ecodes.EV_KEY, button, 0)
            except OSError:
                pass
        try:
            emit(source, ecodes.EV_ABS, ecodes.ABS_HAT0Y, 0)
            emit(source, ecodes.EV_ABS, ecodes.ABS_RX, 128)
            emit(source, ecodes.EV_ABS, ecodes.ABS_RY, 128)
        except OSError:
            pass
        source.close()

    assert process.returncode == 0
