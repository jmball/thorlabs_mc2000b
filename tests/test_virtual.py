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


def test_public_properties_and_callable_signatures_match_hardware():
    public = {
        name
        for name, member in vars(MC2000B).items()
        if isinstance(member, property)
        or (callable(member) and not name.startswith("_"))
    }
    virtual_public = {
        name
        for name, member in vars(VirtualMC2000B).items()
        if isinstance(member, property)
        or (callable(member) and not name.startswith("_"))
    }
    assert virtual_public == public
    for name in ("__init__", "connect", "disconnect", "restore_defaults", "__exit__"):
        assert inspect.signature(getattr(VirtualMC2000B, name)) == inspect.signature(
            getattr(MC2000B, name)
        )
    for name in public:
        hardware = getattr(MC2000B, name)
        virtual = getattr(VirtualMC2000B, name)
        if isinstance(hardware, property):
            assert isinstance(virtual, property)
            assert (hardware.fget is None) == (virtual.fget is None)
            assert (hardware.fset is None) == (virtual.fset is None)
            if hardware.fget is not None:
                assert inspect.signature(virtual.fget) == inspect.signature(
                    hardware.fget
                )
            if hardware.fset is not None:
                assert inspect.signature(virtual.fset) == inspect.signature(
                    hardware.fset
                )
    hardware_enter = inspect.signature(MC2000B.__enter__)
    virtual_enter = inspect.signature(VirtualMC2000B.__enter__)
    assert hardware_enter.parameters == virtual_enter.parameters
    assert hardware_enter.return_annotation == "MC2000B"
    assert virtual_enter.return_annotation == "VirtualMC2000B"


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
        device.frequency = 125.12345678
        device.enable = True
    assert not device.connected
    device.disconnect()
    device.connect("still-not-a-resource")
    assert device.frequency == 125.123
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
        device.phase = 360.1
    with pytest.raises(ValueError, match="integer"):
        device.intensity = 2.5


def test_virtual_readbacks_and_restore_preset():
    device = VirtualMC2000B()
    device.connect("virtual")
    device.frequency = 250
    assert device.input_frequency == 0
    assert device.reference_output_frequency == 250
    device.blade = Blade.MC1F10
    device.reference_input_mode = ReferenceInputMode.EXTERNAL
    assert device.reference_output_frequency == 0
    device.enable = True
    assert device.restore_defaults() == ""
    assert device.frequency == 100
    assert device.blade is Blade.MC1F2
    assert device.enable is False
    assert "freq?" in device.commands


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
        ("frequency", 321.125, 321.125),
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
