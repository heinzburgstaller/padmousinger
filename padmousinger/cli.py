"""Command-line interface and process-level signal handling."""

from __future__ import annotations

import argparse
import dataclasses
import logging
import os
import signal
import threading
from typing import Optional, Sequence

from .config import load_config
from .errors import ConfigError, DeviceError
from .service import list_devices, run_daemon
from .utils import PROGRAM


DEFAULT_CONFIG_PATH = "/etc/padmousinger/padmousinger.ini"
LOG = logging.getLogger(PROGRAM)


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
