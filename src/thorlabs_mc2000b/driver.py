"""PyVISA driver for the Thorlabs MC2000B optical chopper."""

from __future__ import annotations

import logging
import math
import warnings
from types import TracebackType
from typing import Any, Final

import pyvisa
from pyvisa import constants
from pyvisa.resources import MessageBasedResource, SerialInstrument

_LOGGER = logging.getLogger(__name__)
ENCODING: Final[str] = "ASCII"
WRITE_TERMINATION: Final[str] = "\r"
READ_TERMINATION: Final[str] = ">"
DEFAULT_TIMEOUT_MS: Final[int] = 2000
_NOT_CONNECTED: Final[str] = "Instrument is not connected"
_FIXED_OPTIONS = frozenset({
    "read_termination", "write_termination", "encoding", "baud_rate",
    "data_bits", "parity", "stop_bits", "flow_control", "end_input",
    "end_output", "resource_pyclass",
})
_BLADES: Final[tuple[str, ...]] = (
    "MC1F2", "MC1F10", "MC1F15", "MC1F30", "MC1F60", "MC1F100",
    "MC1F10HP", "MC1F2P10", "MC1F6P10", "MC1F10A", "MC2F330",
    "MC2F47", "MC2F57B", "MC2F860", "MC2F5360",
)


def _discard_fixed_options(options: dict[str, Any]) -> None:
    fixed = _FIXED_OPTIONS.intersection(options)
    if fixed:
        for name in fixed:
            options.pop(name)
        warnings.warn(
            "Ignoring driver-managed resource options: " + ", ".join(sorted(fixed)),
            UserWarning,
            stacklevel=3,
        )


class MC2000B:
    """Control an MC2000B over its USB virtual serial port.

    Commands are sent as ASCII followed by carriage return. The controller's
    ``>`` prompt terminates each response. A finite timeout of 2000 ms is used
    unless the caller supplies a PyVISA timeout.
    """

    def __init__(self) -> None:
        self._instr: MessageBasedResource | None = None

    def __enter__(self) -> MC2000B:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        try:
            self.disconnect()
        except Exception:
            if exc_type is None:
                raise
            _LOGGER.warning("Failed to disconnect during exception cleanup", exc_info=True)

    def connect(
        self,
        resource_name: str,
        *,
        resource_manager: pyvisa.ResourceManager | None = None,
        **resource_kwargs: Any,
    ) -> None:
        """Open a serial VISA resource and configure the MC2000B protocol.

        Device settings are fixed at 115200 baud, 8 data bits, no parity, one stop
        bit, no flow control, ASCII, CR writes, and ``>`` response framing.

        Parameters
        ----------
        resource_name : str
            VISA resource name, for example ``"ASRL2::INSTR"``.
        resource_manager : pyvisa.ResourceManager or None, optional
            Manager used to open the resource. The driver closes only its
            instrument session.
        **resource_kwargs
            Options forwarded to ``open_resource``, such as ``timeout`` in
            milliseconds. The default timeout is finite (2000 ms).
        """
        if self._instr is not None:
            raise RuntimeError("Already connected; disconnect before reconnecting")
        _discard_fixed_options(resource_kwargs)
        resource_kwargs.setdefault("timeout", DEFAULT_TIMEOUT_MS)
        if resource_manager is None:
            resource_manager = pyvisa.ResourceManager()
        instr = resource_manager.open_resource(resource_name, **resource_kwargs)
        try:
            if not isinstance(instr, MessageBasedResource):
                raise TypeError("The instrument requires a message-based VISA resource")
            instr.encoding = ENCODING
            instr.write_termination = WRITE_TERMINATION
            instr.read_termination = READ_TERMINATION
            if isinstance(instr, SerialInstrument):
                instr.baud_rate = 115200
                instr.data_bits = 8
                instr.parity = constants.Parity.none
                instr.stop_bits = constants.StopBits.one
                instr.flow_control = constants.ControlFlow.none
                instr.end_input = constants.SerialTermination.termination_char
                instr.end_output = constants.SerialTermination.none
                # The firmware leaves a prompt in the input stream at power-up.
                # Drain it before the first request so responses stay aligned.
                try:
                    instr.read()
                except pyvisa.errors.VisaIOError as error:
                    if error.error_code != constants.StatusCode.error_timeout:
                        raise
            # Route setup through the same exchange and property implementations
            # used after connection, so echoes and device errors behave alike.
            self._instr = instr
            _ = self.identity
            self.verbose = False
        except BaseException:
            self._instr = None
            try:
                instr.close()
            except Exception:
                _LOGGER.warning("Failed to close resource after connection setup failed", exc_info=True)
            raise

    def disconnect(self) -> None:
        """Close the instrument session; repeated calls are harmless."""
        instr = self._instr
        self._instr = None
        if instr is not None:
            instr.close()

    @staticmethod
    def _remove_command_echo(command: str, response: str) -> str:
        """Remove an optional command echo from a device response."""
        lines = [line.strip() for line in response.replace("\r", "\n").splitlines()]
        lines = [line for line in lines if line]
        if lines and lines[0].casefold() == command.casefold():
            lines.pop(0)
        return "\n".join(lines)

    @staticmethod
    def _parse_response(response: str) -> str:
        """Validate and return a device response."""
        text = response.strip()
        if "command error" in text.lower() or text.lower().startswith("error"):
            raise RuntimeError(text)
        return text

    @staticmethod
    def _validate_identification(response: str) -> None:
        if "mc2000b" not in response.casefold():
            raise RuntimeError(f"Unexpected MC2000B identification response: {response!r}")

    def _query(self, command: str) -> str:
        if self._instr is None:
            raise RuntimeError(_NOT_CONNECTED)
        response = self._remove_command_echo(command, self._instr.query(command))
        return self._parse_response(response)

    def _write(self, command: str) -> str:
        """Send a command and consume its prompt-terminated acknowledgement."""
        return self._query(command)

    @property
    def commands(self) -> str:
        """Return the controller's command list (read-only)."""
        return self._query("?")

    @property
    def identity(self) -> str:
        """Return the controller model and firmware identification (read-only)."""
        response = self._query("id?")
        self._validate_identification(response)
        return response

    def restore_defaults(self) -> str:
        """Restore factory defaults and return the acknowledgement."""
        return self._write("restore")

    def _get_float(self, command: str) -> float:
        response = self._query(command + "?")
        try:
            value = float(response)
        except ValueError as error:
            raise RuntimeError(f"Invalid numeric response for {command}?: {response!r}") from error
        if not math.isfinite(value):
            raise RuntimeError(f"Non-finite response for {command}?: {response!r}")
        return value

    def _set_float(
        self,
        command: str,
        value: float,
        *,
        minimum: float | None = None,
        maximum: float | None = None,
    ) -> None:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Value must be finite")
        if minimum is not None and number < minimum:
            raise ValueError(f"{command} must be at least {minimum:g}")
        if maximum is not None and number > maximum:
            raise ValueError(f"{command} must be at most {maximum:g}")
        self._write(f"{command}={number:g}")

    def _get_integer(self, command: str) -> int:
        value = self._get_float(command)
        if not value.is_integer():
            raise RuntimeError(f"Invalid integer response for {command}?: {value!r}")
        return int(value)

    def _set_integer(
        self,
        command: str,
        value: int,
        *,
        minimum: int | None = None,
        maximum: int | None = None,
    ) -> None:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Value must be finite")
        if not number.is_integer():
            raise ValueError(f"{command} must be an integer")
        self._set_float(command, number, minimum=minimum, maximum=maximum)

    def _get_flag(self, command: str) -> bool:
        value = self._get_integer(command)
        if value not in (0, 1):
            raise RuntimeError(f"Invalid flag response for {command}?: {value!r}")
        return bool(value)

    def _set_flag(self, command: str, value: bool) -> None:
        if value not in (True, False, 0, 1):
            raise ValueError(f"{command} must be True, False, 0, or 1")
        self._set_integer(command, int(value))

    @property
    def frequency(self) -> float:
        """Internal reference frequency, in Hz."""
        return self._get_float("freq")

    @frequency.setter
    def frequency(self, value: float) -> None:
        self._set_float("freq", value)

    @property
    def reference_output_frequency(self) -> float:
        """Selected reference output frequency, in Hz (read-only)."""
        return self._get_float("refoutfreq")

    @property
    def blade(self) -> int:
        """Selected blade index (0 to 14; see :attr:`blade_name`)."""
        return self._get_integer("blade")

    @blade.setter
    def blade(self, value: int) -> None:
        self._set_integer("blade", value, minimum=0, maximum=14)

    @property
    def blade_name(self) -> str:
        """Product name for the selected blade (read-only)."""
        index = self.blade
        if not 0 <= index < len(_BLADES):
            raise RuntimeError(f"Invalid blade index returned by MC2000B: {index}")
        return _BLADES[index]

    @property
    def harmonic_multiplier(self) -> int:
        """External reference harmonic multiplier (1 to 15)."""
        return self._get_integer("nharmonic")

    @harmonic_multiplier.setter
    def harmonic_multiplier(self, value: int) -> None:
        self._set_integer("nharmonic", value, minimum=1, maximum=15)

    @property
    def harmonic_divider(self) -> int:
        """External reference harmonic divider (1 to 15)."""
        return self._get_integer("dharmonic")

    @harmonic_divider.setter
    def harmonic_divider(self, value: int) -> None:
        self._set_integer("dharmonic", value, minimum=1, maximum=15)

    @property
    def phase(self) -> float:
        """Phase adjustment, in degrees (0 to 360)."""
        return self._get_float("phase")

    @phase.setter
    def phase(self, value: float) -> None:
        self._set_float("phase", value, minimum=0, maximum=360)

    @property
    def enable(self) -> bool:
        """Whether the chopper is enabled."""
        return self._get_flag("enable")

    @enable.setter
    def enable(self, value: bool) -> None:
        self._set_flag("enable", value)

    @property
    def reference(self) -> int:
        """Blade-dependent reference input mode index."""
        return self._get_integer("ref")

    @reference.setter
    def reference(self, value: int) -> None:
        self._set_integer("ref", value, minimum=0, maximum=3)

    @property
    def reference_output(self) -> int:
        """Blade-dependent reference output mode index."""
        return self._get_integer("output")

    @reference_output.setter
    def reference_output(self, value: int) -> None:
        self._set_integer("output", value, minimum=0, maximum=4)

    @property
    def on_cycle(self) -> float:
        """Output on-cycle percentage (1 to 50)."""
        return self._get_float("oncycle")

    @on_cycle.setter
    def on_cycle(self, value: float) -> None:
        self._set_float("oncycle", value, minimum=1, maximum=50)

    @property
    def intensity(self) -> int:
        """Display intensity (1 to 10)."""
        return self._get_integer("intensity")

    @intensity.setter
    def intensity(self, value: int) -> None:
        self._set_integer("intensity", value, minimum=1, maximum=10)

    @property
    def input_frequency(self) -> float:
        """Current external reference frequency, in Hz (read-only)."""
        return self._get_float("input")

    @property
    def verbose(self) -> bool:
        """Whether verbose asynchronous status output is enabled."""
        return self._get_flag("verbose")

    @verbose.setter
    def verbose(self, value: bool) -> None:
        self._set_flag("verbose", value)
