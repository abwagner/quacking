# Step-Level Parallelism

## Problem

Sequential step execution means a 20-step project takes ~200 minutes at 10min/step.
Steps with no data dependencies (e.g., building `auth/models.py` and `payments/models.py`
when neither imports the other) could run concurrently, reducing wall-clock time.

## Current State

The planning agent already outputs step dependencies via `step.dependencies`. The
`WorkScheduler` uses these to determine which steps are ready to execute. However,
the orchestrator's build loop processes one step at a time — it picks the next ready
step and waits for it to complete before picking the next.

## Proposed Design

### Parallel Execution via asyncio.gather()

Replace the single-step-at-a-time loop with a parallel dispatcher:

1. After each orchestrator tick, identify ALL steps that are ready (no pending dependencies)
2. Launch them concurrently using `asyncio.gather()`
3. Each parallel step gets its own builder conversation (via separate agent instances or conversation isolation)
4. Results are collected and committed sequentially to avoid merge conflicts

**Why not BatchAPIClient?** The Batch API is designed for async/offline processing
with up to 24-hour turnaround. Step execution is on the critical path and needs
real-time responses. Use `asyncio.gather()` with concurrent streaming API calls instead.

### Architecture

```
Orchestrator tick:
  ready_steps = scheduler.get_all_ready_steps()  # New method
  if len(ready_steps) > 1:
    results = await asyncio.gather(
      *[self._execute_build_step(step_id) for step_id in ready_steps]
    )
  else:
    await self._execute_build_step(ready_steps[0])
```

### Key Challenges

1. **File Conflicts**: Two parallel steps might both create/modify the same file.
   - Mitigation: Planning agent should ensure parallel steps have disjoint file sets.
   - Detection: Check `proposed_files` from analysis phase for overlap before launching.
   - Fallback: If overlap detected, serialize those steps.

2. **Shared Builder State**: The current builder agent is a single `PersistentAgent`
   instance. Parallel steps would share `self.messages`.
   - Mitigation: Create per-step builder instances, or use `reset_conversation()` +
     `checkpoint_state()` / `restore_state()` to isolate conversations.

3. **CI Scope**: CI runs ALL tests, so one step's failure blocks others.
   - Mitigation: Use scoped CI (already implemented in `decomposition.scope_ci_command`)
     to only run tests relevant to each step.
   - Integration: After all parallel steps complete, run full CI once.

4. **Commit Ordering**: Git commits must be sequential.
   - Mitigation: Collect all file changes from parallel steps, then commit in step-ID order.
   - Alternative: Use git worktrees for each parallel step (complex).

5. **Rate Limiting**: Multiple concurrent API calls may hit Anthropic's rate limits.
   - Mitigation: Limit concurrency (e.g., max 3 parallel steps).
   - Use exponential backoff on rate limit errors.

### Estimated Impact

- **Wall-clock time**: 30-40% reduction for projects with parallelizable steps.
  A 20-step project with ~60% parallelizable steps would go from ~200min to ~130min.
- **Cost**: Slight increase (~5-10%) due to per-step context overhead that can't be
  shared. Each parallel step carries its own system prompt + spec in context.
- **Quality**: Unchanged — each step still gets full review. May improve slightly
  because parallel steps don't carry stale conversation from previous steps.

### Relationship to Decomposition

Project decomposition (implemented in `decomposition.py`) is coarse-grained parallelism
at the module level. Step-level parallelism is fine-grained — within a single module
or sub-project. Both can coexist:

- Decomposition splits the project into sub-projects (e.g., "auth", "api", "payments")
- Within each sub-project, step parallelism can further parallelize independent steps
- Net effect: module-level × step-level parallelism

### Prerequisites

1. Conversation condensation (Part A) — reduces per-step context overhead
2. Selective file inclusion (Part B) — prevents cross-step context pollution
3. Pre-commit quality gates (Part C) — catches issues before expensive CI
4. Scoped CI in decomposition module — already implemented

### Implementation Priority

Medium-high. This is the most impactful performance optimization for large projects
after decomposition. Recommend implementing after decomposition is validated on
a real large project.
