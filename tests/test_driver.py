from __future__ import annotations

import inspect
import math

import pytest

from thorlabs_mc2000b import MC2000B, mc2000b


class FakeResource:
    def __init__(self, response: str = "", responses: dict[str, str] | None = None):
        self.response = response
        self.responses = responses or {}
        self.commands: list[str] = []
        self.closed = False

    def query(self, command: str) -> str:
        self.commands.append(command)
        return self.responses.get(command, self.response)

    def read(self) -> str:
        return ">"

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

    device.connect("ASRL4::INSTR", resource_manager=manager)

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
    assert device.blade == 3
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
    device._instr = FakeResource(responses={"freq?": "Command error BAD_QUERY"})

    with pytest.raises(RuntimeError, match="Command error BAD_QUERY"):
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
    resource = FakeResource(responses={"blade=3": "Command error OUT_OF_RANGE"})
    device = MC2000B()
    device._instr = resource

    with pytest.raises(RuntimeError) as error:
        device.blade = 3
    assert str(error.value) == "Command error OUT_OF_RANGE"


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
        ("phase", -0.1, "at least 0"),
        ("phase", 360.1, "at most 360"),
        ("harmonic_multiplier", 0, "at least 1"),
        ("harmonic_multiplier", 16, "at most 15"),
    ],
)
def test_setters_validate_ranges_before_io(property_name, value, message):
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


def test_numeric_setter_boundaries_are_accepted_with_existing_formatting():
    resource = FakeResource()
    device = MC2000B()
    device._instr = resource

    device.phase = 0
    device.phase = 360
    device.blade = 0
    device.blade = 14
    assert resource.commands == ["phase=0", "phase=360", "blade=0", "blade=14"]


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
    assert device._instr is None
    assert resource.closed


@pytest.mark.parametrize(
    ("responses", "error"),
    [
        ({"id?": "wrong model"}, "Unexpected MC2000B identification response"),
        (
            {"id?": "MC2000B 2.1", "verbose=0": "Command error BAD_VERBOSE"},
            "Command error BAD_VERBOSE",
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

    assert resource.closed
    assert device._instr is None
    with pytest.raises(RuntimeError, match="not connected"):
        _ = device.frequency

    replacement = FakeResource(responses={"id?": "MC2000B 2.2"})
    device.connect("ASRL2::INSTR", resource_manager=FakeManager(replacement))
    assert device.identity == "MC2000B 2.2"
    device.disconnect()


def test_operations_fail_when_disconnected():
    with pytest.raises(RuntimeError, match="not connected"):
        _ = MC2000B().frequency
