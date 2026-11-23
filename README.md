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

See [LICENSE](LICENSE) for license terms.
