"""Select the virtual driver by default, or an MC2000B with ``--resource-name``.

Hardware runs stop the motor before each test and restore every changed
setting, including the original enable state, afterwards. Run them
sequentially against a single controller.
"""

from __future__ import annotations

from contextlib import closing

import pytest
import pyvisa

from thorlabs_mc2000b import MC2000B, VirtualMC2000B

# Restored in this order: mode indices before the settings that depend on them,
# and the motor state last. The blade type is never changed by the tests.
_RESTORED_SETTINGS = (
    "reference",
    "reference_output",
    "frequency",
    "phase",
    "harmonic_multiplier",
    "harmonic_divider",
    "on_cycle",
    "intensity",
    "verbose",
)


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("mc2000b hardware")
    group.addoption(
        "--resource-name",
        default=None,
        help='Run against an MC2000B at this VISA resource, e.g. "ASRL/dev/ttyUSB0::INSTR"',
    )
    group.addoption(
        "--visa-timeout",
        type=int,
        default=2000,
        help="VISA timeout in ms for hardware runs",
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    if config.getoption("--resource-name"):
        return
    skip = pytest.mark.skip(reason="needs --resource-name for an MC2000B")
    for item in items:
        if "hardware" in item.keywords:
            item.add_marker(skip)


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "hardware: needs a real MC2000B selected with --resource-name"
    )


@pytest.fixture(scope="session")
def _session_chopper(request: pytest.FixtureRequest):
    resource_name = request.config.getoption("--resource-name")
    if resource_name is None:
        with VirtualMC2000B() as device:
            device.connect("virtual")
            yield device
        return
    with closing(pyvisa.ResourceManager("@py")) as manager, MC2000B() as device:
        device.connect(
            resource_name,
            resource_manager=manager,
            timeout=request.config.getoption("--visa-timeout"),
        )
        yield device


@pytest.fixture
def chopper(_session_chopper):
    """Stopped chopper whose original settings are restored after the test."""
    device = _session_chopper
    blade = device.blade
    enable = device.enable
    saved = {name: getattr(device, name) for name in _RESTORED_SETTINGS}
    device.enable = False
    yield device

    failures = []

    def restore(name, value):
        try:
            if getattr(device, name) != value:
                setattr(device, name, value)
        except Exception as error:  # report every failure, not only the first
            failures.append(f"{name}={value!r}: {error!r}")

    restore("enable", False)
    if device.blade != blade:
        failures.append(f"blade changed from {blade.name}; not restored")
    for name, value in saved.items():
        restore(name, value)
    restore("enable", enable)
    if failures:
        pytest.fail("Failed to restore MC2000B settings: " + "; ".join(failures))
