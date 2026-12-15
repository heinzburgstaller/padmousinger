"""Public interface for the padmousinger package."""

from .cli import DEFAULT_CONFIG_PATH, build_parser, main
from .config import (
    DEFAULTS,
    HOLD,
    TOGGLE,
    AxisKeyMapping,
    AxisRelativeMapping,
    ButtonKeyMapping,
    ClickSource,
    Config,
    load_config,
)
from .errors import ConfigError, DeviceDisconnected, DeviceError, DeviceNotFound
from .logic import DEFAULT_SIGNED_AXIS_RANGE, ActivationState, AxisRange, MouseState
from .service import (
    create_output,
    input_device_paths,
    list_devices,
    open_gamepad,
    open_gamepads,
    run_daemon,
    run_device,
    run_devices,
    validate_gamepad,
    wait_for_gamepad,
)

__all__ = [
    "DEFAULTS",
    "DEFAULT_CONFIG_PATH",
    "DEFAULT_SIGNED_AXIS_RANGE",
    "HOLD",
    "TOGGLE",
    "ActivationState",
    "AxisKeyMapping",
    "AxisRange",
    "AxisRelativeMapping",
    "ButtonKeyMapping",
    "ClickSource",
    "Config",
    "ConfigError",
    "DeviceDisconnected",
    "DeviceError",
    "DeviceNotFound",
    "MouseState",
    "build_parser",
    "create_output",
    "input_device_paths",
    "list_devices",
    "load_config",
    "main",
    "open_gamepad",
    "open_gamepads",
    "run_daemon",
    "run_device",
    "run_devices",
    "validate_gamepad",
    "wait_for_gamepad",
]
