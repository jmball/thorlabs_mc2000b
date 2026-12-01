from __future__ import annotations

import inspect
import math

import pytest
import pyvisa

from thorlabs_mc2000b import (
    MC2000B,
    Blade,
    ReferenceInputMode,
    ReferenceOutputMode,
    VirtualMC2000B,
    mc2000b,
)


class FakeResource:
    """Reproduce firmware 4.16 wire framing: ``<echo>\\r[<reply>\\r]> ``."""

    def __init__(self, response: str = "", responses: dict[str, str] | None = None):
        self.response = response
        self.responses = responses or {}
        self.commands: list[str] = []
        self.closed = False
        self.pending = ""

    def write(self, command: str) -> None:
        self.commands.append(command)
        reply = self.responses.get(command, self.response)
        self.pending += command + "\r" + (reply + "\r" if reply else "") + "> "

    def read(self) -> str:
        """Read through the next ``>`` and drop it, as PyVISA does."""
        message, found, self.pending = self.pending.partition(">")
        if not found:
            self.pending = message
            raise pyvisa.errors.VisaIOError(pyvisa.constants.StatusCode.error_timeout)
        return message

    def close(self) -> None:
        self.closed = True


class FakeSerial(FakeResource):
    pass


class FakeManager:
    def __init__(self, resource):
        self.resource = resource
        self.opened = None

    def open_resource(self, name, **kwargs):
        self.opened = (name, kwargs)
        return self.resource


def test_connect_signature():
    assert str(inspect.signature(MC2000B.connect)) == (
        "(self, resource_name: 'str', *, resource_manager: 'pyvisa.ResourceManager | None' = None, "
        "**resource_kwargs: 'Any') -> 'None'"
    )


def test_connect_sets_documented_serial_framing_and_default_timeout(monkeypatch):
    monkeypatch.setattr(mc2000b, "MessageBasedResource", FakeResource)
    monkeypatch.setattr(mc2000b, "SerialInstrument", FakeSerial)
    resource = FakeSerial(responses={"id?": "MC2000B 2.1", "verbose=0": ""})
    manager = FakeManager(resource)
    device = MC2000B()
    assert not device.connected

    device.connect("ASRL4::INSTR", resource_manager=manager)

    assert device.connected
    assert manager.opened == ("ASRL4::INSTR", {"timeout": 2000})
    assert resource.encoding == "ASCII"
    assert resource.write_termination == "\r"
    assert resource.read_termination == ">"
    assert resource.baud_rate == 115200
    assert resource.data_bits == 8
    assert resource.parity == mc2000b.constants.Parity.none
    assert resource.stop_bits == mc2000b.constants.StopBits.one
    assert resource.flow_control == mc2000b.constants.ControlFlow.none
    assert resource.end_input == mc2000b.constants.SerialTermination.termination_char
    assert resource.end_output == mc2000b.constants.SerialTermination.none
    assert resource.commands == ["id?", "verbose=0"]
    assert device.identity == "MC2000B 2.1"
    device.disconnect()
    assert not device.connected
    assert resource.closed


def test_queries_properties_and_setters_use_documented_commands():
    resource = FakeResource(responses={"freq?": "125.5", "nharmonic=3": ""})
    device = MC2000B()
    device._instr = resource

    assert device.frequency == 125.5
    device.harmonic_multiplier = 3
    assert resource.commands == ["freq?", "nharmonic=3"]


def test_numeric_getters_use_native_float_and_integer_conversion():
    resource = FakeResource(
        responses={
            "freq?": "125.5",
            "blade?": "3",
            "enable?": "2",
        }
    )
    device = MC2000B()
    device._instr = resource

    assert device.frequency == 125.5
    assert device.blade is Blade.MC1F30
    assert device.enable is True
    assert resource.commands == ["freq?", "blade?", "enable?"]


@pytest.mark.parametrize(
    ("command", "property_name"),
    [
        ("freq?", "frequency"),
        ("blade?", "blade"),
    ],
)
def test_nonnumeric_getter_responses_raise_native_value_error(command, property_name):
    device = MC2000B()
    device._instr = FakeResource(responses={command: "not a number"})

    with pytest.raises(ValueError):
        getattr(device, property_name)


def test_numeric_getter_still_reports_instrument_errors():
    device = MC2000B()
    device._instr = FakeResource(responses={"freq?": "Command error> CMD_NOT_DEFINED"})

    with pytest.raises(RuntimeError, match="Command error> CMD_NOT_DEFINED"):
        _ = device.frequency


def test_commands_and_identity_are_read_only_properties():
    resource = FakeResource(
        responses={
            "id?": "MC2000B 2.1",
            "?": "Commands: freq?, blade?",
        }
    )
    device = MC2000B()
    device._instr = resource

    assert device.identity == "MC2000B 2.1"
    assert device.commands == "Commands: freq?, blade?"
    assert resource.commands == ["id?", "?"]
    with pytest.raises(AttributeError):
        device.identity = "other"
    with pytest.raises(AttributeError):
        device.commands = "other"


@pytest.mark.parametrize(("index", "name"), [(0, "MC1F2"), (14, "MC2F5360")])
def test_blade_name_is_derived_from_blade_property(index, name):
    resource = FakeResource(responses={"blade?": str(index)})
    device = MC2000B()
    device._instr = resource

    assert device.blade_name == name
    assert resource.commands == ["blade?"]
    with pytest.raises(AttributeError):
        device.blade_name = "other"


def test_blade_name_rejects_invalid_index_returned_by_controller():
    resource = FakeResource(responses={"blade?": "15"})
    device = MC2000B()
    device._instr = resource

    with pytest.raises(
        RuntimeError, match="Invalid blade index returned by MC2000B: 15"
    ):
        _ = device.blade_name
    assert resource.commands == ["blade?"]


def test_device_error_is_reported_without_driver_context():
    resource = FakeResource(responses={"blade=3": "Command error> CMD_FAIL"})
    device = MC2000B()
    device._instr = resource

    with pytest.raises(RuntimeError) as error:
        device.blade = 3
    assert str(error.value) == "Command error> CMD_FAIL"


class WireResource(FakeResource):
    """Replay raw bytes captured from firmware 4.16 after each write."""

    def __init__(self, wire: dict[str, str]):
        super().__init__()
        self.wire = wire

    def write(self, command: str) -> None:
        self.commands.append(command)
        self.pending += self.wire[command]


def test_echoed_frames_with_embedded_error_prompt_stay_aligned():
    # Byte sequences observed from an MC2000B running firmware 4.16.
    resource = WireResource(
        {
            "freq?": "freq?\r281\r> ",
            "bogus?": "bogus?\rCommand error> CMD_NOT_DEFINED\r> ",
            "verbose=0": "verbose=0\r> ",
            "blade?": "blade?\r1\r> ",
        }
    )
    device = MC2000B()
    device._instr = resource

    assert device.frequency == 281.0
    with pytest.raises(RuntimeError, match=r"^Command error> CMD_NOT_DEFINED$"):
        device._query("bogus?")
    device.verbose = False
    assert device.blade is Blade.MC1F10
    assert resource.pending == " "


def test_next_command_waits_for_write_settle_time_even_after_rejection(monkeypatch):
    clock = [100.0]
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(mc2000b.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(mc2000b.time, "sleep", sleep)
    device = MC2000B()
    device._instr = FakeResource(
        responses={"blade?": "1", "freq?": "150", "ref=1": "Command error> CMD_FAIL"}
    )

    device.frequency = 150
    clock[0] += 0.05
    assert device.frequency == 150.0
    assert sleeps == [pytest.approx(mc2000b.WRITE_SETTLE_S - 0.05)]

    with pytest.raises(RuntimeError, match="CMD_FAIL"):
        device.reference = 1
    _ = device.frequency
    _ = device.frequency  # queries alone impose no delay
    assert sleeps[1:] == [pytest.approx(mc2000b.WRITE_SETTLE_S)]


def test_mismatched_echo_requires_resynchronization():
    device = MC2000B()
    device._instr = WireResource({"freq?": "blade?\r1\r> "})

    with pytest.raises(RuntimeError, match="Unexpected MC2000B response framing"):
        _ = device.frequency


def test_fractional_integer_response_uses_native_int_error():
    device = MC2000B()
    device._instr = FakeResource(responses={"blade?": "3.5"})

    with pytest.raises(ValueError):
        _ = device.blade


def test_parse_response_takes_only_response_and_preserves_error_lines():
    assert (
        str(inspect.signature(MC2000B._parse_response)) == "(response: 'str') -> 'str'"
    )
    with pytest.raises(RuntimeError) as error:
        MC2000B._parse_response("Command error\nOUT_OF_RANGE")
    assert str(error.value) == "Command error\nOUT_OF_RANGE"


def test_setters_reject_non_finite_values_before_io():
    device = MC2000B()
    device._instr = FakeResource()

    with pytest.raises(ValueError, match="finite"):
        device.frequency = float("nan")
    assert device._instr.commands == []


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_float_setter_rejects_non_finite_values_before_io(value):
    device = MC2000B()
    device._instr = FakeResource()

    with pytest.raises(ValueError, match="finite"):
        device.phase = value
    assert device._instr.commands == []


@pytest.mark.parametrize(
    ("property_name", "value", "message"),
    [
        ("phase", -1, "at least 0"),
        ("phase", 361, "at most 360"),
        ("phase", 45.5, "phase must be an integer"),
        ("frequency", 150.37, "frequency must be an integer"),
        ("on_cycle", 25.5, "oncycle must be an integer"),
        ("harmonic_multiplier", 0, "at least 1"),
        ("harmonic_multiplier", 16, "at most 15"),
    ],
)
def test_setters_validate_ranges_and_whole_numbers_before_io(
    property_name, value, message
):
    device = MC2000B()
    device._instr = FakeResource()

    with pytest.raises(ValueError, match=message):
        setattr(device, property_name, value)
    assert device._instr.commands == []


@pytest.mark.parametrize(
    ("property_name", "value"),
    [
        ("blade", 1.5),
        ("harmonic_multiplier", float("inf")),
        ("intensity", 2.5),
    ],
)
def test_integer_setters_reject_fractional_or_non_finite_values_before_io(
    property_name, value
):
    device = MC2000B()
    device._instr = FakeResource()

    message = "finite" if not math.isfinite(value) else "integer"
    with pytest.raises(ValueError, match=message):
        setattr(device, property_name, value)
    assert device._instr.commands == []


def test_numeric_setters_send_plain_integer_digits():
    # Firmware 4.16 rejects "freq=20.0" and "freq=1e2" with CMD_ARG_INVALID.
    resource = FakeResource(responses={"blade?": str(int(Blade.MC1F100))})
    device = MC2000B()
    device._instr = resource

    device.phase = 0
    device.phase = 360.0
    device.blade = 0
    device.blade = 14
    device.frequency = 10000.0
    device.on_cycle = 25.0
    assert resource.commands == [
        "phase=0",
        "phase=360",
        "blade=0",
        "blade=14",
        "blade?",
        "freq=10000",
        "oncycle=25",
    ]


def test_blade_frequency_ranges_follow_manual():
    assert Blade.MC1F10.frequency_range == (20, 1000)
    assert Blade.MC1F100.frequency_range == (200, 10000)
    # Dual-frequency blades lock the outer track to the reference (manual 6.4.3).
    assert Blade.MC2F57B.frequency_range == (14, 700)
    assert Blade.MC2F5360.frequency_range == (120, 6000)
    assert Blade.MC1F10HP.frequency_range is None


@pytest.mark.parametrize(
    ("blade", "value", "expected"),
    [
        (Blade.MC1F10, 150, 150),  # in range
        (Blade.MC1F10, 150.0, 150),  # whole-valued float
        (Blade.MC1F10, 20, 20),  # lower boundary
        (Blade.MC1F10, 1000, 1000),  # upper boundary
        (Blade.MC2F5360, 6000, 6000),  # dual blade uses the outer range
        (Blade.MC1F10HP, 20000, 20000),  # unknown range: whole hertz only
    ],
)
def test_validate_frequency_accepts_whole_hertz_in_range(blade, value, expected):
    result = blade.validate_frequency(value)
    assert result == expected
    assert type(result) is int


@pytest.mark.parametrize(
    ("blade", "value", "message"),
    [
        (Blade.MC1F10, 19, "MC1F10 frequency must be from 20 to 1000 Hz"),
        (Blade.MC1F10, 1001, "MC1F10 frequency must be from 20 to 1000 Hz"),
        (Blade.MC1F2, 0, "MC1F2 frequency must be from 4 to 200 Hz"),
        (Blade.MC1F10, 150.5, "frequency must be an integer"),
        (Blade.MC1F10HP, 100.5, "frequency must be an integer"),
        (Blade.MC1F10, float("nan"), "finite"),
        (Blade.MC1F10HP, float("inf"), "finite"),
    ],
)
def test_validate_frequency_rejects_invalid_values(blade, value, message):
    with pytest.raises(ValueError, match=message):
        blade.validate_frequency(value)


def test_hardware_frequency_setter_checks_queried_blade_before_writing():
    resource = FakeResource(responses={"blade?": "1"})
    device = MC2000B()
    device._instr = resource

    with pytest.raises(ValueError, match="frequency must be an integer"):
        device.frequency = 150.5
    assert resource.commands == []  # whole-hertz check needs no I/O
    with pytest.raises(ValueError, match="from 20 to 1000 Hz"):
        device.frequency = 1001
    assert resource.commands == ["blade?"]  # range checked, nothing written
    device.frequency = 1000
    assert resource.commands == ["blade?", "blade?", "freq=1000"]


def test_controller_range_error_still_surfaces_for_unknown_range():
    resource = FakeResource(
        responses={"blade?": "6", "freq=20000": "Command error> CMD_ARG_RANGE_ERR"}
    )
    device = MC2000B()
    device._instr = resource

    with pytest.raises(RuntimeError, match=r"^Command error> CMD_ARG_RANGE_ERR$"):
        device.frequency = 20000
    assert resource.commands == ["blade?", "freq=20000"]


@pytest.mark.parametrize(
    ("blade", "value"),
    [
        (Blade.MC1F10, 150),
        (Blade.MC1F10, 20),
        (Blade.MC1F10, 1000),
        (Blade.MC1F10, 19),
        (Blade.MC1F10, 1001),
        (Blade.MC1F10, 150.5),
        (Blade.MC1F10, float("nan")),
        (Blade.MC2F47, 700),
        (Blade.MC2F47, 701),
        (Blade.MC1F10HP, 20000),
    ],
)
def test_frequency_setter_parity_between_hardware_and_virtual(blade, value):
    def outcome(device):
        try:
            device.frequency = value
        except ValueError as error:
            return "ValueError", str(error)
        return "accepted", None

    hardware = MC2000B()
    resource = FakeResource(responses={"blade?": str(int(blade))})
    hardware._instr = resource
    virtual = VirtualMC2000B()
    virtual.connect("virtual")
    virtual.blade = blade

    result = outcome(hardware)
    assert outcome(virtual) == result
    if result[0] == "accepted":
        assert resource.commands[-1] == f"freq={int(value)}"
        assert virtual.frequency == float(value)
    else:
        assert not any(command.startswith("freq=") for command in resource.commands)


def test_blade_enum_and_geometry_match_documented_indices_and_tracks():
    assert [blade.value for blade in Blade] == list(range(15))
    assert Blade.MC1F2.geometry.inner_slots == 2
    assert Blade.MC1F2.geometry.outer_slots == 100
    assert Blade.MC1F10HP.geometry.inner_slots == 10
    assert Blade.MC1F10HP.geometry.outer_slots == 100
    assert Blade.MC2F5360.geometry.inner_slots == 53
    assert Blade.MC2F5360.geometry.outer_slots == 60
    assert Blade.MC1F10.geometry.slots == 10
    assert Blade.MC1F2P10.geometry == mc2000b.BladeGeometry()


@pytest.mark.parametrize(
    ("blade", "inner", "outer", "slots"),
    [
        (Blade.MC1F2, 2, 100, None),
        (Blade.MC1F10, None, None, 10),
        (Blade.MC1F15, None, None, 15),
        (Blade.MC1F30, None, None, 30),
        (Blade.MC1F60, None, None, 60),
        (Blade.MC1F100, None, None, 100),
        (Blade.MC1F10HP, 10, 100, None),
        (Blade.MC1F2P10, None, None, None),
        (Blade.MC1F6P10, None, None, 6),
        (Blade.MC1F10A, None, None, 10),
        (Blade.MC2F330, 3, 30, None),
        (Blade.MC2F47, 4, 7, None),
        (Blade.MC2F57B, 5, 7, None),
        (Blade.MC2F860, 8, 60, None),
        (Blade.MC2F5360, 53, 60, None),
    ],
)
def test_documented_geometry_for_every_blade(blade, inner, outer, slots):
    geometry = blade.geometry
    assert (geometry.inner_slots, geometry.outer_slots, geometry.slots) == (
        inner,
        outer,
        slots,
    )


def test_blade_specific_named_modes_map_to_wire_indices():
    resource = FakeResource(
        responses={
            "blade?": "6",
            "ref?": "3",
            "output?": "2",
        }
    )
    device = MC2000B()
    device._instr = resource

    assert device.available_reference_input_modes == (
        ReferenceInputMode.INTERNAL_OUTER,
        ReferenceInputMode.INTERNAL_INNER,
        ReferenceInputMode.EXTERNAL_OUTER,
        ReferenceInputMode.EXTERNAL_INNER,
    )
    assert device.reference_input_mode is ReferenceInputMode.EXTERNAL_INNER
    assert device.reference_output_mode is ReferenceOutputMode.INNER
    assert resource.commands == ["blade?", "blade?", "ref?", "blade?", "output?"]

    resource.commands.clear()
    device.reference_input_mode = ReferenceInputMode.INTERNAL_INNER
    device.reference_output_mode = ReferenceOutputMode.OUTER
    assert resource.commands == ["blade?", "ref=1", "blade?", "output=1"]


def test_single_blade_named_reference_modes_use_blade_specific_choices():
    resource = FakeResource(responses={"blade?": "1", "ref?": "1", "output?": "1"})
    device = MC2000B()
    device._instr = resource

    assert device.available_reference_input_modes == (
        ReferenceInputMode.INTERNAL,
        ReferenceInputMode.EXTERNAL,
    )
    assert device.available_reference_output_modes == (
        ReferenceOutputMode.TARGET,
        ReferenceOutputMode.ACTUAL,
    )
    assert device.reference_input_mode is ReferenceInputMode.EXTERNAL
    assert device.reference_output_mode is ReferenceOutputMode.ACTUAL


def test_dual_blade_sum_and_difference_modes_round_trip_to_wire_indices():
    resource = FakeResource(responses={"blade?": "10", "output?": "4"})
    device = MC2000B()
    device._instr = resource

    device.reference_output_mode = ReferenceOutputMode.SUM
    device.reference_output_mode = ReferenceOutputMode.DIFFERENCE
    assert resource.commands == ["blade?", "output=3", "blade?", "output=4"]

    resource.commands.clear()
    assert device.reference_output_mode is ReferenceOutputMode.DIFFERENCE
    assert resource.commands == ["blade?", "output?"]


def test_unavailable_output_mode_is_rejected_without_setting_io():
    resource = FakeResource(responses={"blade?": "10"})
    device = MC2000B()
    device._instr = resource

    with pytest.raises(ValueError, match="ACTUAL is not available"):
        device.reference_output_mode = ReferenceOutputMode.ACTUAL
    assert resource.commands == ["blade?"]


@pytest.mark.parametrize(
    ("blade", "input_modes", "output_modes"),
    [
        (Blade.MC1F2, "precision", "precision"),
        (Blade.MC1F10, "single", "single"),
        (Blade.MC1F15, "single", "single"),
        (Blade.MC1F30, "single", "single"),
        (Blade.MC1F60, "single", "single"),
        (Blade.MC1F100, "single", "single"),
        (Blade.MC1F10HP, "precision", "precision"),
        (Blade.MC1F2P10, "precision", "precision"),
        (Blade.MC1F6P10, "single", "single"),
        (Blade.MC1F10A, "single", "single"),
        (Blade.MC2F330, "single", "dual"),
        (Blade.MC2F47, "single", "dual"),
        (Blade.MC2F57B, "single", "dual"),
        (Blade.MC2F860, "single", "dual"),
        (Blade.MC2F5360, "single", "dual"),
    ],
)
def test_available_reference_modes_for_every_blade(blade, input_modes, output_modes):
    expected_input = {
        "single": (ReferenceInputMode.INTERNAL, ReferenceInputMode.EXTERNAL),
        "precision": (
            ReferenceInputMode.INTERNAL_OUTER,
            ReferenceInputMode.INTERNAL_INNER,
            ReferenceInputMode.EXTERNAL_OUTER,
            ReferenceInputMode.EXTERNAL_INNER,
        ),
    }[input_modes]
    expected_output = {
        "single": (ReferenceOutputMode.TARGET, ReferenceOutputMode.ACTUAL),
        "precision": (
            ReferenceOutputMode.TARGET,
            ReferenceOutputMode.OUTER,
            ReferenceOutputMode.INNER,
        ),
        "dual": (
            ReferenceOutputMode.TARGET,
            ReferenceOutputMode.OUTER,
            ReferenceOutputMode.INNER,
            ReferenceOutputMode.SUM,
            ReferenceOutputMode.DIFFERENCE,
        ),
    }[output_modes]
    assert blade.reference_input_modes == expected_input
    assert blade.reference_output_modes == expected_output


@pytest.mark.parametrize(
    ("property_name", "response", "error_message"),
    [
        ("reference_input_mode", "-1", "reference input index -1"),
        ("reference_output_mode", "-1", "reference output index -1"),
    ],
)
def test_semantic_mode_getters_reject_negative_wire_indices(
    property_name, response, error_message
):
    resource = FakeResource(
        responses={"blade?": "1", "ref?": response, "output?": response}
    )
    device = MC2000B()
    device._instr = resource

    with pytest.raises(RuntimeError, match=error_message):
        getattr(device, property_name)


def test_unavailable_semantic_mode_is_rejected_without_setting_io():
    resource = FakeResource(responses={"blade?": "1"})
    device = MC2000B()
    device._instr = resource

    with pytest.raises(ValueError, match="INTERNAL_INNER is not available"):
        device.reference_input_mode = ReferenceInputMode.INTERNAL_INNER
    assert resource.commands == ["blade?"]


def test_failed_setup_closes_opened_resource(monkeypatch):
    class InvalidResource:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    resource = InvalidResource()
    monkeypatch.setattr(mc2000b, "MessageBasedResource", FakeResource)

    class Manager:
        def open_resource(self, name, **kwargs):
            return resource

    device = MC2000B()
    with pytest.raises(TypeError, match="message-based"):
        device.connect("ASRL1::INSTR", resource_manager=Manager())

    assert not device.connected
    assert device._instr is None
    assert resource.closed


@pytest.mark.parametrize(
    ("responses", "error"),
    [
        ({"id?": "wrong model"}, "Unexpected MC2000B identification response"),
        (
            {"id?": "MC2000B 2.1", "verbose=0": "Command error> CMD_FAIL"},
            "Command error> CMD_FAIL",
        ),
    ],
)
def test_failed_identity_or_verbose_setup_closes_resource_and_stays_disconnected(
    monkeypatch, responses, error
):
    monkeypatch.setattr(mc2000b, "MessageBasedResource", FakeResource)
    resource = FakeResource(responses=responses)
    device = MC2000B()

    with pytest.raises(RuntimeError, match=error):
        device.connect("ASRL1::INSTR", resource_manager=FakeManager(resource))

    assert not device.connected
    assert resource.closed
    assert device._instr is None
    with pytest.raises(RuntimeError, match="not connected"):
        _ = device.frequency

    replacement = FakeResource(responses={"id?": "MC2000B 2.2"})
    device.connect("ASRL2::INSTR", resource_manager=FakeManager(replacement))
    assert device.connected
    assert device.identity == "MC2000B 2.2"
    device.disconnect()
    assert not device.connected


def test_operations_fail_when_disconnected():
    with pytest.raises(RuntimeError, match="not connected"):
        _ = MC2000B().frequency
