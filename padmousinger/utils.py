"""Shared evdev imports and small runtime helpers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from .errors import ConfigError

try:
    import evdev
    from evdev import UInput, ecodes
except ImportError:  # pragma: no cover - exercised on systems without evdev
    evdev = None
    UInput = None
    ecodes = None


PROGRAM = "padmousinger"


def _require_evdev() -> None:
    if evdev is None:
        raise ConfigError(
            "python-evdev is not installed; install python3-evdev or the "
            "Python package listed in requirements.txt"
        )


def _capability_codes(
    capabilities: Mapping[int, Sequence[object]], kind: int
) -> set[int]:
    codes: set[int] = set()
    for item in capabilities.get(kind, []):
        if isinstance(item, (tuple, list)):
            codes.add(item[0])
        else:
            codes.add(item)
    return codes
