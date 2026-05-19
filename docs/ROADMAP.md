# Roadmap

> **Status:** Quacking is no longer under active development. This document is preserved as a record of the open directions and unresolved questions at the time development paused — useful context for anyone forking or studying the project, not a list of work that will get done.

## Open questions (would need benchmarking to resolve)

Sensible defaults for these were never settled — they were waiting on benchmark data:

- **Model selection defaults** — recommended planning/builder/reviewer model assignments (see Quacking_Benchmark_Specification §7.A).
- **Effectiveness KPI targets** — what "good enough" looks like for cost-per-step, review accuracy, escalation rate (see §9.2).
- **Batching configuration** — when and how aggressively to batch builder/reviewer calls (see §10.4).

## Deferred / never built

- **Multi-project orchestration.** The daemon assumes one project per instance. Multi-project support would need daemon-side project routing and a `get_projects_list()` that queries the daemon registry.
- **Smarter complexity estimation.** `_estimate_complexity()` in `work_scheduler.py` returns a hardcoded `200`; parsing actual git diff stats would let the scheduler make better decisions.
- **Git worktree persistence.** Parallel-agent scenarios currently rely on WAL; using `git worktree`-backed isolation may scale better.

## Explicitly out of scope

- Hosted/SaaS deployment of the daemon.
- Non-Anthropic model providers.
- IDE plugins beyond the existing CLI/daemon integration.

If you fork and pick up any of these, feel free to link back.
