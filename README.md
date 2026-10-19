# thorlabs_mc2000b

Python control for the Thorlabs MC2000B optical chopper over its USB virtual
serial port. Communication uses PyVISA and the controller's documented
command interface.

## Installation

```sh
uv venv
uv pip install .
```

For development, install the project and its test dependency with
`uv sync --dev`.

## Example

```python
from thorlabs_mc2000b import MC2000B

with MC2000B() as chopper:
    chopper.connect("ASRL2::INSTR")
    print(chopper.identity)
    print(chopper.frequency)
    chopper.frequency = 100
```

The public properties map to the MC2000B's lower-case command keywords; for
example, `frequency` queries `freq?` and setting it sends `freq=<value>`. The
API and device limits are documented in the driver docstrings and the Thorlabs
manual.

Connect with `connect(self, resource_name, *, resource_manager=None, **resource_kwargs)`.
Pass `resource_manager=pyvisa.ResourceManager("@py")` to select the included
Python VISA backend explicitly. Resource options such as `timeout` (milliseconds)
are forwarded to PyVISA; serial framing is managed by the driver.

Connection checks the device identity and disables verbose status messages.
Disconnect closes the session without stopping the motor or closing the supplied
resource manager. Reference mode indices and frequency limits depend on the
installed blade; the controller checks those blade-specific restrictions.
Enabling `verbose` may introduce asynchronous messages into query responses.

The protocol follows Chapters 7–8 of the
[Thorlabs MC2000B User Guide, Rev B (2023)](https://moodle2.units.it/pluginfile.php/731176/mod_folder/content/0/MC2000B-EC-Manual.pdf).
Hardware operation has not yet been verified.

For a read-only command-line example:

```sh
uv run python examples/cli.py 'ASRL2::INSTR'
```

For a configuration walkthrough that selects the supplied MC1F10HP blade,
uses its INT-OUTER reference at 100 Hz, sets the reference output to INNER and
the phase to 0°, then waits for Enter to start (any other input aborts) and
runs the chopper for 5 seconds. Press Ctrl+C to stop it early:

```sh
uv run python examples/configure.py 'ASRL2::INSTR'
```

The blade setting tells the controller which blade is physically installed; it
does not change the blade. The example disables the motor before configuring
and again before disconnecting. See the Thorlabs manual's Chapters 5 and 8 for
the operating modes and blade-dependent command indices.

## Tests

Run mock-backed tests without connecting hardware:

```sh
uv run pytest
```

On Linux this also checks the real PyVISA serial backend against a local
pseudo-terminal emulator.

See [LICENSE](LICENSE) for license terms.
