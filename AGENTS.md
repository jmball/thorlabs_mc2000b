# Python quality checks

For manufacturer protocol, blade-index, reference-mode, and geometry research,
use the local manufacturer manual at `ref/MC2000B-EC-Manual.pdf`. If it is
missing, download it from
`https://moodle2.units.it/pluginfile.php/731176/mod_folder/content/0/MC2000B-EC-Manual.pdf`.
The `ref/` directory is an untracked local reference copy; do not add it to the
project.

Use Ruff for Python linting and formatting, and ty for type checking. These
tools are project development dependencies; install them with `uv sync --dev`.

Before completing Python changes, run:

```sh
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest
```

Ruff covers all Python files. ty is configured to check `src` and `examples`;
tests use lightweight fake VISA resources that intentionally do not implement
PyVISA's resource interfaces.

# Driver rules

Frequency validation is owned by `Blade.validate_frequency`: both
`MC2000B.frequency` and `VirtualMC2000B.frequency` must call it for the selected
blade before writing, and applications should use it to pre-validate. Change
ranges in `_FREQUENCY_RANGE` only with manual or hardware evidence, and keep a
range `None` when the evidence is ambiguous (see the README's open hardware
questions).

Hardware tests run only with `--resource-name`. Do not run them, or send
commands to a connected controller, without the user's explicit authorization
for that session; they change settings and can run the motor.
