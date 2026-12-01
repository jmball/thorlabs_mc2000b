"""Hardware-only checks that run the motor. Requires ``--resource-name``.

The installed physical blade must match the controller's blade setting.
"""

from __future__ import annotations

import time

import pytest

from thorlabs_mc2000b import ReferenceOutputMode

pytestmark = pytest.mark.hardware

SPIN_FREQUENCY_HZ = 100.0  # within the range of every blade except MC1F2/MC1F2P10
LOCK_TIMEOUT_S = 20.0


def test_brief_spin_reaches_target_frequency_and_stops(chopper):
    blade = chopper.blade
    if blade.name in ("MC1F2", "MC1F2P10"):
        pytest.skip("Spin frequency exceeds this blade's 4-200 Hz range margin")
    internal = next(
        mode
        for mode in chopper.available_reference_input_modes
        if mode.name.startswith("INTERNAL")
    )
    chopper.reference_input_mode = internal
    if ReferenceOutputMode.ACTUAL in chopper.available_reference_output_modes:
        chopper.reference_output_mode = ReferenceOutputMode.ACTUAL
    chopper.frequency = SPIN_FREQUENCY_HZ

    chopper.enable = True
    try:
        assert chopper.enable is True
        deadline = time.monotonic() + LOCK_TIMEOUT_S
        readings = []
        while time.monotonic() < deadline:
            readings.append(chopper.reference_output_frequency)
            if readings[-1] == pytest.approx(SPIN_FREQUENCY_HZ, rel=0.02):
                break
            time.sleep(0.5)
        assert readings[-1] == pytest.approx(SPIN_FREQUENCY_HZ, rel=0.02), readings
    finally:
        chopper.enable = False
    assert chopper.enable is False


def test_controller_enforces_documented_frequency_range(chopper):
    # Bypasses the driver's local check so the controller's own limits are
    # compared with Blade.frequency_range.
    limits = chopper.blade.frequency_range
    if limits is None:
        pytest.skip(f"{chopper.blade_name} has no single documented range")
    minimum, maximum = limits
    for value in (minimum, maximum):
        chopper._write(f"freq={value}")
        assert chopper.frequency == value
    for value in (minimum - 1, maximum + 1):
        with pytest.raises(RuntimeError, match="CMD_ARG_RANGE_ERR"):
            chopper._write(f"freq={value}")
    assert chopper.frequency == maximum
