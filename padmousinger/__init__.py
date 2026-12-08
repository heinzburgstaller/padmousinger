"""Public interface for the padmousinger package."""

from .cli import DEFAULT_CONFIG_PATH, build_parser, main
from .config import (
    DEFAULTS,
    AxisKeyMapping,
    AxisRelativeMapping,
    ButtonKeyMapping,
    ClickSource,
    Config,
    load_config,
)
from .errors import ConfigError, DeviceDisconnected, DeviceError, DeviceNotFound
from .logic import AxisRange, MouseState
from .service import (
    create_output,
    input_device_paths,
    list_devices,
    open_gamepad,
    run_daemon,
    run_device,
    validate_gamepad,
    wait_for_gamepad,
)

__all__ = [
    "DEFAULTS",
    "DEFAULT_CONFIG_PATH",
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
    "run_daemon",
    "run_device",
    "validate_gamepad",
    "wait_for_gamepad",
]
