"""Deterministic, hardware-free MC2000B API counterpart."""

from __future__ import annotations

from types import TracebackType
from typing import Any, TypeVar

import pyvisa

from ._validation import validate_flag, validate_integer
from .mc2000b import (
    _NOT_CONNECTED,
    Blade,
    ReferenceInputMode,
    ReferenceOutputMode,
    _discard_fixed_options,
)

_T = TypeVar("_T")
_COMMAND_FAIL = "Command error> CMD_FAIL"
_ARG_RANGE_ERROR = "Command error> CMD_ARG_RANGE_ERR"


class VirtualMC2000B:
    """Hardware-free MC2000B stand-in with the same public interface.

    Values use an explicit virtual preset rather than undocumented factory
    defaults. Readbacks are deterministic and follow firmware 4.16 with nothing
    connected to the external reference input: in internal modes, input
    frequency follows the configured frequency while enabled and holds the
    last running value while disabled; it is zero in external modes;
    reference output frequency is the configured frequency while enabled in an
    internal mode and otherwise zero. Like the hardware, reference input and
    output modes cannot be changed while enabled. Frequency, phase, and
    on-cycle accept whole numbers only, and frequency is checked against
    ``Blade.frequency_range`` when the range is known. Changing the blade does
    not revalidate the stored frequency. No wheel or timing behavior is
    modeled.
    Changing the blade preserves raw reference indices; a named mode read may
    then reject an index that is unavailable for the new blade.
    """

    def __init__(self) -> None:
        self._connected = False
        self._reset_state()

    def _reset_state(self) -> None:
        self._frequency = 100.0
        self._blade = 0
        self._harmonic_multiplier = 1
        self._harmonic_divider = 1
        self._phase = 0.0
        self._enable = False
        # input? holds the frequency of the last internal-mode run.
        self._held_input_frequency = self._frequency
        self._reference = 0
        self._reference_output = 0
        self._on_cycle = 50.0
        self._intensity = 5
        self._verbose = False

    def __enter__(self) -> VirtualMC2000B:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.disconnect()

    @property
    def connected(self) -> bool:
        """Whether the virtual session is connected."""
        return self._connected

    def connect(
        self,
        resource_name: str,
        *,
        resource_manager: pyvisa.ResourceManager | None = None,
        **resource_kwargs: Any,
    ) -> None:
        """Start the virtual session without opening or validating a resource.

        Parameters
        ----------
        resource_name : str
            Ignored address accepted for compatibility with MC2000B.
        resource_manager : pyvisa.ResourceManager or None, optional
            Ignored and never opened or closed.
        **resource_kwargs
            Ignored options; driver-managed fixed options produce the hardware
            driver's warning.
        """
        if self._connected:
            raise RuntimeError("Already connected; disconnect before reconnecting")
        _discard_fixed_options(resource_kwargs)
        # A supplied manager and remaining options are deliberately ignored.
        self._connected = True
        self._verbose = False

    def disconnect(self) -> None:
        """End the virtual session without changing its settings."""
        self._connected = False

    def _require_connected(self) -> None:
        if not self._connected:
            raise RuntimeError(_NOT_CONNECTED)

    @property
    def commands(self) -> str:
        """List the command syntax represented by this public API."""
        self._require_connected()
        return (
            "freq?, freq=<Hz>, blade?, blade=<0..14>, nharmonic?, "
            "nharmonic=<1..15>, dharmonic?, dharmonic=<1..15>, phase?, "
            "phase=<0..360>, enable?, enable=<0|1>, ref?, ref=<0..3>, "
            "output?, output=<0..4>, oncycle?, oncycle=<1..50>, intensity?, "
            "intensity=<1..10>, input?, refoutfreq?, verbose?, verbose=<0|1>, "
            "id?, restore, ?"
        )

    @property
    def identity(self) -> str:
        """Identify this as a virtual MC2000B."""
        self._require_connected()
        return "Virtual MC2000B"

    def restore_defaults(self) -> str:
        """Restore the documented virtual preset and return an empty ack."""
        self._require_connected()
        self._reset_state()
        return ""

    def _set_integer(
        self,
        name: str,
        value: float,
        minimum: int | None = None,
        maximum: int | None = None,
    ) -> int:
        number = validate_integer(name, value, minimum, maximum)
        self._require_connected()
        return int(number)

    def _set_flag(self, name: str, value: bool) -> bool:
        value = validate_flag(name, value)
        self._require_connected()
        return bool(value)

    def _require_stopped(self) -> None:
        # Firmware 4.16 rejects ``ref=`` and ``output=`` while enabled.
        if self._enable:
            raise RuntimeError(_COMMAND_FAIL)

    def _get(self, value: _T) -> _T:
        self._require_connected()
        return value

    @property
    def frequency(self) -> float:
        """Configured internal reference frequency, in Hz."""
        return self._get(self._frequency)

    @frequency.setter
    def frequency(self, value: float) -> None:
        number = self._set_integer("freq", value)
        limits = self.blade.frequency_range
        if limits is not None and not limits[0] <= number <= limits[1]:
            raise RuntimeError(_ARG_RANGE_ERROR)
        self._frequency = float(number)

    @property
    def reference_output_frequency(self) -> float:
        """Synthetic estimate: internal frequency while enabled, otherwise zero.

        Hardware (firmware 4.16) reads 0 Hz while disabled. External input
        modes also read zero here because no external signal is modeled.
        """
        running = self._enable and not self._external_input()
        return self._get(self._frequency if running else 0.0)

    @property
    def blade(self) -> Blade:
        index = self._get(self._blade)
        return Blade(index)

    @blade.setter
    def blade(self, value: Blade | int) -> None:
        self._blade = self._set_integer("blade", value, 0, 14)

    @property
    def blade_name(self) -> str:
        return self.blade.name

    @property
    def harmonic_multiplier(self) -> int:
        return self._get(self._harmonic_multiplier)

    @harmonic_multiplier.setter
    def harmonic_multiplier(self, value: int) -> None:
        self._harmonic_multiplier = self._set_integer("nharmonic", value, 1, 15)

    @property
    def harmonic_divider(self) -> int:
        return self._get(self._harmonic_divider)

    @harmonic_divider.setter
    def harmonic_divider(self, value: int) -> None:
        self._harmonic_divider = self._set_integer("dharmonic", value, 1, 15)

    @property
    def phase(self) -> float:
        """Phase adjustment in degrees, from 0 to 360."""
        return self._get(self._phase)

    @phase.setter
    def phase(self, value: float) -> None:
        self._phase = float(self._set_integer("phase", value, 0, 360))

    @property
    def enable(self) -> bool:
        """Whether the virtual chopper is enabled."""
        return self._get(self._enable)

    @enable.setter
    def enable(self, value: bool) -> None:
        enable = self._set_flag("enable", value)
        if self._enable and not enable and not self._external_input():
            self._held_input_frequency = self._frequency
        self._enable = enable

    def _external_input(self) -> bool:
        return self.reference_input_mode.value.startswith("external")

    @property
    def reference(self) -> int:
        """Blade-dependent reference input mode index."""
        return self._get(self._reference)

    @reference.setter
    def reference(self, value: int) -> None:
        number = self._set_integer("ref", value, 0, 3)
        self._require_stopped()
        self._reference = number

    @property
    def available_reference_input_modes(self) -> tuple[ReferenceInputMode, ...]:
        return self.blade.reference_input_modes

    @property
    def reference_input_mode(self) -> ReferenceInputMode:
        blade, index = self.blade, self.reference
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
        return self._get(self._reference_output)

    @reference_output.setter
    def reference_output(self, value: int) -> None:
        number = self._set_integer("output", value, 0, 4)
        self._require_stopped()
        self._reference_output = number

    @property
    def available_reference_output_modes(self) -> tuple[ReferenceOutputMode, ...]:
        return self.blade.reference_output_modes

    @property
    def reference_output_mode(self) -> ReferenceOutputMode:
        blade, index = self.blade, self.reference_output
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
        """Output on-cycle percentage, from 1 to 50."""
        return self._get(self._on_cycle)

    @on_cycle.setter
    def on_cycle(self, value: float) -> None:
        self._on_cycle = float(self._set_integer("oncycle", value, 1, 50))

    @property
    def intensity(self) -> int:
        """Display intensity, from 1 to 10."""
        return self._get(self._intensity)

    @intensity.setter
    def intensity(self, value: int) -> None:
        self._intensity = self._set_integer("intensity", value, 1, 10)

    @property
    def input_frequency(self) -> float:
        """Reference frequency of the current or last internal-mode run, in Hz.

        Zero for external input. Matches firmware 4.16 with no signal on the
        external reference input.
        """
        if self._external_input():
            return self._get(0.0)
        if self._enable:
            return self._get(self._frequency)
        return self._get(self._held_input_frequency)

    @property
    def verbose(self) -> bool:
        """Whether verbose asynchronous status output is enabled."""
        return self._get(self._verbose)

    @verbose.setter
    def verbose(self, value: bool) -> None:
        self._verbose = self._set_flag("verbose", value)
