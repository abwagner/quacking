# Contributing to Quacking

Thanks for your interest in Quacking. This is an early-stage (alpha, v0.x) project, so the bar for "good contribution" is broad: bug reports, doc fixes, test additions, new agent implementations, GUI improvements, and benchmark configs are all welcome.

## Development setup

Quacking targets Python 3.13+. We use [uv](https://docs.astral.sh/uv/) for dependency management.

```bash
git clone https://github.com/abwagner/quacking.git
cd quacking
uv sync --extra dev
```

For GUI work, install the NiceGUI extra:

```bash
uv sync --extra dev --extra gui-next
```

Copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY` before running anything that hits the API.

## Running tests

Default test run (skips GUI tests that require the `gui-next` extra):

```bash
pytest tests/ -x -q --ignore=tests/gui_next
```

Full suite (requires `gui-next` extra installed):

```bash
pytest tests/ -x -q
```

With coverage:

```bash
pytest tests/ --cov=quacking --cov-report=term-missing --ignore=tests/gui_next
```

Integration tests mock the Anthropic API, so a real key is not required to run them.

## Linting and type-checking

```bash
ruff check src/quacking tests
mypy src/quacking --ignore-missing-imports
```

Both ruff and mypy are required to pass in CI. If you're touching `gui_next` code, install the `gui-next` extra (`uv sync --extra dev --extra gui-next`) before running mypy locally so nicegui's decorator types resolve.

Pre-commit hooks are configured in `.pre-commit-config.yaml`:

```bash
pre-commit install
pre-commit run --all-files
```

## Pull request expectations

- Branch from `main`. Keep PRs focused — one concern per PR.
- Include tests for new behavior. If you can't test something (e.g. a manual GUI flow), say so in the description.
- Run `pytest tests/ --ignore=tests/gui_next` locally before opening the PR.
- Write a clear commit message focused on the "why," not the "what."
- CI runs lint + tests on Python 3.13 and 3.14. Both must pass (mypy is informational for now).

## Reporting bugs and requesting features

Use the GitHub issue templates under [.github/ISSUE_TEMPLATE](.github/ISSUE_TEMPLATE/). For security issues, see [SECURITY.md](SECURITY.md) instead — do not open a public issue.

## Code of conduct

By participating in this project, you agree to abide by the [Code of Conduct](CODE_OF_CONDUCT.md).
