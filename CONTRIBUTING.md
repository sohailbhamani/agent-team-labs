# Contributing

The best thing you can send is **something that looked fine and wasn't**. If a gate fooled you, open an issue with the smallest config that shows it.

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
