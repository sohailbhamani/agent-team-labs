# Contributing

The most useful report is a config file the audit gets wrong. Open an issue with the smallest version that shows the problem.

## Set up

```bash
uv sync
uvx pre-commit install
uv run pytest
```

## Pull requests

- Every change to the audit needs a test that fails without it.
- Every new check needs two: one repo where it's working, one where it only looks like it is.
- Write plainly. Say what happens and what to do about it.
- Ask before adding a dependency.
