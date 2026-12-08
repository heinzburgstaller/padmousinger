"""Configuration models, INI parsing, and validation."""

from __future__ import annotations

import configparser
import dataclasses
import math
import os
import re
from pathlib import Path

from .errors import ConfigError
from .utils import _require_evdev, ecodes


# Linux UINPUT_MAX_NAME_SIZE is 80 including the terminating NUL byte.
MAX_OUTPUT_NAME_BYTES = 79

DEFAULTS = {
    "device": {"path": "auto", "grab_in_mouse_mode": "true"},
    "mapping": {
        "activation_mode": "toggle",
        "activation_buttons": "BTN_THUMBL, BTN_THUMBR, BTN_TL",
        "move_x_axis": "ABS_X",
        "move_y_axis": "ABS_Y",
        "left_click_button": "BTN_TR",
        "right_click_button": "BTN_TR2 | ABS_RZ",
    },
    "movement": {
        "deadzone": "0.15",
        "speed": "900",
        "max_speed": "1800",
        "response_curve": "1.5",
        "acceleration_time": "1.2",
        "direction_reset_angle": "60",
        "updates_per_second": "100",
        "invert_x": "false",
        "invert_y": "false",
    },
    "keyboard": {
        "button_map": (
            "BTN_SOUTH:KEY_ENTER, BTN_EAST:KEY_ESC, "
            "BTN_NORTH:KEY_TAB, BTN_WEST:KEY_SPACE, "
            "BTN_START:KEY_ONSCREEN_KEYBOARD, "
            "BTN_SELECT:KEY_LEFTSHIFT, "
            "BTN_MODE:SUPER_L"
        ),
        "axis_map": (
            "ABS_HAT0Y-:KEY_UP, ABS_HAT0Y+:KEY_DOWN, "
            "ABS_HAT0X-:KEY_LEFT, ABS_HAT0X+:KEY_RIGHT, "
            "ABS_RX-:KEY_VOLUMEDOWN, ABS_RX+:KEY_VOLUMEUP"
        ),
        "axis_threshold": "0.5",
        "axis_repeat_delay": "0.4",
        "axis_repeat_interval": "0.15",
    },
    "mouse": {
        "axis_map": "ABS_RY-:REL_WHEEL+, ABS_RY+:REL_WHEEL-",
        "deadzone": "0.15",
        "speed": "12",
        "max_speed": "60",
        "acceleration_time": "2.0",
        "response_curve": "1.0",
    },
    "output": {"device_name": "padmousinger-virtual-mouse"},
}


@dataclasses.dataclass(frozen=True)
class ClickSource:
    event_type: int
    code: int


@dataclasses.dataclass(frozen=True)
class ButtonKeyMapping:
    source: int
    target: int


@dataclasses.dataclass(frozen=True)
class AxisKeyMapping:
    axis: int
    direction: int
    target: int


@dataclasses.dataclass(frozen=True)
class AxisRelativeMapping:
    axis: int
    direction: int
    target: int
    value: int


@dataclasses.dataclass(frozen=True)
class Config:
    device_path: str
    grab_in_mouse_mode: bool
    activation_mode: str
    activation_buttons: tuple[int, ...]
    move_x_axis: int
    move_y_axis: int
    left_click_sources: tuple[ClickSource, ...]
    right_click_sources: tuple[ClickSource, ...]
    deadzone: float
    speed: float
    max_speed: float
    response_curve: float
    acceleration_time: float
    direction_reset_angle: float
    updates_per_second: float
    invert_x: bool
    invert_y: bool
    button_mappings: tuple[ButtonKeyMapping, ...]
    axis_mappings: tuple[AxisKeyMapping, ...]
    relative_mappings: tuple[AxisRelativeMapping, ...]
    mouse_deadzone: float
    mouse_speed: float
    mouse_max_speed: float
    mouse_acceleration_time: float
    mouse_response_curve: float
    axis_threshold: float
    axis_repeat_delay: float
    axis_repeat_interval: float
    output_name: str

    @property
    def tick_interval(self) -> float:
        return 1.0 / self.updates_per_second


def _event_code(name: str, prefix: str, setting: str) -> int:
    _require_evdev()
    normalized = name.strip().upper()
    if not normalized.startswith(prefix):
        article = "an" if prefix.startswith("A") else "a"
        raise ConfigError(
            f"{setting}: expected {article} {prefix}* name, got {name!r}"
        )
    code = getattr(ecodes, normalized, None)
    if not isinstance(code, int):
        raise ConfigError(f"{setting}: unknown evdev event name {name!r}")
    return code


def _split_button_names(value: str) -> list[str]:
    names = [item.strip() for item in value.split(",") if item.strip()]
    if not names:
        raise ConfigError("mapping.activation_buttons must not be empty")
    return names


def _parse_click_sources(value: str, setting: str) -> tuple[ClickSource, ...]:
    _require_evdev()
    names = [item.strip() for item in value.split("|")]
    if not names or any(not name for name in names):
        raise ConfigError(
            f"{setting}: expected one or more BTN_* or ABS_* names separated by '|'"
        )

    sources = []
    for name in names:
        normalized = name.upper()
        if normalized.startswith("BTN_"):
            event_type = ecodes.EV_KEY
            prefix = "BTN_"
        elif normalized.startswith("ABS_"):
            event_type = ecodes.EV_ABS
            prefix = "ABS_"
        else:
            raise ConfigError(
                f"{setting}: expected BTN_* or ABS_* source names separated by "
                f"'|', got {name!r}"
            )
        sources.append(ClickSource(event_type, _event_code(name, prefix, setting)))

    if len(set(sources)) != len(sources):
        raise ConfigError(f"{setting} contains duplicate sources")
    return tuple(sources)


def _split_mapping_entries(value: str) -> list[str]:
    """Split comma- and newline-separated source:target mapping entries."""
    return [item.strip() for item in re.split(r"[,\n]", value) if item.strip()]


def _mapping_pair(entry: str, setting: str) -> tuple[str, str]:
    source, separator, target = entry.partition(":")
    if not separator or not source.strip() or not target.strip() or ":" in target:
        raise ConfigError(
            f"{setting}: expected SOURCE:TARGET mapping, got {entry!r}"
        )
    return source.strip(), target.strip()


def _key_event_code(name: str, setting: str) -> int:
    aliases = {
        "SUPER_L": "KEY_LEFTMETA",
        "KEY_SUPER_L": "KEY_LEFTMETA",
    }
    normalized = name.strip().upper()
    return _event_code(aliases.get(normalized, normalized), "KEY_", setting)


def _parse_button_mappings(value: str) -> tuple[ButtonKeyMapping, ...]:
    mappings = []
    for entry in _split_mapping_entries(value):
        source, target = _mapping_pair(entry, "keyboard.button_map")
        mappings.append(
            ButtonKeyMapping(
                _event_code(source, "BTN_", "keyboard.button_map"),
                _key_event_code(target, "keyboard.button_map"),
            )
        )
    return tuple(mappings)


def _parse_axis_source(source: str, setting: str) -> tuple[int, int]:
    if len(source) < 2 or source[-1] not in ("-", "+"):
        raise ConfigError(
            f"{setting}: source must end in '-' or '+' to select "
            f"an axis direction, got {source!r}"
        )
    direction = -1 if source[-1] == "-" else 1
    axis_name = source[:-1].strip()
    if not axis_name:
        raise ConfigError(f"{setting}: missing axis name in {source!r}")
    return _event_code(axis_name, "ABS_", setting), direction


def _parse_axis_mappings(value: str) -> tuple[AxisKeyMapping, ...]:
    mappings = []
    for entry in _split_mapping_entries(value):
        source, target = _mapping_pair(entry, "keyboard.axis_map")
        axis, direction = _parse_axis_source(source, "keyboard.axis_map")
        mappings.append(
            AxisKeyMapping(
                axis,
                direction,
                _key_event_code(target, "keyboard.axis_map"),
            )
        )
    return tuple(mappings)


def _parse_relative_mappings(value: str) -> tuple[AxisRelativeMapping, ...]:
    mappings = []
    for entry in _split_mapping_entries(value):
        source, target = _mapping_pair(entry, "mouse.axis_map")
        axis, direction = _parse_axis_source(source, "mouse.axis_map")
        if len(target) < 2 or target[-1] not in ("-", "+"):
            raise ConfigError(
                "mouse.axis_map: target must end in '-' or '+' to select "
                f"a relative-event direction, got {target!r}"
            )
        relative_value = -1 if target[-1] == "-" else 1
        target_name = target[:-1].strip()
        if not target_name:
            raise ConfigError(
                f"mouse.axis_map: missing relative-event name in {target!r}"
            )
        mappings.append(
            AxisRelativeMapping(
                axis,
                direction,
                _event_code(target_name, "REL_", "mouse.axis_map"),
                relative_value,
            )
        )
    return tuple(mappings)


def _validate_mappings(
    button_mappings: tuple[ButtonKeyMapping, ...],
    axis_mappings: tuple[AxisKeyMapping, ...],
    relative_mappings: tuple[AxisRelativeMapping, ...],
    activation: tuple[int, ...],
    click_sources: tuple[ClickSource, ...],
    movement_axes: tuple[int, int],
) -> None:
    button_sources = [mapping.source for mapping in button_mappings]
    if len(set(button_sources)) != len(button_sources):
        raise ConfigError("keyboard.button_map contains duplicate source buttons")
    click_buttons = {
        source.code for source in click_sources if source.event_type == ecodes.EV_KEY
    }
    reserved_buttons = set(activation).union(click_buttons)
    if reserved_buttons.intersection(button_sources):
        raise ConfigError(
            "Keyboard-mapped buttons cannot also be activation or click buttons"
        )

    all_axis_mappings = axis_mappings + relative_mappings
    axis_directions = [
        (mapping.axis, mapping.direction) for mapping in all_axis_mappings
    ]
    if len(set(axis_directions)) != len(axis_directions):
        raise ConfigError("Axis maps contain duplicate axis directions")
    mapped_axes = {mapping.axis for mapping in all_axis_mappings}
    if mapped_axes.intersection(movement_axes):
        raise ConfigError(
            "Keyboard/mouse-mapped axes cannot also be pointer movement axes"
        )

    click_axes = {
        source.code for source in click_sources if source.event_type == ecodes.EV_ABS
    }
    if click_axes.intersection(movement_axes):
        raise ConfigError("Click axes cannot also be pointer movement axes")
    if click_axes.intersection(mapped_axes):
        raise ConfigError("Click axes cannot also be keyboard/mouse-mapped axes")

    targets = [mapping.target for mapping in button_mappings + axis_mappings]
    if len(set(targets)) != len(targets):
        raise ConfigError("Keyboard mappings contain duplicate target keys")


def load_config(path: os.PathLike[str] | str) -> Config:
    """Load and validate an INI configuration file."""
    config_path = Path(path)
    parser = configparser.ConfigParser(
        interpolation=None, inline_comment_prefixes=("#", ";")
    )
    # Materialize defaults as real section values. In particular, passing a
    # string fallback to getboolean() can return that string unchanged when a
    # whole section is absent, making "false" accidentally truthy.
    parser.read_dict(DEFAULTS)
    try:
        with config_path.open(encoding="utf-8") as stream:
            parser.read_file(stream)
    except OSError as exc:
        raise ConfigError(f"Cannot read configuration {config_path}: {exc}") from exc
    except configparser.Error as exc:
        raise ConfigError(f"Invalid configuration {config_path}: {exc}") from exc

    allowed_options = {section: set(options) for section, options in DEFAULTS.items()}
    for section in parser.sections():
        if section not in allowed_options:
            raise ConfigError(f"Unknown configuration section [{section}]")
        for option in parser[section]:
            if option not in allowed_options[section]:
                raise ConfigError(
                    f"Unknown configuration option {section}.{option}"
                )

    def value(section: str, option: str) -> str:
        return parser.get(
            section, option, fallback=DEFAULTS[section][option]
        ).strip()

    activation_mode = value("mapping", "activation_mode").lower()
    if activation_mode not in ("hold", "toggle"):
        raise ConfigError("mapping.activation_mode must be 'hold' or 'toggle'")

    activation_names = _split_button_names(value("mapping", "activation_buttons"))
    activation = tuple(
        _event_code(name, "BTN_", "mapping.activation_buttons")
        for name in activation_names
    )
    if len(set(activation)) != len(activation):
        raise ConfigError("mapping.activation_buttons contains duplicates")

    move_x_axis = _event_code(
        value("mapping", "move_x_axis"), "ABS_", "mapping.move_x_axis"
    )
    move_y_axis = _event_code(
        value("mapping", "move_y_axis"), "ABS_", "mapping.move_y_axis"
    )
    if move_x_axis == move_y_axis:
        raise ConfigError("move_x_axis and move_y_axis must be different")

    left_click = _parse_click_sources(
        value("mapping", "left_click_button"), "mapping.left_click_button"
    )
    right_click = _parse_click_sources(
        value("mapping", "right_click_button"), "mapping.right_click_button"
    )
    if set(left_click).intersection(right_click):
        raise ConfigError("Left and right click sources must not overlap")
    click_buttons = {
        source.code
        for source in left_click + right_click
        if source.event_type == ecodes.EV_KEY
    }
    if set(activation).intersection(click_buttons):
        raise ConfigError("Click buttons cannot also be activation buttons")

    button_mappings = _parse_button_mappings(value("keyboard", "button_map"))
    axis_mappings = _parse_axis_mappings(value("keyboard", "axis_map"))
    relative_mappings = _parse_relative_mappings(value("mouse", "axis_map"))
    _validate_mappings(
        button_mappings,
        axis_mappings,
        relative_mappings,
        activation,
        left_click + right_click,
        (move_x_axis, move_y_axis),
    )

    try:
        deadzone = parser.getfloat(
            "movement", "deadzone", fallback=float(DEFAULTS["movement"]["deadzone"])
        )
        speed = parser.getfloat(
            "movement", "speed", fallback=float(DEFAULTS["movement"]["speed"])
        )
        max_speed = parser.getfloat(
            "movement",
            "max_speed",
            fallback=float(DEFAULTS["movement"]["max_speed"]),
        )
        response_curve = parser.getfloat(
            "movement",
            "response_curve",
            fallback=float(DEFAULTS["movement"]["response_curve"]),
        )
        acceleration_time = parser.getfloat(
            "movement",
            "acceleration_time",
            fallback=float(DEFAULTS["movement"]["acceleration_time"]),
        )
        direction_reset_angle = parser.getfloat(
            "movement",
            "direction_reset_angle",
            fallback=float(DEFAULTS["movement"]["direction_reset_angle"]),
        )
        updates = parser.getfloat(
            "movement",
            "updates_per_second",
            fallback=float(DEFAULTS["movement"]["updates_per_second"]),
        )
    except ValueError as exc:
        raise ConfigError(f"Invalid numeric movement setting: {exc}") from exc

    try:
        axis_threshold = parser.getfloat(
            "keyboard",
            "axis_threshold",
            fallback=float(DEFAULTS["keyboard"]["axis_threshold"]),
        )
        axis_repeat_delay = parser.getfloat(
            "keyboard",
            "axis_repeat_delay",
            fallback=float(DEFAULTS["keyboard"]["axis_repeat_delay"]),
        )
        axis_repeat_interval = parser.getfloat(
            "keyboard",
            "axis_repeat_interval",
            fallback=float(DEFAULTS["keyboard"]["axis_repeat_interval"]),
        )
    except ValueError as exc:
        raise ConfigError(f"Invalid numeric keyboard setting: {exc}") from exc

    try:
        mouse_deadzone = parser.getfloat(
            "mouse", "deadzone", fallback=float(DEFAULTS["mouse"]["deadzone"])
        )
        mouse_speed = parser.getfloat(
            "mouse", "speed", fallback=float(DEFAULTS["mouse"]["speed"])
        )
        mouse_max_speed = parser.getfloat(
            "mouse",
            "max_speed",
            fallback=float(DEFAULTS["mouse"]["max_speed"]),
        )
        mouse_acceleration_time = parser.getfloat(
            "mouse",
            "acceleration_time",
            fallback=float(DEFAULTS["mouse"]["acceleration_time"]),
        )
        mouse_response_curve = parser.getfloat(
            "mouse",
            "response_curve",
            fallback=float(DEFAULTS["mouse"]["response_curve"]),
        )
    except ValueError as exc:
        raise ConfigError(f"Invalid numeric mouse setting: {exc}") from exc

    if not math.isfinite(deadzone) or not 0.0 <= deadzone < 1.0:
        raise ConfigError("movement.deadzone must be at least 0 and less than 1")
    if not math.isfinite(speed) or speed <= 0:
        raise ConfigError("movement.speed must be a finite number greater than 0")
    if not math.isfinite(max_speed) or max_speed < speed:
        raise ConfigError("movement.max_speed must be finite and at least speed")
    if not math.isfinite(response_curve) or response_curve <= 0:
        raise ConfigError(
            "movement.response_curve must be a finite number greater than 0"
        )
    if not math.isfinite(acceleration_time) or acceleration_time <= 0:
        raise ConfigError(
            "movement.acceleration_time must be a finite number greater than 0"
        )
    if (
        not math.isfinite(direction_reset_angle)
        or not 0 < direction_reset_angle <= 180
    ):
        raise ConfigError(
            "movement.direction_reset_angle must be greater than 0 and at most 180"
        )
    if not math.isfinite(updates) or not 1 <= updates <= 1000:
        raise ConfigError(
            "movement.updates_per_second must be between 1 and 1000"
        )
    if not math.isfinite(axis_threshold) or not 0.0 < axis_threshold <= 1.0:
        raise ConfigError(
            "keyboard.axis_threshold must be greater than 0 and at most 1"
        )
    if not math.isfinite(axis_repeat_delay) or axis_repeat_delay < 0.0:
        raise ConfigError("keyboard.axis_repeat_delay must be finite and at least 0")
    if not math.isfinite(axis_repeat_interval) or axis_repeat_interval <= 0.0:
        raise ConfigError(
            "keyboard.axis_repeat_interval must be a finite number greater than 0"
        )
    if not math.isfinite(mouse_deadzone) or not 0.0 <= mouse_deadzone < 1.0:
        raise ConfigError("mouse.deadzone must be at least 0 and less than 1")
    if not math.isfinite(mouse_speed) or mouse_speed <= 0:
        raise ConfigError("mouse.speed must be a finite number greater than 0")
    if not math.isfinite(mouse_max_speed) or mouse_max_speed < mouse_speed:
        raise ConfigError("mouse.max_speed must be finite and at least speed")
    if not math.isfinite(mouse_acceleration_time) or mouse_acceleration_time <= 0:
        raise ConfigError(
            "mouse.acceleration_time must be a finite number greater than 0"
        )
    if not math.isfinite(mouse_response_curve) or mouse_response_curve <= 0:
        raise ConfigError(
            "mouse.response_curve must be a finite number greater than 0"
        )

    try:
        invert_x = parser.getboolean(
            "movement", "invert_x", fallback=DEFAULTS["movement"]["invert_x"]
        )
        invert_y = parser.getboolean(
            "movement", "invert_y", fallback=DEFAULTS["movement"]["invert_y"]
        )
    except ValueError as exc:
        raise ConfigError(f"Invalid boolean movement setting: {exc}") from exc

    device_path = value("device", "path")
    if not device_path:
        raise ConfigError("device.path must be 'auto' or a device path")
    try:
        grab_in_mouse_mode = parser.getboolean(
            "device",
            "grab_in_mouse_mode",
            fallback=DEFAULTS["device"]["grab_in_mouse_mode"],
        )
    except ValueError as exc:
        raise ConfigError(f"Invalid boolean device setting: {exc}") from exc
    output_name = value("output", "device_name")
    if not output_name:
        raise ConfigError("output.device_name must not be empty")
    if len(output_name.encode("utf-8")) > MAX_OUTPUT_NAME_BYTES:
        raise ConfigError(
            f"output.device_name must be at most {MAX_OUTPUT_NAME_BYTES} "
            "UTF-8 bytes"
        )

    return Config(
        device_path=device_path,
        grab_in_mouse_mode=grab_in_mouse_mode,
        activation_mode=activation_mode,
        activation_buttons=activation,
        move_x_axis=move_x_axis,
        move_y_axis=move_y_axis,
        left_click_sources=left_click,
        right_click_sources=right_click,
        deadzone=deadzone,
        speed=speed,
        max_speed=max_speed,
        response_curve=response_curve,
        acceleration_time=acceleration_time,
        direction_reset_angle=direction_reset_angle,
        updates_per_second=updates,
        invert_x=invert_x,
        invert_y=invert_y,
        button_mappings=button_mappings,
        axis_mappings=axis_mappings,
        relative_mappings=relative_mappings,
        mouse_deadzone=mouse_deadzone,
        mouse_speed=mouse_speed,
        mouse_max_speed=mouse_max_speed,
        mouse_acceleration_time=mouse_acceleration_time,
        mouse_response_curve=mouse_response_curve,
        axis_threshold=axis_threshold,
        axis_repeat_delay=axis_repeat_delay,
        axis_repeat_interval=axis_repeat_interval,
        output_name=output_name,
    )
