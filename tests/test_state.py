from evdev import ecodes

import padmousinger.config as config_types
import padmousinger.logic as pm
from tests.helpers import (
    FakeOutput,
    absolute,
    key,
    make_config,
    press_activation,
    release_activation,
)


def test_incomplete_chord_emits_no_motion_or_clicks():
    config = make_config()
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output, skip=(config.activation_buttons[-1],))

    state.handle_event(absolute(config.move_x_axis, 32767), output)
    state.handle_event(key(config.left_click_sources[0].code), output)
    state.tick(output)

    assert not state.active
    assert output.writes == []
    assert output.syn_count == 0


def test_complete_chord_moves_right_stick_and_stops_on_release():
    config = make_config(activation_mode="hold")
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(config.move_x_axis, 32767), output)
    state.handle_event(absolute(config.move_y_axis, -32768), output)

    state.tick(output)

    assert (ecodes.EV_REL, ecodes.REL_X, 7) in output.writes
    assert (ecodes.EV_REL, ecodes.REL_Y, -7) in output.writes

    state.handle_event(key(config.activation_buttons[0], 0), output)
    output.writes.clear()
    state.tick(output)
    assert output.writes == []


def test_reactivating_does_not_require_repressing_other_held_buttons():
    config = make_config(activation_mode="hold")
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    released = config.activation_buttons[2]

    state.handle_event(key(released, 0), output)
    assert not state.active
    state.handle_event(key(released, 1), output)

    assert state.active


def test_click_buttons_press_hold_release_and_ignore_repeats():
    config = make_config()
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)

    for source, target in (
        (config.left_click_sources[0].code, ecodes.BTN_LEFT),
        (config.right_click_sources[0].code, ecodes.BTN_RIGHT),
    ):
        state.handle_event(key(source, 1), output)
        state.handle_event(key(source, 2), output)
        assert output.writes.count((ecodes.EV_KEY, target, 1)) == 1
        assert target in state.held_mouse_buttons
        state.handle_event(key(source, 0), output)
        assert output.writes.count((ecodes.EV_KEY, target, 0)) == 1
        assert target not in state.held_mouse_buttons


def test_analog_and_digital_click_alternatives_form_one_or_group():
    config = make_config()
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    pressed = (ecodes.EV_KEY, ecodes.BTN_RIGHT, 1)
    released = (ecodes.EV_KEY, ecodes.BTN_RIGHT, 0)

    state.handle_event(absolute(ecodes.ABS_RZ, 0), output)
    assert output.writes == []
    state.handle_event(absolute(ecodes.ABS_RZ, 1), output)
    state.handle_event(absolute(ecodes.ABS_RZ, 100), output)
    state.handle_event(key(ecodes.BTN_TR2), output)
    assert output.writes.count(pressed) == 1

    state.handle_event(absolute(ecodes.ABS_RZ, 0), output)
    assert released not in output.writes
    state.handle_event(key(ecodes.BTN_TR2, 0), output)
    assert output.writes.count(released) == 1
    assert not state.held_mouse_buttons


def test_initially_held_analog_click_requires_release_before_clicking():
    config = make_config()
    state = pm.MouseState(config, initial_axis_values={ecodes.ABS_RZ: 20})
    output = FakeOutput()

    press_activation(state, output)
    state.handle_event(absolute(ecodes.ABS_RZ, 100), output)
    state.handle_event(absolute(ecodes.ABS_RZ, 0), output)
    assert output.writes == []

    state.handle_event(absolute(ecodes.ABS_RZ, 1), output)
    state.handle_event(absolute(ecodes.ABS_RZ, -1), output)
    assert output.writes == [
        (ecodes.EV_KEY, ecodes.BTN_RIGHT, 1),
        (ecodes.EV_KEY, ecodes.BTN_RIGHT, 0),
    ]


def test_clicks_are_ignored_outside_chord():
    config = make_config()
    state = pm.MouseState(config)
    output = FakeOutput()

    state.handle_event(key(config.left_click_sources[0].code), output)
    state.handle_event(key(config.right_click_sources[0].code), output)

    assert output.writes == []


def test_releasing_any_chord_button_releases_held_mouse_buttons():
    config = make_config(activation_mode="hold")
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(key(config.left_click_sources[0].code), output)
    state.handle_event(key(config.right_click_sources[0].code), output)

    state.handle_event(key(config.activation_buttons[-1], 0), output)

    assert not state.held_mouse_buttons
    assert (ecodes.EV_KEY, ecodes.BTN_LEFT, 0) in output.writes
    assert (ecodes.EV_KEY, ecodes.BTN_RIGHT, 0) in output.writes


def test_held_analog_click_does_not_retrigger_on_reactivation():
    config = make_config(activation_mode="hold")
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(ecodes.ABS_RZ, 1), output)

    state.handle_event(key(config.activation_buttons[0], 0), output)
    assert not state.held_mouse_buttons
    state.handle_event(key(config.activation_buttons[0]), output)
    state.handle_event(absolute(ecodes.ABS_RZ, 2), output)
    assert output.writes.count((ecodes.EV_KEY, ecodes.BTN_RIGHT, 1)) == 1

    state.handle_event(absolute(ecodes.ABS_RZ, 0), output)
    state.handle_event(absolute(ecodes.ABS_RZ, 1), output)
    assert output.writes.count((ecodes.EV_KEY, ecodes.BTN_RIGHT, 1)) == 2


def test_activation_repeat_does_not_retrigger_transition():
    config = make_config()
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(key(config.left_click_sources[0].code), output)

    state.handle_event(key(config.activation_buttons[0], 2), output)

    assert state.active
    assert ecodes.BTN_LEFT in state.held_mouse_buttons
    assert (ecodes.EV_KEY, ecodes.BTN_LEFT, 0) not in output.writes


def test_toggle_mode_stays_active_after_release_until_next_full_chord():
    config = make_config(activation_mode="toggle")
    state = pm.MouseState(config)
    output = FakeOutput()

    press_activation(state, output)
    assert state.active
    release_activation(state, output)
    assert state.active

    state.handle_event(absolute(config.move_x_axis, 32767), output)
    state.tick(output)
    assert (ecodes.EV_REL, ecodes.REL_X, 10) in output.writes

    press_activation(state, output)
    assert not state.active
    release_activation(state, output)
    output.writes.clear()
    state.tick(output)
    assert output.writes == []


def test_toggle_chord_rearms_only_after_every_button_is_released():
    config = make_config(activation_mode="toggle")
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)

    released = config.activation_buttons[0]
    state.handle_event(key(released, 0), output)
    state.handle_event(key(released, 1), output)

    assert state.active
    release_activation(state, output)
    assert state.active
    press_activation(state, output)
    assert not state.active


def test_toggle_ignores_incomplete_chords_and_key_repeats():
    config = make_config(activation_mode="toggle")
    state = pm.MouseState(config)
    output = FakeOutput()

    press_activation(state, output, skip=(config.activation_buttons[-1],))
    state.handle_event(key(config.activation_buttons[-1], 2), output)
    assert not state.active

    state.handle_event(key(config.activation_buttons[-1]), output)
    assert state.active
    state.handle_event(key(config.activation_buttons[0], 2), output)
    assert state.active

    release_activation(state, output)
    press_activation(state, output, skip=(config.activation_buttons[-1],))
    assert state.active


def test_toggle_deactivation_releases_held_mouse_buttons():
    config = make_config(activation_mode="toggle")
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    release_activation(state, output)
    state.handle_event(key(config.left_click_sources[0].code), output)
    state.handle_event(key(config.right_click_sources[0].code), output)

    press_activation(state, output)

    assert not state.active
    assert not state.held_mouse_buttons
    assert (ecodes.EV_KEY, ecodes.BTN_LEFT, 0) in output.writes
    assert (ecodes.EV_KEY, ecodes.BTN_RIGHT, 0) in output.writes


def test_toggle_shutdown_clears_active_state():
    state = pm.MouseState(make_config(activation_mode="toggle"))
    output = FakeOutput()
    press_activation(state, output)
    release_activation(state, output)

    state.shutdown(output)

    assert not state.active


def test_shutdown_releases_buttons_and_clears_state():
    config = make_config()
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(key(config.left_click_sources[0].code), output)
    state.handle_event(absolute(config.move_x_axis, 32767), output)

    state.shutdown(output)

    assert not state.active
    assert not state.held_mouse_buttons
    state.tick(output)
    assert output.writes.count((ecodes.EV_KEY, ecodes.BTN_LEFT, 0)) == 1
    assert not any(event[0] == ecodes.EV_REL for event in output.writes)


def test_deadzone_suppresses_small_deflections():
    config = make_config(deadzone=0.25)
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)

    state.handle_event(absolute(config.move_x_axis, 4000), output)
    state.tick(output)
    assert output.writes == []

    state.handle_event(absolute(config.move_x_axis, 32767), output)
    state.tick(output)
    assert (ecodes.EV_REL, ecodes.REL_X, 10) in output.writes


def test_axis_inversion():
    config = make_config(invert_x=True, invert_y=True)
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(config.move_x_axis, 32767), output)
    state.handle_event(absolute(config.move_y_axis, 32767), output)

    state.tick(output)

    assert (ecodes.EV_REL, ecodes.REL_X, -7) in output.writes
    assert (ecodes.EV_REL, ecodes.REL_Y, -7) in output.writes


def test_diagonal_motion_is_normalized():
    config = make_config()
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(config.move_x_axis, 32767), output)
    state.handle_event(absolute(config.move_y_axis, 32767), output)

    state.tick(output)

    assert (ecodes.EV_REL, ecodes.REL_X, 7) in output.writes
    assert (ecodes.EV_REL, ecodes.REL_Y, 7) in output.writes


def test_fractional_motion_accumulates_instead_of_being_lost():
    config = make_config(speed=15, updates_per_second=100)
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(config.move_x_axis, 32767), output)

    for _ in range(20):
        state.tick(output)

    distance = sum(
        value
        for event_type, code, value in output.writes
        if event_type == ecodes.EV_REL and code == ecodes.REL_X
    )
    assert distance == 3


def test_sustained_direction_accelerates_smoothly_and_stops_at_max_speed():
    config = make_config(
        speed=100, max_speed=200, response_curve=1, acceleration_time=1
    )
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(config.move_x_axis, 32767), output)
    distances = []

    for _ in range(12):
        output.writes.clear()
        state.tick(output, 0.1)
        distances.append(
            sum(value for _, code, value in output.writes if code == ecodes.REL_X)
        )

    assert distances[0] == 10
    assert distances[-1] == 20
    assert distances[-1] > distances[0]


def test_response_curve_controls_partial_tilt_precision():
    config = make_config(
        speed=1000, max_speed=1000, response_curve=2, updates_per_second=100
    )
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(config.move_x_axis, 16384), output)

    state.tick(output, 0.01)

    assert (ecodes.EV_REL, ecodes.REL_X, 2) in output.writes


def test_reducing_tilt_immediately_slows_accelerated_motion():
    config = make_config(speed=100, max_speed=200, acceleration_time=1)
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(config.move_x_axis, 32767), output)
    for _ in range(12):
        state.tick(output, 0.1)

    state.handle_event(absolute(config.move_x_axis, 16384), output)
    output.writes.clear()
    state.tick(output, 0.1)

    assert (ecodes.EV_REL, ecodes.REL_X, 10) in output.writes


def test_neutral_stick_resets_acceleration():
    config = make_config(speed=100, max_speed=200, acceleration_time=1)
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(config.move_x_axis, 32767), output)
    for _ in range(12):
        state.tick(output, 0.1)

    state.handle_event(absolute(config.move_x_axis, 0), output)
    state.tick(output, 0.1)
    state.handle_event(absolute(config.move_x_axis, 32767), output)
    output.writes.clear()
    state.tick(output, 0.1)

    assert (ecodes.EV_REL, ecodes.REL_X, 10) in output.writes


def test_chord_release_resets_acceleration():
    config = make_config(
        speed=100, max_speed=200, acceleration_time=1, activation_mode="hold"
    )
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(config.move_x_axis, 32767), output)
    for _ in range(12):
        state.tick(output, 0.1)

    released = config.activation_buttons[0]
    state.handle_event(key(released, 0), output)
    state.handle_event(key(released, 1), output)
    output.writes.clear()
    state.tick(output, 0.1)

    assert (ecodes.EV_REL, ecodes.REL_X, 10) in output.writes


def test_small_direction_adjustment_keeps_acceleration():
    config = make_config(speed=100, max_speed=200, acceleration_time=1)
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(config.move_x_axis, 32767), output)
    for _ in range(12):
        state.tick(output, 0.1)

    state.handle_event(absolute(config.move_y_axis, 32767), output)
    output.writes.clear()
    state.tick(output, 0.1)

    assert (ecodes.EV_REL, ecodes.REL_X, 14) in output.writes
    assert (ecodes.EV_REL, ecodes.REL_Y, 14) in output.writes


def test_major_direction_change_restarts_acceleration():
    config = make_config(speed=100, max_speed=200, acceleration_time=1)
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(config.move_x_axis, 32767), output)
    for _ in range(12):
        state.tick(output, 0.1)

    state.handle_event(absolute(config.move_x_axis, 0), output)
    state.handle_event(absolute(config.move_y_axis, 32767), output)
    output.writes.clear()
    state.tick(output, 0.1)

    assert not any(code == ecodes.REL_X for _, code, _ in output.writes)
    assert (ecodes.EV_REL, ecodes.REL_Y, 10) in output.writes


def test_large_elapsed_interval_is_capped_to_prevent_jumps():
    config = make_config(speed=1000, max_speed=1000)
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(config.move_x_axis, 32767), output)

    state.tick(output, 5)

    assert (ecodes.EV_REL, ecodes.REL_X, 100) in output.writes


def test_delay_cap_respects_intentionally_low_update_rate():
    config = make_config(speed=100, max_speed=100, updates_per_second=1)
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(config.move_x_axis, 32767), output)

    state.tick(output, 1)

    assert (ecodes.EV_REL, ecodes.REL_X, 100) in output.writes


def test_motion_distance_depends_on_elapsed_time_not_update_count():
    config = make_config(speed=100, max_speed=100)
    states = [pm.MouseState(config), pm.MouseState(config)]
    outputs = [FakeOutput(), FakeOutput()]
    for state in states:
        press_activation(state, outputs[0])
        state.handle_event(absolute(config.move_x_axis, 32767), outputs[0])

    for _ in range(10):
        states[0].tick(outputs[0], 0.1)
    for _ in range(20):
        states[1].tick(outputs[1], 0.05)

    totals = [
        sum(value for _, code, value in output.writes if code == ecodes.REL_X)
        for output in outputs
    ]
    assert totals == [100, 100]


def test_initial_axis_values_are_normalized():
    config = make_config()
    state = pm.MouseState(
        config,
        initial_axis_values={config.move_x_axis: 32767},
    )
    output = FakeOutput()
    press_activation(state, output)

    state.tick(output)

    assert (ecodes.EV_REL, ecodes.REL_X, 10) in output.writes


def test_signed_axis_zero_is_exactly_neutral_despite_asymmetric_range():
    axis_range = pm.AxisRange(-32768, 32767)

    assert axis_range.normalize(0) == 0
    assert axis_range.normalize(-32768) == -1
    assert axis_range.normalize(32767) == 1


def test_asymmetric_unsigned_axis_range_is_supported():
    axis_range = pm.AxisRange(0, 255)
    assert axis_range.normalize(0) == -1
    assert axis_range.normalize(255) == 1
    assert axis_range.normalize(127) == 0
    assert axis_range.normalize(128) == 0


def test_neutral_unsigned_axis_does_not_move_with_zero_deadzone():
    config = make_config(deadzone=0)
    state = pm.MouseState(
        config,
        axis_ranges={config.move_x_axis: pm.AxisRange(0, 255)},
        initial_axis_values={config.move_x_axis: 128},
    )
    output = FakeOutput()
    press_activation(state, output)

    state.tick(output)

    assert output.writes == []


def keyboard_config(**overrides):
    values = {
        "activation_buttons": (
            ecodes.BTN_THUMBL,
            ecodes.BTN_THUMBR,
            ecodes.BTN_TL,
        ),
        "move_x_axis": ecodes.ABS_X,
        "move_y_axis": ecodes.ABS_Y,
    }
    values.update(overrides)
    return make_config(**values)


def test_keyboard_buttons_press_hold_release_and_ignore_repeats():
    mappings = (
        (ecodes.BTN_SOUTH, ecodes.KEY_ENTER),
        (ecodes.BTN_EAST, ecodes.KEY_ESC),
        (ecodes.BTN_WEST, ecodes.KEY_SPACE),
        (ecodes.BTN_START, ecodes.KEY_ONSCREEN_KEYBOARD),
    )
    config = keyboard_config(
        button_mappings=tuple(
            config_types.ButtonKeyMapping(source, target) for source, target in mappings
        )
    )
    state = pm.MouseState(config)
    output = FakeOutput()

    state.handle_event(key(ecodes.BTN_SOUTH), output)
    assert output.writes == []

    press_activation(state, output)
    for source, target in mappings:
        state.handle_event(key(source), output)
        state.handle_event(key(source, 2), output)
        assert output.writes.count((ecodes.EV_KEY, target, 1)) == 1
        assert target in state.held_keyboard_keys

        state.handle_event(key(source, 0), output)
        assert output.writes.count((ecodes.EV_KEY, target, 0)) == 1
        assert target not in state.held_keyboard_keys


def test_deactivation_releases_button_and_axis_keyboard_keys():
    config = keyboard_config(
        activation_mode="hold",
        button_mappings=(
            config_types.ButtonKeyMapping(ecodes.BTN_SOUTH, ecodes.KEY_ENTER),
        ),
        axis_mappings=(
            config_types.AxisKeyMapping(ecodes.ABS_HAT0Y, -1, ecodes.KEY_UP),
        ),
    )
    state = pm.MouseState(
        config, axis_ranges={ecodes.ABS_HAT0Y: pm.AxisRange(-1, 1)}
    )
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(key(ecodes.BTN_SOUTH), output)
    state.handle_event(absolute(ecodes.ABS_HAT0Y, -1), output)

    state.handle_event(key(config.activation_buttons[0], 0), output)

    assert not state.active
    assert not state.held_keyboard_keys
    assert (ecodes.EV_KEY, ecodes.KEY_ENTER, 0) in output.writes
    assert (ecodes.EV_KEY, ecodes.KEY_UP, 0) in output.writes


def test_shutdown_releases_keyboard_keys_and_stops_repeat_state():
    config = keyboard_config(
        button_mappings=(
            config_types.ButtonKeyMapping(ecodes.BTN_SOUTH, ecodes.KEY_ENTER),
        )
    )
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(key(ecodes.BTN_SOUTH), output)

    state.shutdown(output)
    state.tick(output, 1)

    assert not state.held_keyboard_keys
    assert output.writes.count((ecodes.EV_KEY, ecodes.KEY_ENTER, 0)) == 1
    assert not any(value == 2 for _, _, value in output.writes)


def test_axis_keys_handle_neutral_reversal_and_unsigned_stick_ranges():
    config = keyboard_config(
        axis_mappings=(
            config_types.AxisKeyMapping(ecodes.ABS_HAT0Y, -1, ecodes.KEY_UP),
            config_types.AxisKeyMapping(ecodes.ABS_HAT0Y, 1, ecodes.KEY_DOWN),
            config_types.AxisKeyMapping(ecodes.ABS_RY, -1, ecodes.KEY_VOLUMEUP),
            config_types.AxisKeyMapping(ecodes.ABS_RY, 1, ecodes.KEY_VOLUMEDOWN),
        ),
        relative_mappings=(),
    )
    state = pm.MouseState(
        config,
        axis_ranges={
            ecodes.ABS_HAT0Y: pm.AxisRange(-1, 1),
            ecodes.ABS_RY: pm.AxisRange(0, 255),
        },
    )
    output = FakeOutput()
    press_activation(state, output)

    state.handle_event(absolute(ecodes.ABS_HAT0Y, -1), output)
    state.handle_event(absolute(ecodes.ABS_HAT0Y, -1), output)
    assert output.writes.count((ecodes.EV_KEY, ecodes.KEY_UP, 1)) == 1

    state.handle_event(absolute(ecodes.ABS_HAT0Y, 1), output)
    assert output.writes[-2:] == [
        (ecodes.EV_KEY, ecodes.KEY_UP, 0),
        (ecodes.EV_KEY, ecodes.KEY_DOWN, 1),
    ]
    state.handle_event(absolute(ecodes.ABS_HAT0Y, 0), output)
    assert output.writes[-1] == (ecodes.EV_KEY, ecodes.KEY_DOWN, 0)

    state.handle_event(absolute(ecodes.ABS_RY, 0), output)
    assert output.writes[-1] == (ecodes.EV_KEY, ecodes.KEY_VOLUMEUP, 1)
    state.handle_event(absolute(ecodes.ABS_RY, 128), output)
    assert output.writes[-1] == (ecodes.EV_KEY, ecodes.KEY_VOLUMEUP, 0)
    state.handle_event(absolute(ecodes.ABS_RY, 255), output)
    assert output.writes[-1] == (ecodes.EV_KEY, ecodes.KEY_VOLUMEDOWN, 1)
    state.handle_event(absolute(ecodes.ABS_RY, 127), output)
    assert output.writes[-1] == (ecodes.EV_KEY, ecodes.KEY_VOLUMEDOWN, 0)
    assert not state.held_keyboard_keys


def test_activation_synchronizes_an_already_deflected_keyboard_axis():
    config = keyboard_config(
        axis_mappings=(
            config_types.AxisKeyMapping(ecodes.ABS_HAT0Y, -1, ecodes.KEY_UP),
        )
    )
    state = pm.MouseState(
        config,
        axis_ranges={ecodes.ABS_HAT0Y: pm.AxisRange(-1, 1)},
        initial_axis_values={ecodes.ABS_HAT0Y: -1},
    )
    output = FakeOutput()

    state.tick(output)
    assert output.writes == []

    press_activation(state, output)
    assert output.writes == [(ecodes.EV_KEY, ecodes.KEY_UP, 1)]


def test_held_axis_repeats_after_delay_then_at_configured_interval():
    config = keyboard_config(
        axis_mappings=(
            config_types.AxisKeyMapping(ecodes.ABS_RY, -1, ecodes.KEY_VOLUMEUP),
        ),
        relative_mappings=(),
        axis_repeat_delay=0.25,
        axis_repeat_interval=0.2,
    )
    state = pm.MouseState(
        config, axis_ranges={ecodes.ABS_RY: pm.AxisRange(0, 255)}
    )
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(ecodes.ABS_RY, 0), output)
    initial_press = (ecodes.EV_KEY, ecodes.KEY_VOLUMEUP, 1)

    state.tick(output, 0.1)
    state.tick(output, 0.1)
    assert output.writes.count(initial_press) == 1
    state.tick(output, 0.1)
    assert output.writes.count(initial_press) == 2
    assert output.writes[-2:] == [
        (ecodes.EV_KEY, ecodes.KEY_VOLUMEUP, 0),
        initial_press,
    ]

    state.tick(output, 0.1)
    assert output.writes.count(initial_press) == 2
    state.tick(output, 0.1)
    assert output.writes.count(initial_press) == 3

    state.handle_event(absolute(ecodes.ABS_RY, 128), output)
    assert output.writes[-1] == (ecodes.EV_KEY, ecodes.KEY_VOLUMEUP, 0)
    writes_after_release = list(output.writes)
    state.tick(output, 1)
    assert output.writes == writes_after_release


def test_wheel_axis_accumulates_fractional_steps_reverses_and_stops_at_neutral():
    config = keyboard_config(
        relative_mappings=(
            config_types.AxisRelativeMapping(ecodes.ABS_RY, -1, ecodes.REL_WHEEL, 1),
            config_types.AxisRelativeMapping(ecodes.ABS_RY, 1, ecodes.REL_WHEEL, -1),
        ),
        mouse_speed=5,
        # Wheel timing is independent of keyboard key-repeat timing.
        axis_repeat_delay=99,
        axis_repeat_interval=99,
    )
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)

    state.handle_event(absolute(ecodes.ABS_RY, -32768), output)
    state.handle_event(absolute(ecodes.ABS_RY, -32768), output)
    scroll_up = (ecodes.EV_REL, ecodes.REL_WHEEL, 1)
    assert output.writes == [scroll_up]

    state.tick(output, 0.1)
    assert output.writes.count(scroll_up) == 1
    state.tick(output, 0.1)
    assert output.writes.count(scroll_up) == 2
    state.tick(output, 0.1)
    assert output.writes.count(scroll_up) == 2
    state.tick(output, 0.1)
    assert output.writes.count(scroll_up) == 3
    state.tick(output, 0.1)  # Leave half a step accumulated before reversing.

    state.handle_event(absolute(ecodes.ABS_RY, 32767), output)
    scroll_down = (ecodes.EV_REL, ecodes.REL_WHEEL, -1)
    assert output.writes[-1] == scroll_down
    state.tick(output, 0.1)
    assert output.writes.count(scroll_down) == 1
    state.handle_event(absolute(ecodes.ABS_RY, 0), output)
    writes_after_neutral = list(output.writes)
    state.tick(output, 1)
    assert output.writes == writes_after_neutral
    assert not state.held_keyboard_keys


def test_wheel_speed_scales_linearly_with_deadzone_adjusted_tilt():
    config = keyboard_config(
        relative_mappings=(
            config_types.AxisRelativeMapping(ecodes.ABS_RY, -1, ecodes.REL_WHEEL, 1),
        ),
        mouse_deadzone=0.5,
        mouse_speed=8,
    )
    totals = []
    for raw_value in (75, 100):
        state = pm.MouseState(
            config, axis_ranges={ecodes.ABS_RY: pm.AxisRange(-100, 100)}
        )
        output = FakeOutput()
        press_activation(state, output)
        state.handle_event(absolute(ecodes.ABS_RY, -raw_value), output)
        output.writes.clear()

        for _ in range(10):
            state.tick(output, 0.1)
        totals.append(
            sum(
                value
                for event_type, code, value in output.writes
                if event_type == ecodes.EV_REL and code == ecodes.REL_WHEEL
            )
        )

    assert totals == [4, 8]


def test_wheel_response_curve_controls_partial_tilt_speed():
    totals = []
    for response_curve in (1, 2):
        config = keyboard_config(
            relative_mappings=(
                config_types.AxisRelativeMapping(
                    ecodes.ABS_RY, -1, ecodes.REL_WHEEL, 1
                ),
            ),
            mouse_deadzone=0.5,
        mouse_speed=8,
            mouse_response_curve=response_curve,
        )
        state = pm.MouseState(
            config, axis_ranges={ecodes.ABS_RY: pm.AxisRange(-100, 100)}
        )
        output = FakeOutput()
        press_activation(state, output)
        state.handle_event(absolute(ecodes.ABS_RY, -75), output)
        output.writes.clear()

        for _ in range(10):
            state.tick(output, 0.1)
        totals.append(sum(value for _, _, value in output.writes))

    assert totals == [4, 2]


def test_increasing_tilt_immediately_increases_wheel_speed():
    config = keyboard_config(
        relative_mappings=(
            config_types.AxisRelativeMapping(ecodes.ABS_RY, -1, ecodes.REL_WHEEL, 1),
        ),
        mouse_deadzone=0.5,
        mouse_speed=10,
    )
    state = pm.MouseState(
        config, axis_ranges={ecodes.ABS_RY: pm.AxisRange(-100, 100)}
    )
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(ecodes.ABS_RY, -75), output)
    output.writes.clear()

    state.tick(output, 0.1)
    assert output.writes == []
    state.handle_event(absolute(ecodes.ABS_RY, -100), output)
    state.tick(output, 0.1)
    state.tick(output, 0.1)

    assert sum(value for _, _, value in output.writes) == 2


def test_wheel_mouse_deadzone_is_independent_of_keyboard_threshold():
    config = keyboard_config(
        relative_mappings=(
            config_types.AxisRelativeMapping(ecodes.ABS_RY, -1, ecodes.REL_WHEEL, 1),
        ),
        axis_threshold=1,
        mouse_deadzone=0.25,
        mouse_speed=7,
    )
    state = pm.MouseState(
        config, axis_ranges={ecodes.ABS_RY: pm.AxisRange(-100, 100)}
    )
    output = FakeOutput()
    press_activation(state, output)

    state.handle_event(absolute(ecodes.ABS_RY, -20), output)
    assert output.writes == []
    state.handle_event(absolute(ecodes.ABS_RY, -25), output)
    assert output.writes == []
    state.handle_event(absolute(ecodes.ABS_RY, -50), output)

    assert output.writes == [(ecodes.EV_REL, ecodes.REL_WHEEL, 1)]


def test_zero_mouse_deadzone_still_treats_center_as_neutral():
    config = keyboard_config(
        relative_mappings=(
            config_types.AxisRelativeMapping(ecodes.ABS_RY, -1, ecodes.REL_WHEEL, 1),
        ),
        mouse_deadzone=0,
    )
    state = pm.MouseState(
        config,
        axis_ranges={ecodes.ABS_RY: pm.AxisRange(-100, 100)},
        initial_axis_values={ecodes.ABS_RY: 0},
    )
    output = FakeOutput()

    press_activation(state, output)
    assert output.writes == []
    state.handle_event(absolute(ecodes.ABS_RY, -100), output)
    assert output.writes == [(ecodes.EV_REL, ecodes.REL_WHEEL, 1)]


def test_full_tilt_wheel_accelerates_smoothly_and_reaches_speed_cap():
    config = keyboard_config(
        relative_mappings=(
            config_types.AxisRelativeMapping(ecodes.ABS_RY, -1, ecodes.REL_WHEEL, 1),
        ),
        mouse_speed=12,
        mouse_max_speed=60,
        mouse_acceleration_time=1,
    )
    state = pm.MouseState(
        config, axis_ranges={ecodes.ABS_RY: pm.AxisRange(-100, 100)}
    )
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(ecodes.ABS_RY, -100), output)
    distances = []

    for _ in range(12):
        output.writes.clear()
        state.tick(output, 0.1)
        distances.append(
            sum(
                value
                for event_type, code, value in output.writes
                if event_type == ecodes.EV_REL and code == ecodes.REL_WHEEL
            )
        )

    assert sum(distances[:2]) < sum(distances[-2:])
    assert max(distances) <= 6
    assert distances[-2:] == [6, 6]


def test_partial_tilt_wheel_speed_does_not_accelerate_over_time():
    config = keyboard_config(
        relative_mappings=(
            config_types.AxisRelativeMapping(ecodes.ABS_RY, -1, ecodes.REL_WHEEL, 1),
        ),
        mouse_speed=10,
        mouse_max_speed=60,
        mouse_acceleration_time=1,
    )
    state = pm.MouseState(
        config, axis_ranges={ecodes.ABS_RY: pm.AxisRange(-100, 100)}
    )
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(ecodes.ABS_RY, -75), output)
    output.writes.clear()

    for _ in range(20):
        state.tick(output, 0.1)

    # 75% raw tilt is 60/85 of the usable range: 10 * 60/85 * 2 seconds.
    assert sum(value for _, _, value in output.writes) == 14


def test_leaving_full_tilt_resets_wheel_acceleration():
    config = keyboard_config(
        relative_mappings=(
            config_types.AxisRelativeMapping(ecodes.ABS_RY, -1, ecodes.REL_WHEEL, 1),
        ),
        mouse_speed=10,
        mouse_max_speed=20,
        mouse_acceleration_time=1,
    )
    state = pm.MouseState(
        config, axis_ranges={ecodes.ABS_RY: pm.AxisRange(-100, 100)}
    )
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(ecodes.ABS_RY, -100), output)
    for _ in range(5):
        state.tick(output, 0.1)
    assert state._axis_full_tilt_elapsed[ecodes.ABS_RY] > 0.4

    state.handle_event(absolute(ecodes.ABS_RY, -94), output)
    assert state._axis_full_tilt_elapsed[ecodes.ABS_RY] == 0
    state.tick(output, 0.1)
    assert state._axis_full_tilt_elapsed[ecodes.ABS_RY] == 0

    state.handle_event(absolute(ecodes.ABS_RY, -100), output)
    state.tick(output, 0.1)
    assert 0 < state._axis_full_tilt_elapsed[ecodes.ABS_RY] < 0.2


def test_wheel_aggregates_whole_steps_on_intentionally_slow_updates():
    config = keyboard_config(
        relative_mappings=(
            config_types.AxisRelativeMapping(ecodes.ABS_RY, -1, ecodes.REL_WHEEL, 1),
        ),
        mouse_speed=7,
        updates_per_second=1,
    )
    state = pm.MouseState(config)
    output = FakeOutput()
    press_activation(state, output)
    state.handle_event(absolute(ecodes.ABS_RY, -32768), output)
    output.writes.clear()

    state.tick(output, 1)

    assert output.writes == [(ecodes.EV_REL, ecodes.REL_WHEEL, 7)]


def test_deactivation_stops_wheel_repeats_without_key_release_events():
    config = keyboard_config(
        activation_mode="hold",
        relative_mappings=(
            config_types.AxisRelativeMapping(ecodes.ABS_RY, -1, ecodes.REL_WHEEL, 1),
        ),
    )
    state = pm.MouseState(
        config,
        initial_axis_values={ecodes.ABS_RY: -32768},
    )
    output = FakeOutput()

    press_activation(state, output)
    assert output.writes == [(ecodes.EV_REL, ecodes.REL_WHEEL, 1)]
    state.handle_event(key(config.activation_buttons[0], 0), output)
    writes_after_deactivation = list(output.writes)
    state.tick(output, 1)

    assert output.writes == writes_after_deactivation
    assert not any(event_type == ecodes.EV_KEY for event_type, _, _ in output.writes)
