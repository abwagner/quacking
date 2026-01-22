# Feud TDD - Remaining Work Items

**Last Updated:** January 22, 2026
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

## In Progress

### Formulas / Skills System
- Implement `feud formula` CLI commands
- Integrate formulas with Planning Agent

## GUI Improvements

- **Folder picker Browse button** - Currently using AppleScript dialog; needs testing and may need alternative approach
- **Show folder location on project page** - Display where the project repo is located
- **Add GitHub link on project page** - Allow linking to remote repository

## Missing Test Coverage

### Integration Tests - Missing Scenarios

#### Batch API Integration
- End-to-end batch submission and polling
- Batch recovery after daemon restart
- Batch timeout handling

#### WAL Recovery Integration
- Orchestrator crash during Builder step
- Recovery from pending WAL operations

#### Formula Integration
- Formula loading and rendering in Planning Agent
- CI configuration from formulas applied correctly

#### Multi-step Build Flow
- Current integration test covers basic 2-step flow; needs:
  - Steps with multiple dependencies (diamond pattern)
  - Parallel step execution (when dependencies allow)
  - Step failure and retry flow
  - Maximum retry limit handling

#### Escalation Flow Integration
- Escalation blocking build progress
- Escalation resolution continuing build
- Multiple simultaneous escalations

#### CLI-to-Daemon Integration
- `feud run` starting daemon and orchestration
- `feud status` querying running daemon
- `feud escalations` resolving blocking escalation

### Regression Tests - Additional Coverage

#### REG-011: Batch API Cost Savings
- Verify batch mode applies 50% discount to costs
- Verify non-batch mode uses full pricing

#### REG-012: WAL Durability
- Verify fsync called on WAL writes
- Verify WAL survives process kill (SIGKILL)

#### REG-013: Formula Variable Substitution
- Verify `{{var}}` patterns replaced correctly
- Verify missing required variables raise error

#### REG-014: Git Manager Error Handling
- Verify non-repo path raises GitError
- Verify missing commit raises GitError
- Verify merge conflict detection

#### REG-015: CLI Error Messages
- Verify missing API key shows helpful message
- Verify missing spec file shows helpful message
- Verify daemon connection failure shows helpful message

## Deferred / Future Work

- **Multi-Project Orchestration** - Focus on single-project for now
- **Multi-project GUI listing** - `get_projects_list()` currently checks single daemon; needs daemon-side multi-project support
- **Complexity estimation** - `_estimate_complexity()` in work_scheduler.py returns hardcoded `200`; could parse actual git diff stats
- **Git Worktree Persistence** - Alternative to WAL for parallel agent scenarios (Gas Town style)
