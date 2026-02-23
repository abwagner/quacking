# Quacking VDD Framework - Development Guide

## Project Overview

Quacking is a Verification-Driven Development (VDD) framework that orchestrates multiple Claude agents to build software from specifications. The pipeline: Planning Agent creates a build plan, Builder Agent implements each step, CI runs tests, Code Reviewer reviews changes, and Spec Manager updates specifications based on findings.

## Key Directories

- `src/quacking/` — Core framework source
  - `agents/` — Agent implementations (builder, code_reviewer, planning, spec_manager, spec_reviewer)
  - `core/` — Orchestrator, config, models, CI manager, work scheduler, context manager
- `tests/` — Test suite (run with `--ignore=tests/gui_next` to skip GUI tests requiring nicegui)
- `benchmarks/` — Benchmarking framework for comparing model configurations
  - `configs/` — TOML files defining model assignments per benchmark run
  - `benchmark_runner.py` — Runs the pipeline against the TextStats project
  - `benchmark_validate.py` — Post-run project validation
  - `benchmark_compare.py` — Generates comparison reports
- `docs/` — Specifications and documentation

## Development Workflow

1. **Run tests before committing**: `python -m pytest tests/ -x -q --ignore=tests/gui_next`
2. **Commit completed functionality** with descriptive messages covering the "why"
3. **Benchmark run data** (`benchmarks/runs/`, `benchmarks/reports/`) is gitignored — only configs and scripts are tracked
4. **Environment**: Requires `ANTHROPIC_API_KEY` in `.env` or environment

## Testing

```bash
# Full test suite (excluding GUI)
python -m pytest tests/ -x -q --ignore=tests/gui_next

# Specific test file
python -m pytest tests/test_agents_builder.py -x -q

# With coverage
python -m pytest tests/ --cov=quacking --cov-report=term-missing --ignore=tests/gui_next
```

## Benchmarking

```bash
# Dry run (setup only, no API calls)
python benchmarks/benchmark_runner.py --config benchmarks/configs/all_opus.toml --dry-run

# Full run (requires API key, resolves escalations manually)
python benchmarks/benchmark_runner.py --config benchmarks/configs/all_opus.toml

# Validate a completed run
python benchmarks/benchmark_validate.py benchmarks/runs/<run_id>

# Generate comparison report
python benchmarks/benchmark_compare.py
```

## Key Architecture Notes

- **Builder CI Fix Mode**: On CI failure retries, the builder receives all project source files and targeted fix instructions instead of regenerating from scratch
- **Escalation System**: File-based polling (ESC-*.json / .response.json). Decisions: retry, skip, abort
- **Same-failure detection**: Normalizes CI output (strips timing), compares across retries, immediately escalates on identical failures
- **Prompt caching**: System prompts wrapped with `cache_control: {type: ephemeral}`. Minimum 2048 tokens for Opus, 1024 for others
- **Model-specific max output tokens**: Builder uses model's max output tokens by default (Opus: 32k, Sonnet: 64k, Haiku: 8k)
