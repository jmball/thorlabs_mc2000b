# thorlabs_mc2000b

Python control for the Thorlabs MC2000B optical chopper over its USB virtual
serial port, using PyVISA and the controller's documented command interface.

## Installation

```sh
uv venv
uv pip install .
```

For development, install the project and its development tools with
`uv sync --dev`.

## Usage

```python
import pyvisa
from thorlabs_mc2000b import MC2000B

manager = pyvisa.ResourceManager("@py")
with MC2000B() as chopper:
    chopper.connect("ASRL2::INSTR", resource_manager=manager)
    print(chopper.frequency)
    print(chopper.available_reference_input_modes)
    print(chopper.blade.geometry)
    chopper.enable = False  # Stop the motor before disconnecting.
```

Disconnecting does not stop the motor. Explicitly stop it with
`chopper.enable = False` before disconnecting.

The protocol follows Chapters 7–8 of the
[Thorlabs MC2000B User Guide, Rev B (2023)](https://moodle2.units.it/pluginfile.php/731176/mod_folder/content/0/MC2000B-EC-Manual.pdf).
Hardware operation has been verified with firmware 4.16 and an MC1F10 blade.

### Frequency validation

Firmware 4.16 accepts only whole-hertz `freq` values within the blade's range.
To reject a frequency before connecting or before the blade is selected, use
`Blade.validate_frequency`, which performs no I/O and raises `ValueError`:

```python
from thorlabs_mc2000b import Blade

frequency = Blade.MC1F10.validate_frequency(281.0)  # returns 281
```

Both drivers apply the same check to the currently selected blade before
writing a frequency. `MC2000B` queries the blade on every frequency write
rather than caching it, because the blade can be changed from the front panel.
The controller remains the final authority: its `CMD_ARG_RANGE_ERR` is raised
as `RuntimeError`. MC1F10HP has no known range (`frequency_range` is `None`),
so only the whole-hertz rule is checked for it. See
[open hardware questions](#open-hardware-questions).

For hardware-free application development, `VirtualMC2000B` provides the same
public settings interface without opening a VISA resource:

```python
from thorlabs_mc2000b import VirtualMC2000B

with VirtualMC2000B() as chopper:
    chopper.connect("virtual")
    chopper.frequency = 125.0
    print(chopper.identity, chopper.frequency)
```

The virtual driver starts with an explicit 100 Hz preset, retains settings
across disconnects, and `restore_defaults()` restores that preset rather than
claiming factory settings. It does not model wheel motion or timing. Following
firmware 4.16 with nothing connected to the external reference input, input
frequency in internal modes follows the configured frequency while enabled and
holds the last running value while disabled; it is 0 Hz in external modes.
Reference output frequency is the configured frequency while enabled
in an internal mode and otherwise 0 Hz. These are deterministic stand-in values,
not physical readbacks. As on the hardware, reference input and output modes
can only be changed while the chopper is disabled. See
[`examples/virtual.py`](examples/virtual.py).

The read-only [command-line example](examples/cli.py) can be run with:

```sh
uv run python examples/cli.py 'ASRL2::INSTR'
```

The [configuration example](examples/configure.py) demonstrates setting up
the controller and running the chopper.

```sh
uv run python examples/configure.py 'ASRL2::INSTR'
```

## Tests

Run the tests without connecting hardware:

```sh
uv run pytest
```

The shared behavior tests run on the virtual driver by default. To run them,
plus a brief motor spin, against a connected controller:

```sh
uv run pytest --resource-name 'ASRL/dev/ttyUSB0::INSTR'
```

Hardware tests change settings with the motor stopped, never change the blade
type or restore factory defaults, and restore the original settings (including
whether the motor was running) afterwards. The installed blade must match the
controller's blade setting, and nothing should be connected to the external
reference input.

Run the project quality checks with:

```sh
uv run ruff check .
uv run ruff format --check .
uv run ty check
```

## Open hardware questions

- **MC1F10HP frequency range.** Manual chapter 3 gives 20 Hz–1 kHz; chapter 12
  gives outer 200 Hz–10 kHz and inner 20 Hz–1 kHz without saying which one
  `freq` sets in each reference mode. `Blade.MC1F10HP.frequency_range` stays
  `None` until this is measured.
- **Fractional frequency on precision blades.** Chapter 12 lists 0.1 Hz
  resolution for 10/100-slot blades and 0.01 Hz for 2-slot blades. Firmware 4.16
  rejected fractional `freq` arguments with MC1F10, but this has not been tested
  with those blades selected, so the whole-hertz rule applies to all blades.

Both can be checked without spinning a mismatched blade, because only the
controller's blade setting changes and the motor stays disabled throughout:

1. Record every setting (`blade?`, `ref?`, `output?`, `freq?`, `phase?`,
   `nharmonic?`, `dharmonic?`, `oncycle?`, `enable?`), then send `enable=0`.
2. Send `blade=6` (MC1F10HP) and read back `blade?`, `ref?`, and `freq?`.
3. For `ref=0` (INT-OUTER) and `ref=1` (INT-INNER), send raw `freq=` values
   19, 20, 199, 200, 1000, 1001, 10000, 10001, then `freq=100.5` and
   `freq=100.25`. Record each acknowledgement, `CMD_ARG_RANGE_ERR`, or
   `CMD_ARG_INVALID`, and the `freq?` readback after each accepted value.
4. Repeat the fractional writes with `blade=0` (MC1F2).
5. Restore the original blade first, then the recorded settings, and confirm
   each readback. Never send `enable=1` while the blade setting differs from
   the installed blade.

The blade setting is stored in the controller, so a power or connection loss
mid-check leaves the wrong blade selected; confirm it before the next run.

See [LICENSE](LICENSE) for license terms.
