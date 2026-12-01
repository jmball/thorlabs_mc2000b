"""PyVISA driver for the Thorlabs MC2000B optical chopper."""

from __future__ import annotations

import logging
import time
import warnings
from dataclasses import dataclass
from enum import Enum, IntEnum
from types import TracebackType
from typing import Any, Final

import pyvisa
from pyvisa import constants
from pyvisa.resources import MessageBasedResource, SerialInstrument

from ._validation import validate_flag, validate_integer

_LOGGER = logging.getLogger(__name__)
ENCODING: Final[str] = "ASCII"
WRITE_TERMINATION: Final[str] = "\r"
READ_TERMINATION: Final[str] = ">"
DEFAULT_TIMEOUT_MS: Final[int] = 2000
# Observed with firmware 4.16: input is dropped up to ~110 ms after some write
# acknowledgements (see MC2000B._write). Not documented in the manual.
WRITE_SETTLE_S: Final[float] = 0.15
_NOT_CONNECTED: Final[str] = "Instrument is not connected"
_FIXED_OPTIONS = frozenset(
    {
        "read_termination",
        "write_termination",
        "encoding",
        "baud_rate",
        "data_bits",
        "parity",
        "stop_bits",
        "flow_control",
        "end_input",
        "end_output",
        "resource_pyclass",
    }
)


class Blade(IntEnum):
    """MC2000B blade choices, with values matching the ``blade`` wire index."""

    MC1F2 = 0
    MC1F10 = 1
    MC1F15 = 2
    MC1F30 = 3
    MC1F60 = 4
    MC1F100 = 5
    MC1F10HP = 6
    MC1F2P10 = 7
    MC1F6P10 = 8
    MC1F10A = 9
    MC2F330 = 10
    MC2F47 = 11
    MC2F57B = 12
    MC2F860 = 13
    MC2F5360 = 14

    @property
    def geometry(self) -> BladeGeometry:
        """Documented chopping apertures; unknown counts are ``None``."""
        return _BLADE_GEOMETRY[self]

    @property
    def frequency_range(self) -> tuple[int, int] | None:
        """Documented internal reference frequency limits in Hz, if known.

        For dual-frequency blades the reference sets the outer track, so the
        outer range applies. MC1F10HP is ``None`` because the manual gives
        separate inner and outer ranges without saying which ``freq`` uses.
        """
        return _FREQUENCY_RANGE[self]

    def validate_frequency(self, value: float) -> int:
        """Check an internal reference frequency for this blade without I/O.

        Use this to reject a frequency before the blade is selected on the
        controller. Both drivers apply the same check before writing ``freq``,
        and the controller remains the final authority.

        Parameters
        ----------
        value : float
            Frequency in Hz. It must be finite and a whole number of hertz
            (firmware 4.16 rejects fractional ``freq`` arguments). The manual
            lists 0.1 Hz and 0.01 Hz resolution for the higher-precision
            blades, but fractional commands have only been tested with MC1F10.

        Returns
        -------
        int
            The frequency in Hz, as sent to the controller.

        Raises
        ------
        ValueError
            If the value is non-finite, fractional, or outside
            ``frequency_range``. No range check is made when the range is
            unknown (``None``).
        """
        number = int(validate_integer("frequency", value))
        limits = self.frequency_range
        if limits is not None and not limits[0] <= number <= limits[1]:
            raise ValueError(
                f"{self.name} frequency must be from {limits[0]} to {limits[1]} Hz"
            )
        return number

    @property
    def reference_input_modes(self) -> tuple[ReferenceInputMode, ...]:
        """Reference input choices supported by this blade."""
        return _REFERENCE_INPUT_CHOICES[self]

    @property
    def reference_output_modes(self) -> tuple[ReferenceOutputMode, ...]:
        """Reference output choices supported by this blade."""
        return _REFERENCE_OUTPUT_CHOICES[self]


class ReferenceInputMode(str, Enum):
    """Semantic reference input choices (wire indices depend on the blade)."""

    INTERNAL = "internal"
    EXTERNAL = "external"
    INTERNAL_OUTER = "internal_outer"
    INTERNAL_INNER = "internal_inner"
    EXTERNAL_OUTER = "external_outer"
    EXTERNAL_INNER = "external_inner"


class ReferenceOutputMode(str, Enum):
    """Semantic reference output choices (wire indices depend on the blade)."""

    TARGET = "target"
    ACTUAL = "actual"
    OUTER = "outer"
    INNER = "inner"
    SUM = "sum"
    DIFFERENCE = "difference"


@dataclass(frozen=True)
class BladeGeometry:
    """Documented aperture counts from manual chapters 3, 6, and 12.

    ``outer_slots`` can describe a high-precision reference rim (MC1F2 and
    MC1F10HP) or the outer chopping track on a dual-frequency blade. The
    manual gives conflicting aperture counts for MC1F2P10, so its counts are
    unknown.
    """

    slots: int | None = None
    outer_slots: int | None = None
    inner_slots: int | None = None


_BLADE_GEOMETRY: Final[dict[Blade, BladeGeometry]] = {
    Blade.MC1F2: BladeGeometry(outer_slots=100, inner_slots=2),
    Blade.MC1F10: BladeGeometry(slots=10),
    Blade.MC1F15: BladeGeometry(slots=15),
    Blade.MC1F30: BladeGeometry(slots=30),
    Blade.MC1F60: BladeGeometry(slots=60),
    Blade.MC1F100: BladeGeometry(slots=100),
    Blade.MC1F10HP: BladeGeometry(outer_slots=100, inner_slots=10),
    # The manual conflicts on MC1F2P10's aperture count, so leave it unknown.
    Blade.MC1F2P10: BladeGeometry(),
    Blade.MC1F6P10: BladeGeometry(slots=6),
    Blade.MC1F10A: BladeGeometry(slots=10),
    Blade.MC2F330: BladeGeometry(outer_slots=30, inner_slots=3),
    Blade.MC2F47: BladeGeometry(outer_slots=7, inner_slots=4),
    Blade.MC2F57B: BladeGeometry(outer_slots=7, inner_slots=5),
    Blade.MC2F860: BladeGeometry(outer_slots=60, inner_slots=8),
    Blade.MC2F5360: BladeGeometry(outer_slots=60, inner_slots=53),
}

# Manual chapters 3 and 12. Firmware 4.16 enforced MC1F10's 20-1000 Hz exactly.
_FREQUENCY_RANGE: Final[dict[Blade, tuple[int, int] | None]] = {
    Blade.MC1F2: (4, 200),
    Blade.MC1F10: (20, 1000),
    Blade.MC1F15: (30, 1500),
    Blade.MC1F30: (60, 3000),
    Blade.MC1F60: (120, 6000),
    Blade.MC1F100: (200, 10000),
    Blade.MC1F10HP: None,
    Blade.MC1F2P10: (4, 200),
    Blade.MC1F6P10: (12, 600),
    Blade.MC1F10A: (20, 1000),
    Blade.MC2F330: (60, 3000),
    Blade.MC2F47: (14, 700),
    Blade.MC2F57B: (14, 700),
    Blade.MC2F860: (120, 6000),
    Blade.MC2F5360: (120, 6000),
}

_REFERENCE_INPUT_CHOICES: Final[dict[Blade, tuple[ReferenceInputMode, ...]]] = {
    blade: (
        (
            ReferenceInputMode.INTERNAL_OUTER,
            ReferenceInputMode.INTERNAL_INNER,
            ReferenceInputMode.EXTERNAL_OUTER,
            ReferenceInputMode.EXTERNAL_INNER,
        )
        if blade in (Blade.MC1F2, Blade.MC1F10HP, Blade.MC1F2P10)
        else (ReferenceInputMode.INTERNAL, ReferenceInputMode.EXTERNAL)
    )
    for blade in Blade
}
_REFERENCE_OUTPUT_CHOICES: Final[dict[Blade, tuple[ReferenceOutputMode, ...]]] = {
    blade: (
        (
            ReferenceOutputMode.TARGET,
            ReferenceOutputMode.OUTER,
            ReferenceOutputMode.INNER,
        )
        if blade in (Blade.MC1F2, Blade.MC1F10HP, Blade.MC1F2P10)
        else (
            (
                ReferenceOutputMode.TARGET,
                ReferenceOutputMode.OUTER,
                ReferenceOutputMode.INNER,
                ReferenceOutputMode.SUM,
                ReferenceOutputMode.DIFFERENCE,
            )
            if blade.value >= Blade.MC2F330
            else (ReferenceOutputMode.TARGET, ReferenceOutputMode.ACTUAL)
        )
    )
    for blade in Blade
}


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

    Commands are sent as ASCII followed by carriage return. The controller
    echoes each command and ends each response with a ``> `` prompt. A finite
    timeout of 2000 ms is used unless the caller supplies a PyVISA timeout.
    """

    def __init__(self) -> None:
        self._instr: MessageBasedResource | None = None
        self._ready_at = 0.0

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
            _LOGGER.warning(
                "Failed to disconnect during exception cleanup", exc_info=True
            )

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
            # used after connection.
            self._instr = instr
            _ = self.identity
            self.verbose = False
        except BaseException:
            self._instr = None
            try:
                instr.close()
            except Exception:
                _LOGGER.warning(
                    "Failed to close resource after connection setup failed",
                    exc_info=True,
                )
            raise

    def disconnect(self) -> None:
        """Close the instrument session; repeated calls are harmless."""
        instr = self._instr
        self._instr = None
        if instr is not None:
            instr.close()

    @property
    def connected(self) -> bool:
        """Whether a VISA instrument session is open."""
        return self._instr is not None

    @staticmethod
    def _parse_response(response: str) -> str:
        """Validate and return a device response."""
        text = response.strip()
        if "command error" in text.lower() or text.lower().startswith("error"):
            raise RuntimeError(text)
        return text

    def _query(self, command: str) -> str:
        """Send a command and return the reply from its echoed, prompted frame.

        Firmware 4.16 frames each exchange as ``<command>\\r[<reply>\\r]> ``.
        Error replies embed a ``>`` (``Command error> CMD_FAIL\\r> ``), so a
        frame is complete only when the read ending at ``>`` ends with CR. The
        prompt's trailing space is consumed at the start of the next frame.
        """
        instr = self._instr
        if instr is None:
            raise RuntimeError(_NOT_CONNECTED)
        wait = self._ready_at - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        instr.write(command)
        chunks = [instr.read()]
        if not chunks[0].endswith("\r"):
            chunks.append(instr.read())
        frame = READ_TERMINATION.join(chunks).removeprefix(" ")
        echo = command + "\r"
        if not frame.startswith(echo) or not frame.endswith("\r"):
            raise RuntimeError(
                f"Unexpected MC2000B response framing to {command!r}: {frame!r}; "
                "reconnect to resynchronize"
            )
        return self._parse_response(frame[len(echo) : -1])

    def _write(self, command: str) -> str:
        """Send a command and consume its prompt-terminated acknowledgement.

        Firmware 4.16 acknowledges ``freq``, ``phase``, ``nharmonic``,
        ``dharmonic``, and ``oncycle`` writes before it is ready, then drops
        all but the first two characters of input arriving roughly 10-110 ms
        after the prompt. The next command therefore waits until
        ``WRITE_SETTLE_S`` after any write, including rejected ones.
        """
        try:
            return self._query(command)
        finally:
            self._ready_at = time.monotonic() + WRITE_SETTLE_S

    @property
    def commands(self) -> str:
        """Return the controller's command list (read-only)."""
        return self._query("?")

    @property
    def identity(self) -> str:
        """Return the controller model and firmware identification (read-only)."""
        response = self._query("id?")
        if "mc2000b" not in response.casefold():
            raise RuntimeError(
                f"Unexpected MC2000B identification response: {response!r}"
            )
        return response

    def restore_defaults(self) -> str:
        """Restore factory defaults and return the acknowledgement."""
        return self._write("restore")

    def _get_float(self, command: str) -> float:
        return float(self._query(command + "?"))

    def _get_integer(self, command: str) -> int:
        return int(self._query(command + "?"))

    def _set_integer(
        self,
        command: str,
        value: float,
        *,
        minimum: int | None = None,
        maximum: int | None = None,
    ) -> None:
        # Firmware 4.16 accepts only plain digits: "20.0" and "1e2" are invalid.
        number = validate_integer(command, value, minimum, maximum)
        self._write(f"{command}={int(number)}")

    def _get_flag(self, command: str) -> bool:
        return bool(self._get_integer(command))

    def _set_flag(self, command: str, value: bool) -> None:
        value = validate_flag(command, value)
        self._set_integer(command, int(value))

    @property
    def frequency(self) -> float:
        """Internal reference frequency, in whole Hz.

        Setting checks whole hertz before any I/O, then queries ``blade?`` and
        applies ``Blade.validate_frequency``. The blade is queried on every
        write rather than cached because it can be changed from the front
        panel. A controller ``CMD_ARG_RANGE_ERR`` is still raised as
        ``RuntimeError``.
        """
        return self._get_float("freq")

    @frequency.setter
    def frequency(self, value: float) -> None:
        validate_integer("frequency", value)
        number = self.blade.validate_frequency(value)
        self._write(f"freq={number}")

    @property
    def reference_output_frequency(self) -> float:
        """Selected reference output frequency, in Hz (read-only)."""
        return self._get_float("refoutfreq")

    @property
    def blade(self) -> Blade:
        """Selected int-compatible Blade enum (wire index 0 to 14)."""
        index = self._get_integer("blade")
        try:
            return Blade(index)
        except ValueError as error:
            raise RuntimeError(
                f"Invalid blade index returned by MC2000B: {index}"
            ) from error

    @blade.setter
    def blade(self, value: Blade | int) -> None:
        self._set_integer("blade", value, minimum=0, maximum=14)

    @property
    def blade_name(self) -> str:
        """Product name for the selected blade (read-only)."""
        return self.blade.name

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
        """Phase adjustment, in whole degrees (0 to 360)."""
        return self._get_float("phase")

    @phase.setter
    def phase(self, value: float) -> None:
        self._set_integer("phase", value, minimum=0, maximum=360)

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
    def available_reference_input_modes(self) -> tuple[ReferenceInputMode, ...]:
        """Available input modes in wire-index order for the selected blade."""
        return self.blade.reference_input_modes

    @property
    def reference_input_mode(self) -> ReferenceInputMode:
        """Semantic input mode corresponding to the blade-specific wire index."""
        blade = self.blade
        index = self.reference
        choices = blade.reference_input_modes
        if not 0 <= index < len(choices):
            raise RuntimeError(
                f"Invalid reference input index {index} for blade {blade.name}"
            )
        return choices[index]

    @reference_input_mode.setter
    def reference_input_mode(self, value: ReferenceInputMode) -> None:
        if not isinstance(value, ReferenceInputMode):
            raise TypeError("reference_input_mode must be a ReferenceInputMode")
        blade = self.blade
        try:
            index = blade.reference_input_modes.index(value)
        except ValueError as error:
            raise ValueError(
                f"{value.name} is not available for blade {blade.name}"
            ) from error
        self.reference = index

    @property
    def reference_output(self) -> int:
        """Blade-dependent reference output mode index."""
        return self._get_integer("output")

    @reference_output.setter
    def reference_output(self, value: int) -> None:
        self._set_integer("output", value, minimum=0, maximum=4)

    @property
    def available_reference_output_modes(self) -> tuple[ReferenceOutputMode, ...]:
        """Available output modes in wire-index order for the selected blade."""
        return self.blade.reference_output_modes

    @property
    def reference_output_mode(self) -> ReferenceOutputMode:
        """Semantic output mode corresponding to the blade-specific wire index."""
        blade = self.blade
        index = self.reference_output
        choices = blade.reference_output_modes
        if not 0 <= index < len(choices):
            raise RuntimeError(
                f"Invalid reference output index {index} for blade {blade.name}"
            )
        return choices[index]

    @reference_output_mode.setter
    def reference_output_mode(self, value: ReferenceOutputMode) -> None:
        if not isinstance(value, ReferenceOutputMode):
            raise TypeError("reference_output_mode must be a ReferenceOutputMode")
        blade = self.blade
        try:
            index = blade.reference_output_modes.index(value)
        except ValueError as error:
            raise ValueError(
                f"{value.name} is not available for blade {blade.name}"
            ) from error
        self.reference_output = index

    @property
    def on_cycle(self) -> float:
        """Output on-cycle, in whole percent (1 to 50)."""
        return self._get_float("oncycle")

    @on_cycle.setter
    def on_cycle(self, value: float) -> None:
        self._set_integer("oncycle", value, minimum=1, maximum=50)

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
