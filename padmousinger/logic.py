"""Pure gamepad-to-mouse/keyboard state, independent of real devices."""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping

from .config import (
    TOGGLE,
    AxisKeyMapping,
    AxisRelativeMapping,
    ClickSource,
    Config,
)
from .errors import DeviceError
from .utils import UInput, ecodes

# Prevent a delayed update after sleep or heavy scheduling from causing a jump.
MAX_MOTION_INTERVAL = 0.1
MOUSE_FULL_TILT_THRESHOLD = 0.95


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


# Standard signed 16-bit gamepad axis range used as the default for axes
# whose physical range is not yet known.
DEFAULT_SIGNED_AXIS_RANGE = AxisRange(-32768, 32767)


class ActivationState:
    """Track one physical controller's activation chord independently."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self._held: set[int] = set()
        self._toggle_active = False
        self._toggle_armed = True
        self._blocked = False

    @property
    def active(self) -> bool:
        if self._blocked:
            return False
        if self.config.activation_mode == TOGGLE:
            return self._toggle_active
        return all(button in self._held for button in self.config.activation_buttons)

    def activate(self) -> None:
        """Synchronize a freshly created MouseState with its owning tracker."""
        self._held = set(self.config.activation_buttons)
        self._toggle_active = self.config.activation_mode == TOGGLE
        self._toggle_armed = False
        self._blocked = False

    def reset(self) -> None:
        self._held.clear()
        self._toggle_active = False
        self._toggle_armed = True
        self._blocked = False

    def handle_event(self, event: object, *, allow_activation: bool = True) -> None:
        """Consume an activation event, optionally suppressing activation.

        Non-owner controllers still track chord releases while another controller
        owns mouse mode. A press during that session blocks activation until all
        its chord buttons have been released, preventing a queued handoff.
        """
        if getattr(event, "type", None) != ecodes.EV_KEY:
            return
        code = getattr(event, "code", None)
        if code not in self.config.activation_buttons:
            return
        value = getattr(event, "value", None)
        if value == 0:
            self._held.discard(code)
        elif value == 1:
            self._held.add(code)
            if not allow_activation:
                self._blocked = True
        else:
            return

        if not self._held:
            self._toggle_armed = True
            self._blocked = False
        if not allow_activation or self._blocked:
            self._toggle_active = False
            return
        if (
            self.config.activation_mode == TOGGLE
            and self._toggle_armed
            and self._held
            and all(button in self._held for button in self.config.activation_buttons)
        ):
            self._toggle_active = not self._toggle_active
            self._toggle_armed = False


class MouseState:
    """Pure gamepad-to-mouse/keyboard state machine, independent of devices."""

    def __init__(
        self,
        config: Config,
        axis_ranges: Mapping[int, AxisRange] | None = None,
        initial_axis_values: Mapping[int, int] | None = None,
    ) -> None:
        self.config = config
        self._activation = ActivationState(config)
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
            self._axis_mappings.setdefault(mapping.axis, {})[mapping.direction] = (
                mapping
            )
        configured_axes = {config.move_x_axis, config.move_y_axis}.union(
            self._axis_mappings
        )
        self._axes = dict.fromkeys(configured_axes, 0.0)
        self._axis_ranges = dict(axis_ranges or {})
        for axis in self._axes:
            self._axis_ranges.setdefault(axis, DEFAULT_SIGNED_AXIS_RANGE)
        self._axis_key_directions: dict[int, int] = {}
        self._axis_relative_directions: dict[int, int] = {}
        self._axis_repeat_elapsed: dict[int, float] = {}
        self._axis_repeat_next: dict[int, float] = {}
        self._axis_relative_remainder: dict[int, float] = {}
        self._axis_full_tilt_elapsed: dict[int, float] = {}
        self._remainder_x = 0.0
        self._remainder_y = 0.0
        self._motion_duration = 0.0
        self._motion_direction: tuple[float, float] | None = None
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
        return self._activation.active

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
        if relative and previous and abs(value) < MOUSE_FULL_TILT_THRESHOLD:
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
            self._axis_repeat_next[axis] = total + self.config.axis_repeat_interval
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

            rate = (
                self.config.mouse_speed
                * (tilt**self.config.mouse_response_curve)
                * boost
            )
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

    def _finish_activation_transition(self, output: UInput, was_active: bool) -> None:
        if was_active == self.active:
            return
        if self.active:
            self._reset_motion()
            self._sync_axis_mappings(output)
        else:
            self._deactivate(output)

    def activate(self, output: UInput) -> None:
        """Activate a freshly initialized owner without replaying its chord."""
        was_active = self.active
        self._activation.activate()
        self._finish_activation_transition(output, was_active)

    def shutdown(self, output: UInput) -> None:
        """Release output buttons and forget all source state."""
        self._deactivate(output)
        self._pressed_click_sources.clear()
        self._activation.reset()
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
            self._activation.handle_event(event)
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

    def tick(self, output: UInput, elapsed_seconds: float | None = None) -> None:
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
            self.config.speed * tilt**self.config.response_curve * boost * elapsed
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
