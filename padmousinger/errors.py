"""Exceptions raised by padmousinger."""


class ConfigError(ValueError):
    """The configuration is missing or invalid."""


class DeviceError(RuntimeError):
    """A gamepad cannot be used."""


class DeviceNotFound(DeviceError):
    """No suitable gamepad is currently connected."""


class DeviceDisconnected(DeviceError):
    """The selected gamepad disconnected while in use."""
