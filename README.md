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
Hardware operation has not yet been verified.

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
claiming factory settings. It does not model wheel motion or timing. Its external
input frequency is always 0 Hz; reference output frequency is the configured
frequency for internal input modes and 0 Hz for external modes. These are
deterministic stand-in values, not physical readbacks. See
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

Run the project quality checks with:

```sh
uv run ruff check .
uv run ruff format --check .
uv run ty check
```

See [LICENSE](LICENSE) for license terms.
