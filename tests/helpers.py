from types import SimpleNamespace

from evdev import ecodes

import padmousinger.config as pm


ACTIVATION = (
    ecodes.BTN_THUMBL,
    ecodes.BTN_THUMBR,
    ecodes.BTN_TL,
)


def make_config(**overrides):
    values = {
        "device_path": "auto",
        "grab_in_mouse_mode": True,
        "activation_mode": "toggle",
        "activation_buttons": ACTIVATION,
        "move_x_axis": ecodes.ABS_X,
        "move_y_axis": ecodes.ABS_Y,
        "left_click_sources": (
            pm.ClickSource(ecodes.EV_KEY, ecodes.BTN_TR),
        ),
        "right_click_sources": (
            pm.ClickSource(ecodes.EV_KEY, ecodes.BTN_TR2),
            pm.ClickSource(ecodes.EV_ABS, ecodes.ABS_RZ),
        ),
        "deadzone": 0.0,
        "speed": 1000.0,
        # Preserve the old linear behavior for unrelated state tests.
        "max_speed": 1000.0,
        "response_curve": 1.0,
        "acceleration_time": 1.2,
        "direction_reset_angle": 60.0,
        "updates_per_second": 100.0,
        "invert_x": False,
        "invert_y": False,
        "button_mappings": (
            pm.ButtonKeyMapping(ecodes.BTN_SOUTH, ecodes.KEY_ENTER),
            pm.ButtonKeyMapping(ecodes.BTN_EAST, ecodes.KEY_ESC),
            pm.ButtonKeyMapping(ecodes.BTN_NORTH, ecodes.KEY_TAB),
            pm.ButtonKeyMapping(ecodes.BTN_WEST, ecodes.KEY_SPACE),
            pm.ButtonKeyMapping(ecodes.BTN_START, ecodes.KEY_ONSCREEN_KEYBOARD),
            pm.ButtonKeyMapping(ecodes.BTN_SELECT, ecodes.KEY_LEFTSHIFT),
            pm.ButtonKeyMapping(ecodes.BTN_MODE, ecodes.KEY_LEFTMETA),
        ),
        "axis_mappings": (
            pm.AxisKeyMapping(ecodes.ABS_HAT0Y, -1, ecodes.KEY_UP),
            pm.AxisKeyMapping(ecodes.ABS_HAT0Y, 1, ecodes.KEY_DOWN),
            pm.AxisKeyMapping(ecodes.ABS_HAT0X, -1, ecodes.KEY_LEFT),
            pm.AxisKeyMapping(ecodes.ABS_HAT0X, 1, ecodes.KEY_RIGHT),
            pm.AxisKeyMapping(ecodes.ABS_RX, -1, ecodes.KEY_VOLUMEDOWN),
            pm.AxisKeyMapping(ecodes.ABS_RX, 1, ecodes.KEY_VOLUMEUP),
        ),
        "relative_mappings": (
            pm.AxisRelativeMapping(ecodes.ABS_RY, -1, ecodes.REL_WHEEL, 1),
            pm.AxisRelativeMapping(ecodes.ABS_RY, 1, ecodes.REL_WHEEL, -1),
        ),
        "mouse_deadzone": 0.15,
        "mouse_speed": 12.0,
        "mouse_max_speed": 60.0,
        "mouse_acceleration_time": 2.0,
        "mouse_response_curve": 1.0,
        "axis_threshold": 0.5,
        "axis_repeat_delay": 0.4,
        "axis_repeat_interval": 0.15,
        "output_name": "test-padmousinger-mouse",
    }
    values.update(overrides)
    if "speed" in overrides and "max_speed" not in overrides:
        values["max_speed"] = overrides["speed"]
    if "mouse_speed" in overrides and "mouse_max_speed" not in overrides:
        values["mouse_max_speed"] = overrides["mouse_speed"]
    return pm.Config(**values)


class FakeOutput:
    def __init__(self):
        self.writes = []
        self.syn_count = 0
        self.closed = False

    def write(self, event_type, code, value):
        self.writes.append((event_type, code, value))

    def syn(self):
        self.syn_count += 1

    def close(self):
        self.closed = True


def key(code, value=1):
    return SimpleNamespace(type=ecodes.EV_KEY, code=code, value=value)


def absolute(code, value):
    return SimpleNamespace(type=ecodes.EV_ABS, code=code, value=value)


def press_activation(state, output, *, skip=()):
    for button in state.config.activation_buttons:
        if button not in skip:
            state.handle_event(key(button), output)


def release_activation(state, output, *, skip=()):
    for button in state.config.activation_buttons:
        if button not in skip:
            state.handle_event(key(button, 0), output)
