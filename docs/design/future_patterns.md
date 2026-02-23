# Future Patterns

Patterns identified from analyzing claude-pilot and other multi-agent systems.
These are deferred for implementation after the current scaling mitigations are
validated on larger projects.

## Context Monitoring

**Status:** Already addressed by conversation condensation (Part A) and selective
file inclusion (Part B).

Our `condense_last_exchange()` and selective `_read_existing_step_files()` are the
concrete implementation of what claude-pilot calls "context monitoring." Claude-pilot
monitors context usage at 80%/90% thresholds and warns the user (human-in-the-loop).
Since quacking is autonomous, we act automatically — condensing prompts after each
exchange rather than warning a human.

The existing `ContextManager.check_context_health()` method provides
HEALTHY/WARNING/CRITICAL status. This could be used to trigger more aggressive
condensation when approaching limits (e.g., summarize ALL history instead of just
condensing the last exchange).

## Session Rotation

**Status:** Same concept as conversation condensation, different implementation.

Claude-pilot rotates sessions at 100K tokens: clears the conversation and starts
fresh with a continuation prompt that summarizes prior context. For quacking's
direct API calls with 200K context, our selective condensation approach is better:

- **Selective condensation**: Preserves important context, compresses noise.
  No hard reset = no information loss.
- **Session rotation**: Hard reset loses nuanced context. Only useful as a
  failsafe when condensation isn't aggressive enough.

If needed as a failsafe: in the builder retry loop, if cumulative input tokens
exceed 150K, reset conversation with a summary of progress so far.

## Observation Persistence

**Status:** Partially addressed by SpecManager spec updates. Full observation
system deferred.

The SpecManager already updates the builder spec based on reviewer findings,
which captures requirements-level cross-step learning. Observations would add
implementation-level patterns:

- "This project uses pytest fixtures from conftest.py for database setup"
- "The API follows REST conventions: GET for reads, POST for creates"
- "Import ordering follows: stdlib, third-party, local — enforced by ruff"

These are practical knowledge that helps the builder avoid repeated mistakes
but aren't spec-level concerns.

**Implementation approach (when ready):**
1. After each review, extract observations from reviewer findings
2. Store in `TrackingDatabase` as `{type, title, narrative, files_affected}`
3. Load relevant observations (by file path match) into builder context
4. Benefit increases with project size — marginal for 6-step projects,
   significant for 20+ step projects

## Parallel Review Sub-Agents

**Status:** Addressed by explicit review dimensions in CodeReviewerAgent prompt.

Claude-pilot uses 3 parallel reviewers (compliance, quality, goal alignment).
We implemented this as structured dimensions within a single reviewer prompt,
which is more efficient:

- 1 API call instead of 3
- No inter-agent deduplication needed
- Single context window sees all dimensions together
- `dimension_coverage` field ensures all areas are addressed

If review quality proves insufficient with the single-agent approach, the
upgrade path is:
1. Keep the 3-dimension prompt structure
2. Add `asyncio.gather()` to run 3 concurrent reviewer calls (NOT BatchAPI)
3. Merge findings with deduplication by `code_location`

## Crash-Safe Queue Persistence

**Status:** Mostly addressed by existing WAL persistence.

The `PersistenceManager` already logs operations to WAL before execution. The
`WorkScheduler` queue items are recoverable through WAL replay. The gap: queue
items themselves aren't persisted independently — they're rebuilt from WAL on
recovery.

If queue corruption becomes an issue, add `BuildQueueItem` serialization to
the WAL alongside operation logs.

## Prometheus Metrics Export

**Status:** Low priority. `MetricsTracker` and `TrackingDatabase` already
capture all needed data.

When deploying quacking as a service, add a `/metrics` endpoint that exports:
- `quacking_agent_tokens_total{agent="builder",type="input"}` — token counters
- `quacking_step_duration_seconds` — histogram of step execution times
- `quacking_ci_retries_total` — retry counter by step
- `quacking_cost_dollars_total` — cumulative cost

## Data Retention Policies

**Status:** Not yet needed. Relevant when running many projects.

Add configurable retention for:
- Benchmark run data: auto-delete after N days
- Conversation transcripts: compress after completion, delete after M days
- Tracking database entries: archive old projects
