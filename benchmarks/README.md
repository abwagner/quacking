# Benchmarks

This directory contains the benchmark harness for evaluating Quacking model configurations against a known target project.

## How it works

The benchmark runner does **not** evaluate Quacking against its own code. Instead, it points Quacking at a separate target repo (default: a small library called **TextStats**), runs the full VDD pipeline against the target's canonical specification (`docs/Quacking_Test_Specification.md`), and measures cost, correctness, and pipeline metrics.

The target repo is treated as a workspace: the runner resets it to a baseline commit, copies the canonical spec into it, runs Quacking, and then preserves the resulting state on a benchmark branch.

## Prerequisites

1. A separate checkout of the target repo somewhere on disk. The default target is `TextStats` — a small pure-Python library whose spec lives at `docs/Quacking_Test_Specification.md` in this repo.
2. The target repo must have a known baseline commit you want to start from each run.
3. An Anthropic API key.

## Configuration

Set these in your `.env` (or as environment variables):

```
ANTHROPIC_API_KEY=...

# Path to the target repo on disk
QUACKING_BENCH_TARGET=/path/to/textstats

# Baseline commit in the target repo to reset to before each run
QUACKING_BENCH_BASELINE=d01ea3d
```

The runner will load `.env` automatically from the Quacking repo root.

## Running a benchmark

```bash
# Dry run (sets up the target repo, doesn't make API calls)
python benchmarks/benchmark_runner.py --config benchmarks/configs/all_opus.toml --dry-run

# Full run
python benchmarks/benchmark_runner.py --config benchmarks/configs/all_opus.toml

# Validate a completed run
python benchmarks/benchmark_validate.py benchmarks/runs/<run_id>

# Compare runs
python benchmarks/benchmark_compare.py
```

## Configs

Each TOML file under `configs/` defines a model assignment per pipeline role (planning, builder, reviewer, spec_manager). Add new configs to test additional combinations.

## Outputs

Run artifacts land under `benchmarks/runs/<run_id>/` (gitignored). Comparison reports go to `benchmarks/reports/` (also gitignored). Only configs and scripts are tracked.

## Using a different target

The harness is target-agnostic in principle but currently hardcodes:

- The canonical spec path (`docs/Quacking_Test_Specification.md`)
- TextStats-specific expected files and public API in `benchmark_validate.py`

To benchmark against a different target, you'd need to point `QUACKING_BENCH_TARGET` at it, swap the spec, and update the `EXPECTED_FILES` / `PUBLIC_API` constants in the validator. Generalizing this is a roadmap item.
