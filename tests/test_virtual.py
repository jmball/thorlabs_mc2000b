from __future__ import annotations

import inspect

import pytest

from thorlabs_mc2000b import (
    MC2000B,
    Blade,
    ReferenceInputMode,
    ReferenceOutputMode,
    VirtualMC2000B,
)

_LIFECYCLE_DUNDERS = {"__init__", "__enter__", "__exit__"}


def _public_members(driver_type):
    """Return public properties and callables declared on the driver hierarchy."""
    effective_names = set()
    for base in reversed(driver_type.__mro__[:-1]):
        effective_names.update(vars(base))
    members = {}
    for name in effective_names:
        if name.startswith("_") and name not in _LIFECYCLE_DUNDERS:
            continue
        member = getattr(driver_type, name)
        if isinstance(member, property) or callable(member):
            members[name] = member
    return members


def _assert_driver_api_parity(hardware_type, virtual_type):
    hardware_members = _public_members(hardware_type)
    virtual_members = _public_members(virtual_type)
    assert virtual_members.keys() == hardware_members.keys()

    for name, hardware in hardware_members.items():
        virtual = virtual_members[name]
        assert isinstance(virtual, property) == isinstance(hardware, property), name
        if isinstance(hardware, property):
            assert (hardware.fget is None) == (virtual.fget is None), name
            assert (hardware.fset is None) == (virtual.fset is None), name
            for accessor in ("fget", "fset"):
                hardware_accessor = getattr(hardware, accessor)
                virtual_accessor = getattr(virtual, accessor)
                if hardware_accessor is not None:
                    assert inspect.signature(virtual_accessor) == inspect.signature(
                        hardware_accessor
                    ), f"{name}.{accessor} signature differs"
        else:
            hardware_signature = inspect.signature(hardware)
            virtual_signature = inspect.signature(virtual)
            if name == "__enter__":
                # Both enter methods return their concrete driver type by design.
                assert virtual_signature.parameters == hardware_signature.parameters
                assert virtual_signature.return_annotation in {
                    virtual_type,
                    virtual_type.__name__,
                }
                assert hardware_signature.return_annotation in {
                    hardware_type,
                    hardware_type.__name__,
                }
            else:
                assert virtual_signature == hardware_signature, name


def test_public_properties_and_callable_signatures_match_hardware():
    _assert_driver_api_parity(MC2000B, VirtualMC2000B)


def test_api_parity_detects_new_hardware_method_and_signature_mismatch():
    class Hardware:
        def existing(self, value: int) -> None:
            pass

        def newly_added(self, value: str) -> None:
            pass

    class VirtualMissing:
        def existing(self, value: int) -> None:
            pass

    with pytest.raises(AssertionError):
        _assert_driver_api_parity(Hardware, VirtualMissing)

    class VirtualMismatched:
        def existing(self, value: int) -> None:
            pass

        def newly_added(self, value: int) -> None:
            pass

    with pytest.raises(AssertionError):
        _assert_driver_api_parity(Hardware, VirtualMismatched)

    class HardwareBase:
        def inherited(self) -> None:
            pass

    class HardwareWithInherited(HardwareBase):
        pass

    class VirtualHidingInherited(HardwareBase):
        inherited = None

    with pytest.raises(AssertionError):
        _assert_driver_api_parity(HardwareWithInherited, VirtualHidingInherited)


def test_virtual_lifecycle_state_persistence_and_no_implicit_context_connect():
    device = VirtualMC2000B()
    assert not device.connected
    with pytest.raises(RuntimeError, match="not connected"):
        _ = device.frequency
    with device as entered:
        assert entered is device
        assert not device.connected
        device.connect("not-a-real-resource", timeout=1)
        assert device.connected
        assert device.verbose is False
        device.frequency = 125.0
        device.enable = True
    assert not device.connected
    device.disconnect()
    device.connect("still-not-a-resource")
    assert device.frequency == 125.0
    assert device.enable is True
    with pytest.raises(RuntimeError, match="Already connected"):
        device.connect("another")
    device.disconnect()


def test_virtual_settings_validation_and_blade_named_modes():
    device = VirtualMC2000B()
    device.connect("virtual")
    device.blade = Blade.MC2F330
    device.reference_output_mode = ReferenceOutputMode.DIFFERENCE
    assert device.reference_output_mode is ReferenceOutputMode.DIFFERENCE
    device.blade = Blade.MC1F10
    device.reference_input_mode = ReferenceInputMode.EXTERNAL
    assert device.reference_input_mode is ReferenceInputMode.EXTERNAL
    with pytest.raises(ValueError, match="not available"):
        device.reference_output_mode = ReferenceOutputMode.SUM
    with pytest.raises(ValueError, match="at most 360"):
        device.phase = 361
    with pytest.raises(ValueError, match="phase must be an integer"):
        device.phase = 45.5
    with pytest.raises(ValueError, match="integer"):
        device.intensity = 2.5


def test_virtual_readbacks_and_restore_preset():
    device = VirtualMC2000B()
    device.connect("virtual")
    device.blade = Blade.MC1F10
    device.frequency = 250
    assert device.input_frequency == 100  # held from the preset frequency
    assert device.reference_output_frequency == 0
    device.enable = True
    assert device.input_frequency == 250
    assert device.reference_output_frequency == 250
    device.enable = False
    device.frequency = 300
    assert device.input_frequency == 250
    device.reference_input_mode = ReferenceInputMode.EXTERNAL
    device.enable = True
    assert device.input_frequency == 0
    assert device.reference_output_frequency == 0
    assert device.restore_defaults() == ""
    assert device.frequency == 100
    assert device.blade is Blade.MC1F2
    assert device.enable is False
    assert "freq?" in device.commands


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("reference", 0),
        ("reference_output", 0),
        ("reference_input_mode", ReferenceInputMode.INTERNAL_INNER),
        ("reference_output_mode", ReferenceOutputMode.INNER),
    ],
)
def test_virtual_rejects_reference_mode_changes_while_enabled(name, value):
    # Firmware 4.16 rejects these even when the value is unchanged.
    device = VirtualMC2000B()
    device.connect("virtual")
    device.enable = True
    with pytest.raises(RuntimeError, match=r"^Command error> CMD_FAIL$"):
        setattr(device, name, value)
    assert (device.reference, device.reference_output) == (0, 0)
    with pytest.raises(ValueError, match="at most 3"):
        device.reference = 4  # local validation still happens first
    device.enable = False
    setattr(device, name, value)


def test_virtual_frequency_follows_blade_range():
    device = VirtualMC2000B()
    device.connect("virtual")
    device.blade = Blade.MC1F10
    device.frequency = 20
    device.frequency = 1000
    for value in (19, 1001):
        with pytest.raises(
            ValueError, match="MC1F10 frequency must be from 20 to 1000 Hz"
        ):
            device.frequency = value
    assert device.frequency == 1000.0
    device.blade = Blade.MC1F10HP  # range unknown, so not checked
    device.frequency = 5000
    assert device.frequency == 5000.0


def test_virtual_raw_reference_indices_are_preserved_across_blade_changes():
    device = VirtualMC2000B()
    device.connect("virtual")
    device.reference = 3
    device.blade = Blade.MC1F10
    with pytest.raises(RuntimeError, match="Invalid reference input index 3"):
        _ = device.reference_input_mode


def test_virtual_connect_warns_for_driver_managed_options():
    device = VirtualMC2000B()
    with pytest.warns(UserWarning, match="Ignoring driver-managed resource options"):
        device.connect("virtual", read_termination="wrong")


def test_virtual_connect_never_opens_or_closes_a_resource(monkeypatch):
    class PoisonManager:
        def open_resource(self, *args, **kwargs):
            raise AssertionError("virtual connect opened a physical resource")

        def close(self):
            raise AssertionError("virtual disconnect closed the supplied manager")

    device = VirtualMC2000B()
    manager = PoisonManager()
    import thorlabs_mc2000b.virtual as virtual_module

    def fail_default_manager():
        raise AssertionError("virtual connect created a default VISA manager")

    monkeypatch.setattr(virtual_module.pyvisa, "ResourceManager", fail_default_manager)
    device.connect("not-a-resource", resource_manager=manager, timeout=12)
    device.disconnect()
    device.connect("virtual-with-default-manager")
    device.disconnect()


def test_all_read_operations_fail_disconnected_and_readonly_properties_reject_set():
    device = VirtualMC2000B()
    names = (
        "commands",
        "identity",
        "frequency",
        "reference_output_frequency",
        "blade",
        "blade_name",
        "harmonic_multiplier",
        "harmonic_divider",
        "phase",
        "enable",
        "reference",
        "available_reference_input_modes",
        "reference_input_mode",
        "reference_output",
        "available_reference_output_modes",
        "reference_output_mode",
        "on_cycle",
        "intensity",
        "input_frequency",
        "verbose",
    )
    for name in names:
        with pytest.raises(RuntimeError, match="not connected"):
            getattr(device, name)
    readonly = (
        "connected",
        "commands",
        "identity",
        "reference_output_frequency",
        "blade_name",
        "available_reference_input_modes",
        "available_reference_output_modes",
        "input_frequency",
    )
    for name in readonly:
        with pytest.raises(AttributeError):
            setattr(device, name, None)
    with pytest.raises(RuntimeError, match="not connected"):
        device.restore_defaults()


@pytest.mark.parametrize(
    ("name", "value", "error", "message"),
    [
        ("phase", float("inf"), ValueError, "finite"),
        ("phase", 361, ValueError, "at most 360"),
        ("intensity", 2.5, ValueError, "integer"),
        ("frequency", 150.37, ValueError, "integer"),
        ("phase", 45.5, ValueError, "integer"),
        ("on_cycle", 25.5, ValueError, "integer"),
        ("harmonic_multiplier", 0, ValueError, "at least 1"),
        ("enable", "yes", ValueError, "must be True, False, 0, or 1"),
        (
            "reference_input_mode",
            "external",
            TypeError,
            "must be a ReferenceInputMode",
        ),
    ],
)
@pytest.mark.parametrize("driver_type", [MC2000B, VirtualMC2000B])
def test_shared_invalid_inputs_are_checked_before_connection(
    driver_type, name, value, error, message
):
    device = driver_type()
    with pytest.raises(error, match=message):
        setattr(device, name, value)
    assert not device.connected


def test_virtual_context_exit_disconnects_when_body_raises():
    device = VirtualMC2000B()
    with pytest.raises(LookupError, match="caller failure"):
        with device:
            device.connect("virtual")
            raise LookupError("caller failure")
    assert not device.connected


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        ("frequency", 150, 150.0),
        ("phase", 45, 45.0),
        ("blade", 14, Blade.MC2F5360),
        ("harmonic_multiplier", 15, 15),
        ("harmonic_divider", 3, 3),
        ("phase", 360, 360.0),
        ("enable", True, True),
        ("reference", 3, 3),
        ("reference_output", 4, 4),
        ("on_cycle", 1, 1.0),
        ("intensity", 10, 10),
        ("verbose", True, True),
    ],
)
def test_virtual_settings_round_trip(name, value, expected):
    device = VirtualMC2000B()
    device.connect("virtual")
    setattr(device, name, value)
    assert getattr(device, name) == expected
