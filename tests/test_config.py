from pathlib import Path

import pytest
from evdev import ecodes

import padmousinger.config as pm
from padmousinger import cli

ROOT = Path(__file__).resolve().parents[1]


def write_config(tmp_path, content):
    path = tmp_path / "test.ini"
    path.write_text(content, encoding="utf-8")
    return path


def test_builtin_defaults_match_requested_mapping(tmp_path):
    config = pm.load_config(write_config(tmp_path, ""))

    assert config.device_path == "auto"
    assert config.grab_in_mouse_mode
    assert config.activation_mode == "toggle"
    assert config.activation_buttons == (
        ecodes.BTN_THUMBL,
        ecodes.BTN_THUMBR,
        ecodes.BTN_TL,
    )
    assert config.move_x_axis == ecodes.ABS_X
    assert config.move_y_axis == ecodes.ABS_Y
    assert config.left_click_sources == (pm.ClickSource(ecodes.EV_KEY, ecodes.BTN_TR),)
    assert config.right_click_sources == (
        pm.ClickSource(ecodes.EV_KEY, ecodes.BTN_TR2),
        pm.ClickSource(ecodes.EV_ABS, ecodes.ABS_RZ),
    )
    assert config.deadzone == pytest.approx(0.15)
    assert config.speed == pytest.approx(900)
    assert config.max_speed == pytest.approx(1800)
    assert config.response_curve == pytest.approx(1.5)
    assert config.acceleration_time == pytest.approx(1.2)
    assert config.direction_reset_angle == pytest.approx(60)
    assert config.updates_per_second == pytest.approx(100)
    assert not config.invert_x
    assert not config.invert_y
    assert config.button_mappings == (
        pm.ButtonKeyMapping(ecodes.BTN_SOUTH, ecodes.KEY_ENTER),
        pm.ButtonKeyMapping(ecodes.BTN_EAST, ecodes.KEY_ESC),
        pm.ButtonKeyMapping(ecodes.BTN_NORTH, ecodes.KEY_TAB),
        pm.ButtonKeyMapping(ecodes.BTN_WEST, ecodes.KEY_SPACE),
        pm.ButtonKeyMapping(ecodes.BTN_START, ecodes.KEY_ONSCREEN_KEYBOARD),
        pm.ButtonKeyMapping(ecodes.BTN_SELECT, ecodes.KEY_LEFTSHIFT),
        pm.ButtonKeyMapping(ecodes.BTN_MODE, ecodes.KEY_LEFTMETA),
    )
    assert config.axis_mappings == (
        pm.AxisKeyMapping(ecodes.ABS_HAT0Y, -1, ecodes.KEY_UP),
        pm.AxisKeyMapping(ecodes.ABS_HAT0Y, 1, ecodes.KEY_DOWN),
        pm.AxisKeyMapping(ecodes.ABS_HAT0X, -1, ecodes.KEY_LEFT),
        pm.AxisKeyMapping(ecodes.ABS_HAT0X, 1, ecodes.KEY_RIGHT),
        pm.AxisKeyMapping(ecodes.ABS_RX, -1, ecodes.KEY_VOLUMEDOWN),
        pm.AxisKeyMapping(ecodes.ABS_RX, 1, ecodes.KEY_VOLUMEUP),
    )
    assert config.relative_mappings == (
        pm.AxisRelativeMapping(ecodes.ABS_RY, -1, ecodes.REL_WHEEL, 1),
        pm.AxisRelativeMapping(ecodes.ABS_RY, 1, ecodes.REL_WHEEL, -1),
    )
    assert config.mouse_deadzone == pytest.approx(0.15)
    assert config.mouse_speed == pytest.approx(12)
    assert config.mouse_max_speed == pytest.approx(60)
    assert config.mouse_acceleration_time == pytest.approx(2)
    assert config.mouse_response_curve == pytest.approx(1)
    assert config.axis_threshold == pytest.approx(0.5)
    assert config.axis_repeat_delay == pytest.approx(0.4)
    assert config.axis_repeat_interval == pytest.approx(0.15)


def test_customizable_project_config_is_valid():
    config = pm.load_config(ROOT / "padmousinger.ini")

    assert config.activation_buttons
    assert config.activation_mode == "toggle"
    assert config.grab_in_mouse_mode
    assert config.output_name
    assert config.right_click_sources == (
        pm.ClickSource(ecodes.EV_KEY, ecodes.BTN_TR2),
        pm.ClickSource(ecodes.EV_ABS, ecodes.ABS_RZ),
    )
    assert {(mapping.source, mapping.target) for mapping in config.button_mappings} >= {
        (ecodes.BTN_START, ecodes.KEY_ONSCREEN_KEYBOARD),
        (ecodes.BTN_MODE, ecodes.KEY_LEFTMETA),
    }
    assert {
        (mapping.axis, mapping.direction, mapping.target)
        for mapping in config.axis_mappings
    } >= {
        (ecodes.ABS_RX, -1, ecodes.KEY_VOLUMEDOWN),
        (ecodes.ABS_RX, 1, ecodes.KEY_VOLUMEUP),
    }
    assert config.relative_mappings == (
        pm.AxisRelativeMapping(ecodes.ABS_RY, -1, ecodes.REL_WHEEL, 1),
        pm.AxisRelativeMapping(ecodes.ABS_RY, 1, ecodes.REL_WHEEL, -1),
    )
    assert config.mouse_deadzone == pytest.approx(0.15)
    assert config.mouse_speed == pytest.approx(12)
    assert config.mouse_max_speed == pytest.approx(60)
    assert config.mouse_acceleration_time == pytest.approx(2)
    assert config.mouse_response_curve == pytest.approx(1)


def test_custom_configuration(tmp_path):
    path = write_config(
        tmp_path,
        """
[device]
path = /dev/input/by-id/test-pad
grab_in_mouse_mode = false
[mapping]
activation_mode = ToGgLe
activation_buttons = BTN_TL, BTN_TR
move_x_axis = ABS_X
move_y_axis = ABS_Y
left_click_button = BTN_SOUTH
right_click_button = BTN_EAST
[movement]
deadzone = 0.25
speed = 1234.5
max_speed = 2345.6
response_curve = 2
acceleration_time = 0.8
direction_reset_angle = 45
updates_per_second = 60
invert_x = true
invert_y = yes
[keyboard]
button_map =
axis_map =
[mouse]
axis_map =
[output]
device_name = custom-mouse ; inline comment
""",
    )

    config = pm.load_config(path)

    assert config.device_path == "/dev/input/by-id/test-pad"
    assert not config.grab_in_mouse_mode
    assert config.activation_mode == "toggle"
    assert config.activation_buttons == (ecodes.BTN_TL, ecodes.BTN_TR)
    assert config.move_x_axis == ecodes.ABS_X
    assert config.move_y_axis == ecodes.ABS_Y
    assert config.left_click_sources == (
        pm.ClickSource(ecodes.EV_KEY, ecodes.BTN_SOUTH),
    )
    assert config.right_click_sources == (
        pm.ClickSource(ecodes.EV_KEY, ecodes.BTN_EAST),
    )
    assert config.deadzone == pytest.approx(0.25)
    assert config.speed == pytest.approx(1234.5)
    assert config.max_speed == pytest.approx(2345.6)
    assert config.response_curve == pytest.approx(2)
    assert config.acceleration_time == pytest.approx(0.8)
    assert config.direction_reset_angle == pytest.approx(45)
    assert config.tick_interval == pytest.approx(1 / 60)
    assert config.invert_x
    assert config.invert_y
    assert config.output_name == "custom-mouse"


@pytest.mark.parametrize("target", ["SUPER_L", "KEY_SUPER_L"])
def test_click_alternatives_and_super_key_alias(tmp_path, target):
    path = write_config(
        tmp_path,
        f"""
[mapping]
right_click_button = abs_rz | BTN_TR2
[keyboard]
button_map = BTN_MODE:{target}
""",
    )

    config = pm.load_config(path)

    assert config.right_click_sources == (
        pm.ClickSource(ecodes.EV_ABS, ecodes.ABS_RZ),
        pm.ClickSource(ecodes.EV_KEY, ecodes.BTN_TR2),
    )
    assert config.button_mappings == (
        pm.ButtonKeyMapping(ecodes.BTN_MODE, ecodes.KEY_LEFTMETA),
    )


def test_keyboard_mappings_accept_commas_newlines_and_custom_timing(tmp_path):
    path = write_config(
        tmp_path,
        """
[mapping]
activation_buttons = BTN_THUMBL, BTN_THUMBR, BTN_TL
move_x_axis = ABS_X
move_y_axis = ABS_Y
[keyboard]
button_map = BTN_SOUTH:KEY_ENTER, BTN_EAST:KEY_ESC
axis_map =
    ABS_HAT0Y-:KEY_UP
    ABS_HAT0Y+:KEY_DOWN, ABS_RY-:KEY_VOLUMEUP
    ABS_RY+:KEY_VOLUMEDOWN
axis_threshold = 0.65
axis_repeat_delay = 0
axis_repeat_interval = 0.2
[mouse]
axis_map =
""",
    )

    config = pm.load_config(path)

    assert config.button_mappings == (
        pm.ButtonKeyMapping(ecodes.BTN_SOUTH, ecodes.KEY_ENTER),
        pm.ButtonKeyMapping(ecodes.BTN_EAST, ecodes.KEY_ESC),
    )
    assert config.axis_mappings == (
        pm.AxisKeyMapping(ecodes.ABS_HAT0Y, -1, ecodes.KEY_UP),
        pm.AxisKeyMapping(ecodes.ABS_HAT0Y, 1, ecodes.KEY_DOWN),
        pm.AxisKeyMapping(ecodes.ABS_RY, -1, ecodes.KEY_VOLUMEUP),
        pm.AxisKeyMapping(ecodes.ABS_RY, 1, ecodes.KEY_VOLUMEDOWN),
    )
    assert config.axis_threshold == pytest.approx(0.65)
    assert config.axis_repeat_delay == 0
    assert config.axis_repeat_interval == pytest.approx(0.2)


def test_mouse_axis_mappings_parse_relative_event_directions(tmp_path):
    path = write_config(
        tmp_path,
        """
[mapping]
activation_buttons = BTN_THUMBL, BTN_THUMBR, BTN_TL
move_x_axis = ABS_X
move_y_axis = ABS_Y
[keyboard]
button_map =
axis_map =
[mouse]
axis_map =
    ABS_RY-:REL_WHEEL+
    ABS_RY+:REL_WHEEL-, ABS_RX-:REL_HWHEEL+
    ABS_RX+:REL_HWHEEL-
deadzone = 0.2
speed = 12.5
max_speed = 30
acceleration_time = 1.5
response_curve = 1.5
""",
    )

    config = pm.load_config(path)

    assert config.relative_mappings == (
        pm.AxisRelativeMapping(ecodes.ABS_RY, -1, ecodes.REL_WHEEL, 1),
        pm.AxisRelativeMapping(ecodes.ABS_RY, 1, ecodes.REL_WHEEL, -1),
        pm.AxisRelativeMapping(ecodes.ABS_RX, -1, ecodes.REL_HWHEEL, 1),
        pm.AxisRelativeMapping(ecodes.ABS_RX, 1, ecodes.REL_HWHEEL, -1),
    )
    assert config.mouse_deadzone == pytest.approx(0.2)
    assert config.mouse_speed == pytest.approx(12.5)
    assert config.mouse_max_speed == pytest.approx(30)
    assert config.mouse_acceleration_time == pytest.approx(1.5)
    assert config.mouse_response_curve == pytest.approx(1.5)


def test_missing_file_is_a_clear_config_error(tmp_path):
    with pytest.raises(pm.ConfigError, match="Cannot read configuration"):
        pm.load_config(tmp_path / "missing.ini")


def test_percent_characters_are_literal_not_interpolation(tmp_path):
    path = write_config(
        tmp_path,
        """
[device]
path = /dev/input/by-id/100%pad
[output]
device_name = 100% functional mouse
""",
    )

    config = pm.load_config(path)

    assert config.device_path == "/dev/input/by-id/100%pad"
    assert config.output_name == "100% functional mouse"


@pytest.mark.parametrize("name", ["x" * 80, "🎮" * 20])
def test_output_name_must_fit_linux_uinput_limit(tmp_path, name):
    path = write_config(tmp_path, f"[output]\ndevice_name = {name}\n")

    with pytest.raises(pm.ConfigError, match="79 UTF-8 bytes"):
        pm.load_config(path)


@pytest.mark.parametrize(
    "content, message",
    [
        ("[unknown]\nvalue = 1\n", "Unknown configuration section"),
        ("[movement]\nwarp = 10\n", "Unknown configuration option"),
        ("[mapping]\nactivation_mode = latch\n", "hold.*toggle"),
        ("[mapping]\nactivation_buttons = BTN_NOPE\n", "unknown evdev event"),
        ("[mapping]\nactivation_buttons = ABS_RX\n", "expected a BTN_"),
        ("[mapping]\nmove_x_axis = BTN_SOUTH\n", "expected an ABS_"),
        ("[mapping]\nactivation_buttons =\n", "must not be empty"),
        (
            "[mapping]\nactivation_buttons = BTN_SOUTH, BTN_SOUTH\n",
            "contains duplicates",
        ),
        ("[mapping]\nmove_x_axis = ABS_Z\nmove_y_axis = ABS_Z\n", "must be different"),
        (
            "[mapping]\nright_click_button = BTN_TR\n",
            "Left and right click sources",
        ),
        (
            "[mapping]\nright_click_button = BTN_TR | ABS_RZ\n",
            "Left and right click sources",
        ),
        (
            "[mapping]\nright_click_button = BTN_TR2 |\n",
            "expected one or more",
        ),
        (
            "[mapping]\nright_click_button = BTN_TR2 | BTN_TR2\n",
            "duplicate sources",
        ),
        (
            "[mapping]\nright_click_button = REL_X\n",
            "expected BTN_.*ABS_",
        ),
        (
            "[mapping]\nleft_click_button = ABS_X\n",
            "Click axes cannot also be pointer movement axes",
        ),
        (
            (
                "[mapping]\nright_click_button = ABS_RZ\n"
                "[keyboard]\naxis_map = ABS_RZ+:KEY_ENTER\n"
            ),
            "Click axes cannot also be keyboard/mouse-mapped axes",
        ),
        (
            "[mapping]\nleft_click_button = BTN_EAST\n",
            "cannot also be activation",
        ),
        ("[keyboard]\nbutton_map = BTN_SELECT\n", "SOURCE:TARGET"),
        ("[keyboard]\nbutton_map = KEY_A:KEY_ENTER\n", "expected a BTN_"),
        ("[keyboard]\nbutton_map = BTN_SELECT:BTN_LEFT\n", "expected a KEY_"),
        ("[keyboard]\nbutton_map = BTN_SELECT:KEY_NOPE\n", "unknown evdev"),
        ("[keyboard]\naxis_map = ABS_HAT0Y:KEY_UP\n", "must end in"),
        ("[keyboard]\naxis_map = KEY_UP+:KEY_UP\n", "expected an ABS_"),
        ("[keyboard]\naxis_map = ABS_HAT0Y+:BTN_LEFT\n", "expected a KEY_"),
        ("[mouse]\naxis_map = ABS_HAT0Y:REL_WHEEL+\n", "must end in"),
        (
            "[mouse]\naxis_map = ABS_HAT0Y-:REL_WHEEL\n",
            "target must end in",
        ),
        (
            "[mouse]\naxis_map = ABS_HAT0Y-:KEY_UP+\n",
            "expected a REL_",
        ),
        (
            "[mouse]\naxis_map = ABS_HAT0Y-:REL_NOPE+\n",
            "unknown evdev",
        ),
        (
            "[keyboard]\nbutton_map = BTN_SELECT:KEY_ENTER, BTN_SELECT:KEY_ESC\n",
            "duplicate source buttons",
        ),
        (
            "[keyboard]\naxis_map = ABS_HAT0Y-:KEY_UP, ABS_HAT0Y-:KEY_DOWN\n",
            "duplicate axis directions",
        ),
        (
            (
                "[keyboard]\naxis_map = ABS_HAT0Y-:KEY_UP\n"
                "[mouse]\naxis_map = ABS_HAT0Y-:REL_WHEEL+\n"
            ),
            "duplicate axis directions",
        ),
        (
            (
                "[keyboard]\nbutton_map = BTN_SELECT:KEY_ENTER\n"
                "axis_map = ABS_HAT0Y-:KEY_ENTER\n"
            ),
            "duplicate target keys",
        ),
        (
            "[keyboard]\nbutton_map = BTN_TL:KEY_ENTER\n",
            "activation or click buttons",
        ),
        (
            "[keyboard]\nbutton_map = BTN_TR:KEY_ENTER\n",
            "activation or click buttons",
        ),
        (
            "[keyboard]\naxis_map = ABS_X-:KEY_VOLUMEUP\n",
            "pointer movement axes",
        ),
        (
            "[mouse]\naxis_map = ABS_X-:REL_WHEEL+\n",
            "pointer movement axes",
        ),
        ("[device]\npath =\n", "device.path"),
        (
            "[device]\ngrab_in_mouse_mode = perhaps\n",
            "Invalid boolean device setting",
        ),
        ("[output]\ndevice_name =\n", "device_name"),
    ],
)
def test_invalid_mappings_and_sections(tmp_path, content, message):
    with pytest.raises(pm.ConfigError, match=message):
        pm.load_config(write_config(tmp_path, content))


@pytest.mark.parametrize(
    "setting, value",
    [
        ("deadzone", "-0.1"),
        ("deadzone", "1"),
        ("deadzone", "nan"),
        ("deadzone", "not-a-number"),
        ("speed", "0"),
        ("speed", "inf"),
        ("max_speed", "0"),
        ("max_speed", "899"),
        ("max_speed", "nan"),
        ("response_curve", "0"),
        ("response_curve", "-1"),
        ("response_curve", "inf"),
        ("acceleration_time", "0"),
        ("acceleration_time", "-1"),
        ("acceleration_time", "nan"),
        ("direction_reset_angle", "0"),
        ("direction_reset_angle", "181"),
        ("direction_reset_angle", "inf"),
        ("updates_per_second", "0"),
        ("updates_per_second", "1001"),
        ("updates_per_second", "nan"),
        ("invert_x", "perhaps"),
        ("invert_y", "perhaps"),
    ],
)
def test_invalid_movement_values(tmp_path, setting, value):
    with pytest.raises(pm.ConfigError):
        pm.load_config(write_config(tmp_path, f"[movement]\n{setting} = {value}\n"))


@pytest.mark.parametrize(
    "setting, value",
    [
        ("axis_threshold", "0"),
        ("axis_threshold", "-0.1"),
        ("axis_threshold", "1.1"),
        ("axis_threshold", "nan"),
        ("axis_threshold", "not-a-number"),
        ("axis_repeat_delay", "-0.1"),
        ("axis_repeat_delay", "inf"),
        ("axis_repeat_delay", "nan"),
        ("axis_repeat_interval", "0"),
        ("axis_repeat_interval", "-1"),
        ("axis_repeat_interval", "inf"),
        ("axis_repeat_interval", "nan"),
    ],
)
def test_invalid_keyboard_values(tmp_path, setting, value):
    with pytest.raises(pm.ConfigError):
        pm.load_config(write_config(tmp_path, f"[keyboard]\n{setting} = {value}\n"))


@pytest.mark.parametrize(
    "setting, value",
    [
        ("deadzone", "-0.1"),
        ("deadzone", "1"),
        ("deadzone", "nan"),
        ("deadzone", "not-a-number"),
        ("speed", "0"),
        ("speed", "-1"),
        ("speed", "nan"),
        ("speed", "inf"),
        ("speed", "not-a-number"),
        ("max_speed", "0"),
        ("max_speed", "11"),
        ("max_speed", "nan"),
        ("max_speed", "inf"),
        ("max_speed", "not-a-number"),
        ("acceleration_time", "0"),
        ("acceleration_time", "-1"),
        ("acceleration_time", "nan"),
        ("acceleration_time", "inf"),
        ("acceleration_time", "not-a-number"),
        ("response_curve", "0"),
        ("response_curve", "-1"),
        ("response_curve", "nan"),
        ("response_curve", "inf"),
        ("response_curve", "not-a-number"),
    ],
)
def test_invalid_mouse_values(tmp_path, setting, value):
    with pytest.raises(pm.ConfigError):
        pm.load_config(write_config(tmp_path, f"[mouse]\n{setting} = {value}\n"))


def test_check_config_and_missing_file(tmp_path, capsys, caplog):
    path = write_config(tmp_path, "")

    assert cli.main(["--check-config", "--config", str(path)]) == 0
    assert "Configuration OK" in capsys.readouterr().out
    caplog.clear()
    assert cli.main(["--check-config", "--config", str(tmp_path / "none")]) == 2
    assert "Cannot read configuration" in caplog.text


def test_cli_device_overrides_config(tmp_path, monkeypatch):
    path = write_config(tmp_path, "")
    captured = []
    monkeypatch.setattr(
        cli,
        "run_daemon",
        lambda config, _stop: captured.append(config.device_path),
    )

    result = cli.main(["--config", str(path), "--device", "/dev/input/event42"])

    assert result == 0
    assert captured == ["/dev/input/event42"]
