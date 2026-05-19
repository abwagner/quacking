# Roadmap

Quacking is alpha (0.x). This document tracks open questions and known deferred work, separate from the active issue tracker.

For bugs and feature requests, use [GitHub Issues](https://github.com/abwagner/quacking/issues). This page is for larger directional items.

## Open questions (resolve via benchmarking)

These defaults will be set once we have benchmark data to support a choice:

- **Model selection defaults** — recommended planning/builder/reviewer model assignments (see Quacking_Benchmark_Specification §7.A).
- **Effectiveness KPI targets** — what "good enough" looks like for cost-per-step, review accuracy, escalation rate (see §9.2).
- **Batching configuration** — when and how aggressively to batch builder/reviewer calls (see §10.4).

## Deferred / future work

- **Multi-project orchestration.** Today the daemon assumes one project per instance. Multi-project support requires daemon-side project routing and a `get_projects_list()` that queries the daemon registry rather than a single instance.
- **Smarter complexity estimation.** `_estimate_complexity()` in `work_scheduler.py` returns a hardcoded `200`; parsing actual git diff stats would let the scheduler make better decisions.
- **Git worktree persistence.** Parallel-agent scenarios currently rely on WAL; using `git worktree`-backed isolation may scale better.

## Out of scope (for now)

- Hosted/SaaS deployment of the daemon.
- Non-Anthropic model providers.
- IDE plugins beyond the existing CLI/daemon integration.

Contributions toward any of the above are welcome — please open an issue first to discuss approach.
