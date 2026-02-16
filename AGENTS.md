# AGENTS.md — Quacking VDD Framework

> IMPORTANT: Prefer retrieval-led reasoning over pre-training-led reasoning.
> Always read referenced files before making changes. Do not guess at APIs or data shapes.

## Project Overview

Quacking is a Verification-Driven Development (VDD) framework — a multi-agent orchestration
system that uses AI review agents to verify code implementations match specifications through
continuous verification loops.

**Stack**: Python 3.13+ | uv | anthropic SDK | Click CLI | NiceGUI | SQLite | WebSockets

## Directory Index

```
src/quacking/
├── agents/           # Agent implementations (base, planning, builder, code_reviewer, spec_reviewer, spec_manager)
├── core/             # Orchestration, models, config, git, CI, persistence, scheduling
├── gui_next/         # Primary NiceGUI dashboard (pages/, components/, visualizations/)
├── gui/              # Legacy Streamlit GUI (deprecated)
├── tracking/         # SQLite metrics database
├── skills/           # Specialized agent skills
├── formulas/         # Pre-built workflow templates
├── utils/            # Shared utilities
└── cli.py            # CLI entry point (~128KB)
tests/                # Mirrors src structure: unit, integration/, regression/, gui_next/
docs/                 # Quacking_TDD.md (primary), GUI design, WebSocket protocol
prompts/              # System prompts per agent (planning_agent.md, builder_agent.md, etc.)
schemas/              # JSON schemas for data structures
```

## Key Files to Read Before Changing

| Area | Read first |
|---|---|
| Data models & enums | `src/quacking/core/models.py` |
| Orchestrator pipeline | `src/quacking/core/orchestrator.py` |
| Agent base classes | `src/quacking/agents/base.py` |
| Configuration | `src/quacking/core/config.py` |
| CLI commands | `src/quacking/cli.py` |
| Technical design | `docs/Quacking_TDD.md` |

## Architecture

### Agent Hierarchy

- `Agent` (async, stateless) → Planning, Spec Manager
- `EphemeralAgent(Agent)` → Code Reviewer, Spec Reviewer (fresh instance per eval, clears messages before invoke)
- `PersistentAgent(Agent)` → Builder (maintains conversation history across steps)

All agents use `anthropic.AsyncAnthropic`, return `AgentMetrics` with token counts/cost/duration,
support prompt caching, and write transcripts to `.quacking/transcripts/`.

### Pipeline Flow

Planning → Plan Review (max 3 rounds) → Build Loop (step by step) → Review (code + spec) → Feedback Loop → Escalation (if needed)

Spec changes are evaluated during review, NOT during build. `_process_spec_changes()` was deleted.

### Orchestrator (`VDDOrchestrator`)

Lazy agent initialization via properties:

- `planning_agent` — single instance
- `builder` — single PersistentAgent instance
- `code_reviewer` — **creates FRESH EphemeralAgent each access**
- `spec_reviewer` — **creates FRESH EphemeralAgent each access**
- `spec_manager` — single instance

Callbacks: `on_escalation`, `on_step_complete`, `on_rate_limit`
Rate limit chain: BaseAgent._on_rate_limit → orchestrator → daemon broadcast → GUI

## Models — Critical Shapes

**Do NOT guess these. Read `core/models.py`.**

- `ReviewQueueItem` — requires `queued_at: datetime` (NOT optional)
- `SpecChangeProposal` — fields: `id`, `step_id`, `change_type`, `section`, `proposed_text`, `rationale`
- `BuildStep` — single step with dependencies and StepStatus enum
- `Finding` — severity (FindingSeverity), category (FindingCategory), location
- `Escalation` — id, type (EscalationType), urgency, question, options

## Conventions

### Naming

| Type | Convention | Example |
|---|---|---|
| Agent classes | `{Name}Agent` | `CodeReviewerAgent` |
| Test files | `test_{module}.py` | `test_agents_base.py` |
| Test classes | `Test{Feature}` | `TestBaseAgent` |
| Private methods | `_snake_case` | `_call_api()` |
| Constants | `UPPER_CASE` | `CLAUDE_OPUS_4_6` |

### Agent Invocation

In orchestrator code, always use `invoke()` — never `_call_api()` directly. `invoke()` is the
public API, tests mock it cleanly, and it handles metrics/transcripts.

### Testing Patterns

```python
# ALWAYS patch AsyncAnthropic BEFORE creating the agent
with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
    agent = SomeAgent(model="test-model")

# Mock invoke() → returns (response_text, AgentMetrics) tuple
agent.invoke = AsyncMock(return_value=("response text", mock_metrics))

# Mock _call_api() → returns (text, in_tokens, out_tokens, cache_create, cache_read) 5-tuple
agent._call_api = AsyncMock(return_value=("text", 100, 50, 0, 0))

# Streaming: mock client.messages.stream + __aenter__/__aexit__ + get_final_message
```

Integration tests mock `code_reviewer` property at class level:
`patch.object(VDDOrchestrator, "code_reviewer", new_callable=...)`

### History & Tracking

- `history_mgr.record(HistoryNodeType.*, data_dict)` — HistoryNodeType is an enum
- `TrackingDatabase.record_event(event_id, ...)` — event_id is the FIRST param

### Backward Compatibility

"adversary" was renamed to "reviewer" across the codebase. `config.py` and `formula.py` have
fallbacks for old config keys — don't remove them.

## Model Configuration

| Role | Model |
|---|---|
| Planning / Review | `claude-opus-4-6` |
| Builder | `claude-sonnet-4-5-20250929` |
| All calls | `service_tier="auto"` |

## Commands

```bash
# Install
uv sync --all-extras

# Test
pytest                              # all tests
pytest --cov=src/quacking          # with coverage
pytest tests/integration/           # integration only

# Quality
ruff check src/ && ruff format src/ && mypy src/

# CLI
quacking init | run --spec FILE | status | daemon | gui | doctor
```

## Common Pitfalls

1. **CLI daemon has multiple `VDDOrchestrator` creation sites** — grep for all when adding callbacks
2. **EphemeralAgent clears messages before each invoke** — don't rely on prior conversation state
3. **Context isolation** — Builder has NO access to orchestrator repo or canonical spec
4. **ReviewQueueItem.queued_at** — is required, not optional. Tests will fail silently if missing.
5. **Don't batch-create agents** — use the orchestrator's lazy properties
