"""Behavior shared by the virtual driver and a real MC2000B.

Runs on the virtual driver by default; pass ``--resource-name`` for hardware.
Settings change with the motor stopped and the installed blade type unchanged.
"""

from __future__ import annotations

import pytest

from thorlabs_mc2000b import Blade, ReferenceInputMode, ReferenceOutputMode


def test_identity_and_command_list(chopper):
    assert chopper.connected
    assert "MC2000B" in chopper.identity
    assert "freq?" in chopper.commands


def test_readbacks_have_documented_types(chopper):
    assert isinstance(chopper.blade, Blade)
    assert chopper.blade_name == chopper.blade.name
    assert chopper.enable is False
    assert chopper.verbose is False
    for name in ("frequency", "reference_output_frequency", "input_frequency"):
        value = getattr(chopper, name)
        assert type(value) is float and value >= 0, name
    assert chopper.reference_input_mode in chopper.available_reference_input_modes
    assert chopper.reference_output_mode in chopper.available_reference_output_modes


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("frequency", 150.0),  # Hz; inside every single-track blade range
        ("phase", 45.0),
        ("phase", 0.0),
        ("phase", 360.0),
        ("harmonic_multiplier", 3),
        ("harmonic_divider", 2),
        ("intensity", 5),
    ],
)
def test_setting_round_trip(chopper, name, value):
    setattr(chopper, name, value)
    result = getattr(chopper, name)
    assert result == value
    assert type(result) is type(value)


def test_on_cycle_round_trip(chopper):
    # The manual describes on-cycle for the adjustable MC1F10A blade only.
    chopper.on_cycle = 25
    assert chopper.on_cycle == 25.0


def test_named_reference_modes_round_trip(chopper):
    for mode in chopper.available_reference_input_modes:
        chopper.reference_input_mode = mode
        assert chopper.reference_input_mode is mode
        assert chopper.reference == chopper.available_reference_input_modes.index(mode)
    for mode in chopper.available_reference_output_modes:
        chopper.reference_output_mode = mode
        assert chopper.reference_output_mode is mode


def test_unavailable_reference_mode_is_rejected(chopper):
    unavailable = [
        mode
        for mode in ReferenceOutputMode
        if mode not in chopper.available_reference_output_modes
    ]
    before = chopper.reference_output
    with pytest.raises(ValueError, match="not available"):
        chopper.reference_output_mode = unavailable[0]
    assert chopper.reference_output == before


def test_reference_output_frequency_is_zero_while_stopped(chopper):
    internal = next(
        mode
        for mode in chopper.available_reference_input_modes
        if mode.name.startswith("INTERNAL")
    )
    chopper.reference_input_mode = internal
    chopper.reference_output_mode = ReferenceOutputMode.TARGET
    chopper.frequency = 200.0
    # Firmware 4.16 reports 0 Hz while the motor is disabled.
    assert chopper.reference_output_frequency == 0.0


def test_verbose_round_trip_keeps_responses_aligned(chopper):
    chopper.verbose = True
    try:
        assert chopper.verbose is True
        assert "MC2000B" in chopper.identity
    finally:
        chopper.verbose = False
    assert chopper.verbose is False


def test_named_mode_enum_rejected_for_wrong_type(chopper):
    with pytest.raises(TypeError):
        chopper.reference_input_mode = ReferenceInputMode.INTERNAL.value


def test_input_frequency_holds_last_internal_run_without_external_signal(chopper):
    # Requires nothing connected to the external reference input. Briefly
    # enables the motor at 150 Hz on hardware; the fixture stops it afterwards.
    modes = chopper.available_reference_input_modes
    internal = next(mode for mode in modes if mode.name.startswith("INTERNAL"))
    external = next(mode for mode in modes if mode.name.startswith("EXTERNAL"))
    chopper.reference_input_mode = internal
    held = chopper.input_frequency
    chopper.frequency = 150.0
    assert chopper.input_frequency == held  # unchanged while stopped
    chopper.enable = True
    try:
        assert chopper.input_frequency == 150.0
    finally:
        chopper.enable = False
    assert chopper.input_frequency == 150.0
    chopper.reference_input_mode = external
    assert chopper.input_frequency == 0.0


def test_reference_mode_changes_are_rejected_while_enabled(chopper):
    # Briefly enables the motor on hardware; the fixture stops it afterwards.
    reference, output = chopper.reference, chopper.reference_output
    chopper.enable = True
    try:
        with pytest.raises(RuntimeError, match="CMD_FAIL"):
            chopper.reference = reference
        with pytest.raises(RuntimeError, match="CMD_FAIL"):
            chopper.reference_output_mode = chopper.reference_output_mode
    finally:
        chopper.enable = False
    assert (chopper.reference, chopper.reference_output) == (reference, output)


def test_frequency_limits_follow_installed_blade(chopper):
    limits = chopper.blade.frequency_range
    if limits is None:
        pytest.skip(f"{chopper.blade_name} has no single documented range")
    minimum, maximum = limits
    for value in (minimum, maximum):
        chopper.frequency = value
        assert chopper.frequency == value
    for value in (minimum - 1, maximum + 1):
        # Both drivers reject before writing; see test_hardware for the
        # controller's own range check.
        with pytest.raises(ValueError, match="frequency must be from"):
            chopper.frequency = value
    assert chopper.frequency == maximum
