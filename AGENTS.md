# Python quality checks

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
