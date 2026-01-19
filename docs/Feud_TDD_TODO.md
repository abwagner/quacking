# Feud TDD - Remaining Work Items

**Last Updated:** January 19, 2026

---

## Test Status

**Result: 40 passed, 23 failed**

### Failed Tests - API Mismatches

Tests using outdated APIs that need to be updated to match current implementation:

- [ ] `tests/test_models.py::TestBuildStep::test_create_step` - Missing `component` and `dependencies` args
- [ ] `tests/test_models.py::TestBuildStep::test_step_with_dependencies` - Missing `component` arg
- [ ] `tests/test_models.py::TestBuildPlan::test_create_plan` - BuildStep API mismatch
- [ ] `tests/test_models.py::TestBuildPlan::test_get_step` - BuildStep API mismatch
- [ ] `tests/test_config.py::TestFeudConfig::test_default_config` - Expected `claude-opus-4` but got `claude-sonnet-4`
- [ ] `tests/test_config.py::TestFeudConfig::test_batching_config` - `BatchingConfig` doesn't accept `enabled` kwarg
- [ ] `tests/regression/test_regressions.py::TestStepDependencyOrdering::test_dependent_step_not_eligible_before_dependency` - BuildStep API
- [ ] `tests/regression/test_regressions.py::TestStepDependencyOrdering::test_dependent_step_eligible_after_dependency_complete` - BuildStep API
- [ ] `tests/regression/test_regressions.py::TestEscalationBlocking::test_blocking_escalation_halts_progress` - `create_escalation()` doesn't accept `blocking` kwarg
- [ ] `tests/regression/test_regressions.py::TestEscalationBlocking::test_non_blocking_escalation_allows_progress` - EscalationHandler API
- [ ] `tests/regression/test_regressions.py::TestEscalationBlocking::test_resolved_escalation_unblocks` - EscalationHandler API
- [ ] `tests/regression/test_regressions.py::TestBatchingBypass::test_critical_path_bypasses_batching` - BuildStep doesn't accept `estimated_lines_of_code`
- [ ] `tests/regression/test_regressions.py::TestBatchingBypass::test_high_complexity_bypasses_batching` - BuildStep API
- [ ] `tests/regression/test_regressions.py::TestConcurrentStepSafety::test_builder_busy_prevents_new_assignment` - BuildStep API
- [ ] `tests/regression/test_regressions.py::TestConcurrentStepSafety::test_step_completion_frees_builder` - BuildStep API

### Failed Tests - Mocking/Setup Issues

Tests that need fixture or mocking updates:

- [ ] `tests/integration/test_orchestration_flow.py::TestOrchestrationFlow::test_complete_build_flow` - `planning_agent` is a property, can't be patched directly
- [ ] `tests/integration/test_orchestration_flow.py::TestOrchestrationFlow::test_build_with_ci_failure` - Same property patching issue
- [ ] `tests/integration/test_orchestration_flow.py::TestErrorRecovery::test_builder_failure_triggers_retry` - Same property patching issue
- [ ] `tests/integration/test_orchestration_flow.py::TestComponentInteraction::test_context_manager_provides_isolation` - BuildStep API
- [ ] `tests/integration/test_orchestration_flow.py::TestComponentInteraction::test_history_manager_records_events` - Missing canonical spec file in temp dir
- [ ] `tests/integration/test_orchestration_flow.py::TestComponentInteraction::test_escalation_handler_blocks_progress` - EscalationHandler API
- [ ] `tests/regression/test_regressions.py::TestContextIsolation::test_builder_context_excludes_canonical_spec` - Temp dir not initialized as git repo
- [ ] `tests/regression/test_regressions.py::TestContextIsolation::test_adversary_has_access_to_canonical` - Temp dir not initialized as git repo

### Warnings

- `TestSuiteResults` dataclass in `models.py` is being collected as a test class (rename to avoid `Test` prefix)

---

## Requires Benchmarking

These will be determined after running the benchmark project:

- [ ] **Model Selection Defaults** - Section 7.A
- [ ] **Effectiveness KPI Targets** - Section 9.2
- [ ] **Batching Configuration** - Section 10.4

## Deferred

- [ ] **Multi-Project Orchestration** - Focus on single-project for now

## Implementation

- [ ] **Specification Writing Skill** - Implement the interactive workflow for creating canonical specifications
- [ ] **GitHub Projects Setup Automation** - Create setup scripts per GitHub Projects Integration document

## Documentation

- [ ] **Troubleshooting Guide** - Common issues and solutions
