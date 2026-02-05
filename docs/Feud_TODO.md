# Feud TDD - Remaining Work Items

**Last Updated:** February 5, 2026
---

DO NOT UNDER ANY CIRCUMSTANCES USE THIS AS A CHECKLIST
DO NOT ADD CHECKBOXES
DO NOT LEAVE COMPLETED TASKS ON THIS LIST
---

## Requires Benchmarking

These will be determined after running the benchmark project:

- **Model Selection Defaults** - Section 7.A
- **Effectiveness KPI Targets** - Section 9.2
- **Batching Configuration** - Section 10.4

## GUI Improvements

- **Folder picker Browse button** - Currently using AppleScript dialog; needs testing and may need alternative approach
- **Show folder location on project page** - Display where the project repo is located
- **Add GitHub link on project page** - Allow linking to remote repository

## Mypy Type Errors (159 remaining, down from 325)

Progress: 166 errors fixed (51% reduction)

Files fixed completely:

- src/feud/tracking/database.py
- src/feud/core/history_manager.py
- src/feud/core/persistence.py
- src/feud/core/approval.py
- src/feud/core/logging.py
- src/feud/core/models.py
- src/feud/core/context_manager.py
- src/feud/agents/code_adversary.py
- src/feud/core/ci_manager.py
- src/feud/core/git_manager.py
- src/feud/core/config.py
- src/feud/core/formula.py
- src/feud/core/escalation_handler.py
- src/feud/core/work_scheduler.py
- src/feud/agents/spec_manager.py
- src/feud/agents/spec_adversary.py
- src/feud/utils/tokens.py
- src/feud/core/auth.py

Remaining files (ordered by error count):

- **src/feud/gui/app.py** (75 errors) - Streamlit GUI with dynamic typing
- **src/feud/core/orchestrator.py** (32 errors) - Union-attr errors, missing type annotations
- **src/feud/gui/client.py** (14 errors) - Missing type params, incompatible types
- **src/feud/agents/base.py** (14 errors) - API type mismatches, missing annotations
- **src/feud/skills/spec_writing.py** (11 errors) - Missing type params
- **src/feud/cli.py** (11 errors) - Streamlit import stubs missing
- **src/feud/agents/builder.py** (10 errors) - Missing type params
- **src/feud/core/batch_api.py** (9 errors) - API arg type mismatches
- **src/feud/agents/planning.py** (8 errors) - Missing type params

## Deferred / Future Work

- **Multi-Project Orchestration** - Focus on single-project for now
- **Multi-project GUI listing** - `get_projects_list()` currently checks single daemon; needs daemon-side multi-project support
- **Complexity estimation** - `_estimate_complexity()` in work_scheduler.py returns hardcoded `200`; could parse actual git diff stats
- **Git Worktree Persistence** - Alternative to WAL for parallel agent scenarios (Gas Town style)
