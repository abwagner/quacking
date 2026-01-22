# Feud TDD - Remaining Work Items

**Last Updated:** January 21, 2026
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

### Unit Tests - Agents

#### `agents/base.py` - No tests
- `Agent` base class needs unit tests for:
  - `_call_api()` - retry logic, rate limit handling, connection errors
  - `queue_for_batch()` - batch request queueing
  - `process_batch_result()` - result processing, metrics tracking
  - `_invoke_via_batch()` - batch mode execution flow
  - `invoke_batch_parallel()` - parallel batch execution for multiple prompts
  - `_parse_json_response()` - JSON extraction from markdown blocks
  - `_extract_code_blocks()` - code block parsing
  - `checkpoint_state()` / `restore_state()` - state serialization (PersistentAgent)

#### `agents/builder.py` - No tests
- `BuilderAgent` class needs unit tests for:
  - `execute_step()` - step execution with/without sub-tasks
  - `_execute_sub_tasks()` - sub-task orchestration with parallel batching
  - `_execute_simple_step()` - direct step execution
  - `_parse_builder_response()` - response parsing
  - `apply_file_changes()` - file creation/modification

#### `agents/code_adversary.py` - No tests
- `CodeAdversaryAgent` class needs unit tests for:
  - `evaluate()` - code review execution
  - Response parsing for findings, adversarial tests

#### `agents/spec_adversary.py` - No tests
- `SpecAdversaryAgent` class needs unit tests for:
  - `evaluate()` - spec evaluation execution
  - Response parsing for decisions, escalations

#### `agents/planning.py` - No tests
- `PlanningAgent` class needs unit tests for:
  - `create_plan()` - build plan generation
  - Response parsing for steps, CI config, builder spec

#### `agents/spec_manager.py` - No tests
- `SpecManagerAgent` class needs unit tests for:
  - `process()` - feedback generation
  - Response parsing for spec updates, verdicts

### Unit Tests - CLI

#### `cli.py` - No tests
- CLI commands need unit tests for:
  - `init` - directory creation, config file generation
  - `run` - spec loading, orchestrator startup
  - `status` - state file reading, JSON output
  - `pause` / `resume` - signal file creation/removal
  - `escalations` - listing and resolution
  - `doctor` - system prerequisite checking
  - `daemon` - WebSocket message handling (`_handle_daemon_message()`)
  - `history` - DAG export formatting
  - `metrics` - metrics display

### Unit Tests - GUI

#### `gui/client.py` - No tests
- `FeudDaemonClient` class needs unit tests for:
  - `connect()` / `disconnect()` - connection lifecycle
  - `_send_request()` - request/response correlation
  - `get_status()` - status parsing
  - `start()` - orchestration start
  - `get_escalations()` / `resolve_escalation()` - escalation handling
  - `get_progress()` - step progress parsing
  - `get_metrics()` - metrics parsing
  - Timeout handling, reconnection logic

#### `gui/app.py` - No tests
- Streamlit app needs unit tests for:
  - `open_folder_dialog()` - AppleScript execution (macOS only)
  - State management and session state handling

### Unit Tests - Skills

#### `skills/spec_writing.py` - No tests
- `SpecWriterSkill` class needs unit tests for:
  - `start_session()` - session initialization
  - `process_input()` - conversation handling per phase
  - `generate_spec()` - specification generation
  - `_build_generation_context()` - context assembly
  - `_extract_spec_from_response()` - spec extraction
  - State serialization (`to_dict()` / `from_dict()`)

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
