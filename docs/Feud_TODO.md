# Feud TDD - Remaining Work Items

**Last Updated:** January 20, 2026
---
DO NOT UNDER ANY CIRCUMSTANCES USE THIS IS A CHECKLIST
DO NOT ADD CHECKBOXES
DO NOT LEAVE COMPLETED TASKS ON THIS LIST
---

## Requires Benchmarking

These will be determined after running the benchmark project:

- **Model Selection Defaults** - Section 7.A
- **Effectiveness KPI Targets** - Section 9.2
- **Batching Configuration** - Section 10.4

## In Progress

### WAL Persistence System
- Integrate WAL with orchestrator
- Add `feud resume` CLI command
- Add `feud wal list` and `feud wal compact` CLI commands

### Formulas / Skills System
- Implement `feud formula` CLI commands
- Integrate formulas with Planning Agent

## GUI Improvements

- **Folder picker Browse button** - Currently using AppleScript dialog; needs testing and may need alternative approach
- **Show folder location on project page** - Display where the project repo is located
- **Add GitHub link on project page** - Allow linking to remote repository

## Deferred / Future Work

- **Multi-Project Orchestration** - Focus on single-project for now
- **Multi-project GUI listing** - `get_projects_list()` currently checks single daemon; needs daemon-side multi-project support
- **Complexity estimation** - `_estimate_complexity()` in work_scheduler.py returns hardcoded `200`; could parse actual git diff stats
- **Git Worktree Persistence** - Alternative to WAL for parallel agent scenarios (Gas Town style)
