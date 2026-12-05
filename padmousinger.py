#!/usr/bin/env python3
"""Turn a gamepad chord into a Linux virtual mouse and keyboard.

The source gamepad is read with evdev. Mouse and keyboard events are emitted
through uinput, so they work at the kernel input layer under X11, Wayland, and
login screens.
"""

from __future__ import annotations

import argparse
import configparser
import dataclasses
import errno
import logging
import math
import os
import re
import selectors
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Mapping, Optional, Sequence, TextIO

try:
    import evdev
    from evdev import UInput, ecodes
except ImportError:  # pragma: no cover - exercised on systems without evdev
    evdev = None
    UInput = None
    ecodes = None


PROGRAM = "padmousinger"
DEFAULT_CONFIG_PATH = "/etc/padmousinger/padmousinger.ini"
DEVICE_RETRY_SECONDS = 2.0
# Linux UINPUT_MAX_NAME_SIZE is 80 including the terminating NUL byte.
MAX_OUTPUT_NAME_BYTES = 79
# Prevent a delayed update after sleep or heavy scheduling from causing a jump.
MAX_MOTION_INTERVAL = 0.1
MOUSE_FULL_TILT_THRESHOLD = 0.95

DEFAULTS = {
    "device": {"path": "auto", "grab_in_mouse_mode": "true"},
    "mapping": {
        "activation_mode": "hold",
        "activation_buttons": (
            "BTN_THUMBR, BTN_WEST, BTN_SOUTH, BTN_NORTH, BTN_EAST"
        ),
        "move_x_axis": "ABS_RX",
        "move_y_axis": "ABS_RY",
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
        "button_map": "",
        "axis_map": "",
        "axis_threshold": "0.5",
        "axis_repeat_delay": "0.4",
        "axis_repeat_interval": "0.15",
    },
    "mouse": {
        "axis_map": "",
        "deadzone": "0.15",
        "speed": "12",
        "max_speed": "60",
        "acceleration_time": "2.0",
        "response_curve": "1.0",
    },
    "output": {"device_name": "padmousinger-virtual-mouse"},
}

LOG = logging.getLogger(PROGRAM)


class ConfigError(ValueError):
    """The configuration is missing or invalid."""


class DeviceError(RuntimeError):
    """A gamepad cannot be used."""


class DeviceNotFound(DeviceError):
    """No suitable gamepad is currently connected."""


class DeviceDisconnected(DeviceError):
    """The selected gamepad disconnected while in use."""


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


@dataclasses.dataclass(frozen=True)
class AxisRange:
    minimum: int
    maximum: int

    def normalize(self, raw_value: int) -> float:
        if self.maximum <= self.minimum:
            raise DeviceError("Gamepad axis has an invalid range")
        # Signed gamepad sticks report mechanical center as zero even when
        # their integer range is asymmetric (for example -32768..32767).
        # Using the arithmetic midpoint there would create slow drift when the
        # configured deadzone is zero.
        if self.minimum < 0 < self.maximum:
            center = 0.0
        else:
            center = (self.minimum + self.maximum) / 2.0
        # An odd-sized integer range has two raw values around its midpoint.
        # Treat both as neutral (for example 127 and 128 for a 0..255 stick).
        if raw_value in (math.floor(center), math.ceil(center)):
            return 0.0
        if raw_value >= center:
            denominator = self.maximum - center
        else:
            denominator = center - self.minimum
        if denominator == 0:
            return 0.0
        return max(-1.0, min(1.0, (raw_value - center) / denominator))


def _require_evdev() -> None:
    if evdev is None:
        raise ConfigError(
            "python-evdev is not installed; install python3-evdev or the "
            "Python package listed in requirements.txt"
        )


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


class MouseState:
    """Pure gamepad-to-mouse/keyboard state machine, independent of devices."""

    def __init__(
        self,
        config: Config,
        axis_ranges: Optional[Mapping[int, AxisRange]] = None,
        initial_axis_values: Optional[Mapping[int, int]] = None,
    ) -> None:
        self.config = config
        self._held_activation: set[int] = set()
        self._toggle_active = False
        self._toggle_armed = True
        self._held_mouse: set[int] = set()
        self._held_keyboard: set[int] = set()
        self._pressed_click_sources: set[ClickSource] = set()
        self._click_targets: dict[ClickSource, int] = {}
        self._click_source_groups: dict[int, frozenset[ClickSource]] = {}
        for sources, target in (
            (config.left_click_sources, ecodes.BTN_LEFT),
            (config.right_click_sources, ecodes.BTN_RIGHT),
        ):
            self._click_source_groups[target] = frozenset(sources)
            for source in sources:
                self._click_targets[source] = target
        self._button_keys = {
            mapping.source: mapping.target for mapping in config.button_mappings
        }
        self._axis_mappings: dict[
            int, dict[int, AxisKeyMapping | AxisRelativeMapping]
        ] = {}
        for mapping in config.axis_mappings + config.relative_mappings:
            self._axis_mappings.setdefault(mapping.axis, {})[
                mapping.direction
            ] = mapping
        configured_axes = {config.move_x_axis, config.move_y_axis}.union(
            self._axis_mappings
        )
        self._axes = dict.fromkeys(configured_axes, 0.0)
        self._axis_ranges = dict(axis_ranges or {})
        for axis in self._axes:
            self._axis_ranges.setdefault(axis, AxisRange(-32768, 32767))
        self._axis_key_directions: dict[int, int] = {}
        self._axis_relative_directions: dict[int, int] = {}
        self._axis_repeat_elapsed: dict[int, float] = {}
        self._axis_repeat_next: dict[int, float] = {}
        self._axis_relative_remainder: dict[int, float] = {}
        self._axis_full_tilt_elapsed: dict[int, float] = {}
        self._remainder_x = 0.0
        self._remainder_y = 0.0
        self._motion_duration = 0.0
        self._motion_direction: Optional[tuple[float, float]] = None
        self._direction_reset_cosine = math.cos(
            math.radians(config.direction_reset_angle)
        )
        for axis, raw_value in (initial_axis_values or {}).items():
            source = ClickSource(ecodes.EV_ABS, axis)
            if source in self._click_targets and raw_value > 0:
                self._pressed_click_sources.add(source)
            if axis in self._axes:
                self._axes[axis] = self._axis_ranges[axis].normalize(raw_value)

    @property
    def active(self) -> bool:
        if self.config.activation_mode == "toggle":
            return self._toggle_active
        return all(
            button in self._held_activation
            for button in self.config.activation_buttons
        )

    @property
    def held_mouse_buttons(self) -> frozenset[int]:
        return frozenset(self._held_mouse)

    @property
    def held_keyboard_keys(self) -> frozenset[int]:
        return frozenset(self._held_keyboard)

    def _write_button(self, output: UInput, mouse_button: int, value: int) -> None:
        output.write(ecodes.EV_KEY, mouse_button, value)

    def _update_click_source(
        self, source: ClickSource, pressed: bool, output: UInput
    ) -> None:
        mouse_button = self._click_targets[source]
        sources = self._click_source_groups[mouse_button]
        was_pressed = bool(sources.intersection(self._pressed_click_sources))
        if pressed:
            self._pressed_click_sources.add(source)
        else:
            self._pressed_click_sources.discard(source)
        is_pressed = bool(sources.intersection(self._pressed_click_sources))
        if was_pressed == is_pressed:
            return

        if is_pressed:
            if self.active and mouse_button not in self._held_mouse:
                self._held_mouse.add(mouse_button)
                self._write_button(output, mouse_button, 1)
                output.syn()
        elif mouse_button in self._held_mouse:
            self._held_mouse.remove(mouse_button)
            self._write_button(output, mouse_button, 0)
            output.syn()

    def _release_mouse_buttons(self, output: UInput) -> None:
        if not self._held_mouse:
            return
        for mouse_button in sorted(self._held_mouse):
            self._write_button(output, mouse_button, 0)
        self._held_mouse.clear()
        output.syn()

    def _release_keyboard_keys(self, output: UInput) -> None:
        had_held_keys = bool(self._held_keyboard)
        for key in sorted(self._held_keyboard):
            output.write(ecodes.EV_KEY, key, 0)
        self._held_keyboard.clear()
        self._axis_key_directions.clear()
        self._axis_relative_directions.clear()
        self._axis_repeat_elapsed.clear()
        self._axis_repeat_next.clear()
        self._axis_relative_remainder.clear()
        self._axis_full_tilt_elapsed.clear()
        if had_held_keys:
            output.syn()

    def _reset_key_repeat(self, axis: int) -> None:
        self._axis_repeat_elapsed.pop(axis, None)
        self._axis_repeat_next.pop(axis, None)

    def _reset_relative_axis(self, axis: int) -> None:
        self._axis_relative_remainder.pop(axis, None)
        self._axis_full_tilt_elapsed.pop(axis, None)

    def _update_axis_mapping_kind(
        self, axis: int, output: UInput, relative: bool
    ) -> None:
        mappings = {
            direction: mapping
            for direction, mapping in self._axis_mappings[axis].items()
            if isinstance(mapping, AxisRelativeMapping) == relative
        }
        if not mappings:
            return
        directions = (
            self._axis_relative_directions if relative else self._axis_key_directions
        )
        value = self._axes[axis]
        if relative:
            if abs(value) <= self.config.mouse_deadzone:
                direction = 0
            else:
                direction = -1 if value < 0 else 1
        elif value <= -self.config.axis_threshold:
            direction = -1
        elif value >= self.config.axis_threshold:
            direction = 1
        else:
            direction = 0
        if direction not in mappings:
            direction = 0

        previous = directions.get(axis, 0)
        if (
            relative
            and previous
            and abs(value) < MOUSE_FULL_TILT_THRESHOLD
        ):
            # Reset immediately, even if the stick returns to full tilt before
            # the next scheduled update; only continuous full tilt accelerates.
            self._axis_full_tilt_elapsed[axis] = 0.0
        if previous == direction:
            return

        changed = False
        if previous:
            if not relative:
                previous_mapping = mappings[previous]
                output.write(ecodes.EV_KEY, previous_mapping.target, 0)
                self._held_keyboard.remove(previous_mapping.target)
            directions.pop(axis, None)
            if relative:
                self._reset_relative_axis(axis)
            else:
                self._reset_key_repeat(axis)
            changed = True

        if direction:
            mapping = mappings[direction]
            directions[axis] = direction
            if relative:
                output.write(ecodes.EV_REL, mapping.target, mapping.value)
                self._axis_relative_remainder[axis] = 0.0
                self._axis_full_tilt_elapsed[axis] = 0.0
            else:
                output.write(ecodes.EV_KEY, mapping.target, 1)
                self._held_keyboard.add(mapping.target)
                self._axis_repeat_elapsed[axis] = 0.0
                self._axis_repeat_next[axis] = self.config.axis_repeat_delay
            changed = True

        if changed:
            output.syn()

    def _update_axis_mapping(self, axis: int, output: UInput) -> None:
        if not self.active:
            return
        self._update_axis_mapping_kind(axis, output, relative=False)
        self._update_axis_mapping_kind(axis, output, relative=True)

    def _sync_axis_mappings(self, output: UInput) -> None:
        for axis in sorted(self._axis_mappings):
            self._update_axis_mapping(axis, output)

    def _repeat_axis_mappings(self, output: UInput, elapsed: float) -> None:
        repeated = False
        for axis, direction in sorted(self._axis_key_directions.items()):
            mapping = self._axis_mappings[axis][direction]
            total = self._axis_repeat_elapsed[axis] + elapsed
            self._axis_repeat_elapsed[axis] = total
            if total < self._axis_repeat_next[axis]:
                continue
            # libinput discards EV_KEY value=2 (kernel auto-repeat).
            # Release/press pairs work through Wayland and X11 input stacks.
            output.write(ecodes.EV_KEY, mapping.target, 0)
            output.write(ecodes.EV_KEY, mapping.target, 1)
            # Schedule from the current time instead of emitting a catch-up
            # burst after sleep or a delayed update.
            self._axis_repeat_next[axis] = (
                total + self.config.axis_repeat_interval
            )
            repeated = True

        for axis, direction in sorted(self._axis_relative_directions.items()):
            mapping = self._axis_mappings[axis][direction]
            value = abs(self._axes[axis])
            tilt = (value - self.config.mouse_deadzone) / (
                1.0 - self.config.mouse_deadzone
            )
            tilt = max(0.0, min(1.0, tilt))
            if tilt == 0.0:
                self._axis_relative_remainder[axis] = 0.0
                self._axis_full_tilt_elapsed[axis] = 0.0
                continue

            boost = 1.0
            if value >= MOUSE_FULL_TILT_THRESHOLD:
                full_tilt_elapsed = min(
                    self.config.mouse_acceleration_time,
                    self._axis_full_tilt_elapsed.get(axis, 0.0) + elapsed,
                )
                self._axis_full_tilt_elapsed[axis] = full_tilt_elapsed
                progress = full_tilt_elapsed / self.config.mouse_acceleration_time
                ramp = progress * progress * (3.0 - 2.0 * progress)
                boost += (
                    self.config.mouse_max_speed / self.config.mouse_speed - 1.0
                ) * ramp
            else:
                self._axis_full_tilt_elapsed[axis] = 0.0

            rate = self.config.mouse_speed * (
                tilt**self.config.mouse_response_curve
            ) * boost
            remainder = self._axis_relative_remainder[axis] + elapsed * rate
            steps = math.trunc(remainder)
            self._axis_relative_remainder[axis] = remainder - steps
            if not steps:
                continue
            output.write(ecodes.EV_REL, mapping.target, mapping.value * steps)
            repeated = True
        if repeated:
            output.syn()

    def _reset_motion(self) -> None:
        self._remainder_x = 0.0
        self._remainder_y = 0.0
        self._motion_duration = 0.0
        self._motion_direction = None

    def _deactivate(self, output: UInput) -> None:
        self._release_mouse_buttons(output)
        self._release_keyboard_keys(output)
        self._reset_motion()

    def _finish_activation_transition(
        self, output: UInput, was_active: bool
    ) -> None:
        if was_active == self.active:
            return
        if self.active:
            self._reset_motion()
            self._sync_axis_mappings(output)
        else:
            self._deactivate(output)

    def shutdown(self, output: UInput) -> None:
        """Release output buttons and forget all source state."""
        self._deactivate(output)
        self._held_activation.clear()
        self._pressed_click_sources.clear()
        self._toggle_active = False
        self._toggle_armed = True
        self._axes = dict.fromkeys(self._axes, 0.0)

    def handle_event(self, event: object, output: UInput) -> None:
        event_type = getattr(event, "type", None)
        code = getattr(event, "code", None)
        value = getattr(event, "value", None)

        if event_type == ecodes.EV_ABS:
            source = ClickSource(ecodes.EV_ABS, code)
            if source in self._click_targets:
                self._update_click_source(source, value > 0, output)
            elif code in self._axes:
                self._axes[code] = self._axis_ranges[code].normalize(value)
                if code in self._axis_mappings:
                    self._update_axis_mapping(code, output)
            return
        if event_type != ecodes.EV_KEY:
            return

        if code in self.config.activation_buttons:
            was_active = self.active
            if value == 0:
                self._held_activation.discard(code)
            elif value == 1:
                self._held_activation.add(code)
            else:
                # Ignore Linux key-repeat events (value 2).
                return
            if self.config.activation_mode == "toggle":
                if not self._held_activation:
                    # A new toggle chord starts only after every button was
                    # released, preventing finger adjustments from retriggering.
                    self._toggle_armed = True
                elif self._toggle_armed and all(
                    button in self._held_activation
                    for button in self.config.activation_buttons
                ):
                    self._toggle_active = not self._toggle_active
                    self._toggle_armed = False
            self._finish_activation_transition(output, was_active)
            return

        source = ClickSource(ecodes.EV_KEY, code)
        if source in self._click_targets:
            if value not in (0, 1):
                return
            self._update_click_source(source, value == 1, output)
            return

        keyboard_key = self._button_keys.get(code)
        if keyboard_key is None or value not in (0, 1):
            return
        if value == 1 and self.active:
            if keyboard_key not in self._held_keyboard:
                self._held_keyboard.add(keyboard_key)
                output.write(ecodes.EV_KEY, keyboard_key, 1)
                output.syn()
        elif value == 0 and keyboard_key in self._held_keyboard:
            self._held_keyboard.remove(keyboard_key)
            output.write(ecodes.EV_KEY, keyboard_key, 0)
            output.syn()

    @staticmethod
    def _axis_steps(velocity: float, remainder: float) -> tuple[int, float]:
        if velocity == 0:
            return 0, 0.0
        if velocity * remainder < 0:
            remainder = 0.0
        remainder += velocity
        steps = math.trunc(remainder)
        return steps, remainder - steps

    def tick(
        self, output: UInput, elapsed_seconds: Optional[float] = None
    ) -> None:
        """Emit keyboard repeats, analog relative events, and pointer movement."""
        if elapsed_seconds is None:
            elapsed = self.config.tick_interval
        elif not math.isfinite(elapsed_seconds) or elapsed_seconds <= 0:
            elapsed = 0.0
        else:
            interval_cap = max(MAX_MOTION_INTERVAL, self.config.tick_interval)
            elapsed = min(elapsed_seconds, interval_cap)

        if not self.active:
            self._reset_motion()
            return

        self._repeat_axis_mappings(output, elapsed)

        x = self._axes[self.config.move_x_axis]
        y = self._axes[self.config.move_y_axis]
        if self.config.invert_x:
            x = -x
        if self.config.invert_y:
            y = -y

        magnitude = math.hypot(x, y)
        if magnitude == 0 or magnitude <= self.config.deadzone:
            self._reset_motion()
            return

        tilt = min(
            1.0,
            (magnitude - self.config.deadzone) / (1.0 - self.config.deadzone),
        )
        direction = (x / magnitude, y / magnitude)
        if self._motion_direction is None:
            self._motion_direction = direction
        else:
            dot = max(
                -1.0,
                min(
                    1.0,
                    direction[0] * self._motion_direction[0]
                    + direction[1] * self._motion_direction[1],
                ),
            )
            direction_changed = dot < self._direction_reset_cosine
            if self.config.direction_reset_angle >= 180 and dot <= -1.0:
                direction_changed = True
            if direction_changed:
                # A deliberate turn starts a new precision/acceleration phase.
                self._reset_motion()
                self._motion_direction = direction

        self._motion_duration = min(
            self.config.acceleration_time,
            self._motion_duration + elapsed,
        )
        progress = self._motion_duration / self.config.acceleration_time
        # Smoothstep avoids a sudden speed change at either end of the ramp.
        ramp = progress * progress * (3.0 - 2.0 * progress)
        boost = 1.0 + (self.config.max_speed / self.config.speed - 1.0) * ramp
        distance = (
            self.config.speed
            * tilt**self.config.response_curve
            * boost
            * elapsed
        )
        velocity_x = direction[0] * distance
        velocity_y = direction[1] * distance
        dx, self._remainder_x = self._axis_steps(velocity_x, self._remainder_x)
        dy, self._remainder_y = self._axis_steps(velocity_y, self._remainder_y)

        if dx:
            output.write(ecodes.EV_REL, ecodes.REL_X, dx)
        if dy:
            output.write(ecodes.EV_REL, ecodes.REL_Y, dy)
        if dx or dy:
            output.syn()


def _capability_codes(capabilities: Mapping[int, Sequence[object]], kind: int) -> set[int]:
    codes: set[int] = set()
    for item in capabilities.get(kind, []):
        if isinstance(item, (tuple, list)):
            codes.add(item[0])
        else:
            codes.add(item)
    return codes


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


def _axis_state(device: object, config: Config) -> tuple[dict[int, AxisRange], dict[int, int]]:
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Use a configurable gamepad chord to control a virtual mouse "
            "and keyboard with analog sticks and buttons."
        )
    )
    parser.add_argument(
        "--config",
        default=os.environ.get("PADMOUSINGER_CONFIG", DEFAULT_CONFIG_PATH),
        help=f"INI configuration path (default: {DEFAULT_CONFIG_PATH})",
    )
    parser.add_argument(
        "--device",
        help="override device.path with an evdev path, or 'auto'",
    )
    parser.add_argument(
        "--list-devices", action="store_true", help="list input devices and exit"
    )
    parser.add_argument(
        "--check-config",
        action="store_true",
        help="validate configuration and gamepad mapping names, then exit",
    )
    parser.add_argument("--verbose", action="store_true", help="enable debug logs")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )
    try:
        if args.list_devices:
            list_devices()
            return 0
        config = load_config(args.config)
        if args.device:
            config = dataclasses.replace(config, device_path=args.device)
        if args.check_config:
            print(
                f"Configuration OK: {config.activation_mode} mode, "
                f"{len(config.activation_buttons)} activation buttons, "
                f"output {config.output_name!r}"
            )
            return 0

        stop = threading.Event()

        def request_stop(signum: int, _frame: object) -> None:
            LOG.info("Received signal %s; shutting down", signum)
            stop.set()

        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)
        run_daemon(config, stop)
        return 0
    except ConfigError as exc:
        LOG.error("%s", exc)
        return 2
    except PermissionError as exc:
        LOG.error(
            "Permission denied: %s; run as root or configure input/uinput access",
            exc,
        )
        return 1
    except (DeviceError, OSError) as exc:
        LOG.error("%s", exc)
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
