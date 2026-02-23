"""Tests for Code Reviewer Agent."""

import json
from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest

from quacking.agents.base import AgentError, AgentMetrics
from quacking.agents.code_reviewer import (
    CodeReviewerAgent,
    CodeReviewResult,
)
from quacking.core.models import (
    CIResults,
    CodeReviewerContext,
    FindingCategory,
    FindingSeverity,
    SuiteResults,
)


class TestCodeReviewResult:
    """Tests for CodeReviewResult dataclass."""

    def test_create_result(self):
        from quacking.core.models import CodeReviewerOutput

        output = CodeReviewerOutput(
            step_id="step-1",
            findings=[],
            verdict="pass",
        )
        metrics = AgentMetrics(agent_type="code_reviewer", model="test")

        result = CodeReviewResult(output=output, metrics=metrics)

        assert result.output.step_id == "step-1"
        assert result.output.verdict == "pass"


class TestCodeReviewerAgent:
    """Tests for CodeReviewerAgent class."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield CodeReviewerAgent(model="test-model")

    def test_agent_type(self, agent):
        assert agent.agent_type == "code_reviewer"

    def test_default_system_prompt(self, agent):
        prompt = agent._default_system_prompt()
        assert "Code Reviewer" in prompt
        assert "Canonical Specification" in prompt
        assert "review" in prompt.lower()

    def test_system_prompt_includes_review_dimensions(self, agent):
        prompt = agent._default_system_prompt()
        assert "Spec Compliance" in prompt
        assert "Code Quality" in prompt
        assert "Goal Alignment" in prompt
        assert "dimension" in prompt.lower()

    def test_system_prompt_requires_dimension_coverage(self, agent):
        prompt = agent._default_system_prompt()
        assert "dimension_coverage" in prompt


class TestCodeReviewerPromptBuilding:
    """Tests for prompt building methods."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield CodeReviewerAgent(model="test-model")

    @pytest.fixture
    def context(self):
        ci_results = CIResults(
            commit_hash="abc123",
            timestamp=datetime.now(),
            lint_passed=True,
            type_check_passed=True,
            coverage_overall=85.0,
            unit_tests=SuiteResults(total=10, passed=10, failed=0, skipped=0, duration_seconds=1.0),
        )
        return CodeReviewerContext(
            canonical_spec="# Canonical\nREQ-001: Must validate input",
            builder_spec="# Builder\nREQ-001: Validate user input",
            code_diff="+def validate(x):\n+    return x is not None",
            ci_results=ci_results,
            step_id="step-1",
            commit_hash="abc123",
        )

    def test_build_review_prompt(self, agent, context):
        prompt = agent._build_review_prompt(context)

        assert "Canonical Specification" in prompt
        assert "Builder Specification" in prompt
        assert "step-1" in prompt
        assert "abc123" in prompt
        assert "Code Changes" in prompt

    def test_build_batch_prompt(self, agent, context):
        contexts = [context]
        prompt = agent._build_batch_prompt(contexts)

        assert "Canonical Specification (shared)" in prompt
        assert "step-1" in prompt
        assert "by_step" in prompt


class TestCodeReviewerSpecChangesInPrompt:
    """Tests for spec_changes inclusion in review prompt."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield CodeReviewerAgent(model="test-model")

    def test_prompt_includes_spec_changes(self, agent):
        from quacking.core.models import SpecChangeProposal

        context = CodeReviewerContext(
            canonical_spec="# Canonical",
            builder_spec="# Builder",
            code_diff="+code",
            ci_results=None,
            step_id="step-1",
            commit_hash="abc123",
            spec_changes=[
                SpecChangeProposal(
                    id="SC-001",
                    step_id="step-1",
                    change_type="clarification",
                    section="## API",
                    proposed_text="Add rate limiting to endpoints",
                    rationale="Required for production readiness",
                ),
            ],
        )

        prompt = agent._build_review_prompt(context)

        assert "Proposed Specification Changes" in prompt
        assert "SC-001" in prompt
        assert "clarification" in prompt
        assert "Add rate limiting to endpoints" in prompt
        assert "Required for production readiness" in prompt

    def test_prompt_without_spec_changes(self, agent):
        context = CodeReviewerContext(
            canonical_spec="# Canonical",
            builder_spec="# Builder",
            code_diff="+code",
            ci_results=None,
            step_id="step-1",
            commit_hash="abc123",
            spec_changes=None,
        )

        prompt = agent._build_review_prompt(context)

        assert "Proposed Specification Changes" not in prompt

    def test_system_prompt_mentions_spec_changes(self, agent):
        prompt = agent._default_system_prompt()
        assert "specification changes" in prompt.lower()


class TestCodeReviewerCIFormatting:
    """Tests for CI results formatting."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield CodeReviewerAgent(model="test-model")

    def test_format_ci_results_full(self, agent):
        ci_results = CIResults(
            commit_hash="abc123",
            timestamp=datetime.now(),
            lint_passed=True,
            type_check_passed=False,
            coverage_overall=75.5,
            unit_tests=SuiteResults(total=20, passed=18, failed=2, skipped=0, duration_seconds=2.5),
            pre_commit_errors=["error1", "error2"],
        )

        formatted = agent._format_ci_results(ci_results)

        assert "abc123" in formatted
        assert "Lint:" in formatted
        assert "✓" in formatted  # lint passed
        assert "✗" in formatted  # type check failed
        assert "75.5%" in formatted
        assert "18/20" in formatted
        assert "error1" in formatted

    def test_format_ci_results_none(self, agent):
        formatted = agent._format_ci_results(None)
        assert "No CI results" in formatted


class TestCodeReviewerFindingsParsing:
    """Tests for findings parsing."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield CodeReviewerAgent(model="test-model")

    def test_parse_findings_complete(self, agent):
        findings_data = [
            {
                "id": "F-001",
                "category": "spec_violation",
                "severity": "high",
                "description": "Missing input validation",
                "evidence": "Function accepts any input",
                "code_location": {"file": "src/main.py", "line_start": 10, "line_end": 15},
                "canonical_citations": ["REQ-001"],
                "blocking": True,
            }
        ]

        findings = agent._parse_findings("step-1", "abc123", findings_data)

        assert len(findings) == 1
        assert findings[0].id == "F-001"
        assert findings[0].category == FindingCategory.SPEC_VIOLATION
        assert findings[0].severity == FindingSeverity.HIGH
        assert findings[0].blocking is True
        assert findings[0].code_location.file_path == "src/main.py"
        assert findings[0].canonical_citations == ["REQ-001"]

    def test_parse_findings_minimal(self, agent):
        findings_data = [
            {
                "description": "Some issue",
            }
        ]

        findings = agent._parse_findings("step-2", "def456", findings_data)

        assert len(findings) == 1
        assert findings[0].description == "Some issue"
        assert findings[0].category == FindingCategory.LOGIC_GAP  # Default
        assert findings[0].severity == FindingSeverity.MEDIUM  # Default

    def test_parse_findings_empty(self, agent):
        findings = agent._parse_findings("step-1", "abc123", [])
        assert findings == []

    def test_parse_findings_all_categories(self, agent):
        categories = [
            "spec_violation",
            "spec_drift",
            "logic_gap",
            "edge_case",
            "security",
            "performance",
        ]

        for cat in categories:
            findings_data = [{"category": cat, "description": f"Test {cat}"}]
            findings = agent._parse_findings("step-1", "abc", findings_data)
            # Should not raise and should parse correctly
            assert len(findings) == 1

    def test_parse_findings_with_dimension(self, agent):
        """Test that dimension field is parsed from findings."""
        findings_data = [
            {
                "description": "Missing validation",
                "category": "spec_violation",
                "severity": "high",
                "dimension": "spec_compliance",
            },
            {
                "description": "Unhandled edge case",
                "category": "edge_case",
                "severity": "medium",
                "dimension": "code_quality",
            },
            {
                "description": "Doesn't match user intent",
                "category": "logic_gap",
                "severity": "medium",
                "dimension": "goal_alignment",
            },
        ]
        findings = agent._parse_findings("step-1", "abc123", findings_data)
        assert findings[0].dimension == "spec_compliance"
        assert findings[1].dimension == "code_quality"
        assert findings[2].dimension == "goal_alignment"

    def test_parse_findings_dimension_defaults_to_none(self, agent):
        """Test that dimension defaults to None for backward compat."""
        findings_data = [{"description": "Old-style finding"}]
        findings = agent._parse_findings("step-1", "abc123", findings_data)
        assert findings[0].dimension is None


class TestCodeReviewerTestParsing:
    """Tests for review test parsing."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield CodeReviewerAgent(model="test-model")

    def test_parse_review_tests(self, agent):
        tests_data = [
            {
                "name": "test_empty_input",
                "description": "Test with empty input",
                "test_code": "def test_empty():\n    assert func('') == False",
                "target_requirement": "REQ-001",
                "expected_to_fail": True,
            }
        ]

        tests = agent._parse_review_tests(tests_data)

        assert len(tests) == 1
        assert tests[0].name == "test_empty_input"
        assert tests[0].expected_to_fail is True
        assert "def test_empty" in tests[0].test_code

    def test_parse_review_tests_minimal(self, agent):
        tests_data = [{}]

        tests = agent._parse_review_tests(tests_data)

        assert len(tests) == 1
        assert tests[0].name == "test_review"  # Default

    def test_parse_review_tests_empty(self, agent):
        tests = agent._parse_review_tests([])
        assert tests == []


class TestCodeReviewerEvaluation:
    """Tests for code evaluation."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield CodeReviewerAgent(model="test-model")

    @pytest.fixture
    def context(self):
        ci_results = CIResults(
            commit_hash="abc123",
            timestamp=datetime.now(),
            lint_passed=True,
            type_check_passed=True,
            coverage_overall=90.0,
        )
        return CodeReviewerContext(
            canonical_spec="# Spec\nREQ-001: Validate",
            builder_spec="# Builder\nREQ-001: Validate",
            code_diff="+code changes",
            ci_results=ci_results,
            step_id="step-1",
            commit_hash="abc123",
        )

    @pytest.mark.asyncio
    async def test_evaluate_success(self, agent, context):
        mock_response = json.dumps(
            {
                "findings": [
                    {
                        "id": "F-001",
                        "category": "logic_gap",
                        "severity": "medium",
                        "description": "Missing null check",
                    }
                ],
                "review_tests": [],
                "verdict": "pass",
                "summary": "Minor issues found",
            }
        )
        agent.invoke = AsyncMock(
            return_value=(
                mock_response,
                AgentMetrics(
                    agent_type="code_reviewer", model="test", input_tokens=100, output_tokens=200
                ),
            )
        )

        result = await agent.evaluate(context)

        assert result.output.verdict == "pass"
        assert len(result.output.findings) == 1
        assert result.output.findings[0].id == "F-001"

    @pytest.mark.asyncio
    async def test_evaluate_with_findings(self, agent, context):
        mock_response = json.dumps(
            {
                "findings": [
                    {
                        "id": "F-001",
                        "category": "spec_violation",
                        "severity": "critical",
                        "description": "Critical issue",
                        "blocking": True,
                    },
                    {
                        "id": "F-002",
                        "category": "edge_case",
                        "severity": "low",
                        "description": "Minor issue",
                    },
                ],
                "review_tests": [
                    {
                        "name": "test_edge",
                        "description": "Test edge case",
                        "test_code": "assert False",
                        "expected_to_fail": True,
                    }
                ],
                "verdict": "fail",
                "summary": "Critical issues found",
            }
        )
        agent.invoke = AsyncMock(
            return_value=(mock_response, AgentMetrics(agent_type="code_reviewer", model="test"))
        )

        result = await agent.evaluate(context)

        assert result.output.verdict == "fail"
        assert len(result.output.findings) == 2
        assert len(result.output.review_tests) == 1
        assert result.output.findings[0].blocking is True

    @pytest.mark.asyncio
    async def test_evaluate_parse_error(self, agent, context):
        agent.invoke = AsyncMock(
            return_value=(
                "invalid json response",
                AgentMetrics(agent_type="code_reviewer", model="test"),
            )
        )

        with pytest.raises(AgentError, match="Failed to parse"):
            await agent.evaluate(context)

    @pytest.mark.asyncio
    async def test_evaluate_with_dimension_coverage(self, agent, context):
        """Test that dimension_coverage is parsed from review output."""
        mock_response = json.dumps(
            {
                "findings": [
                    {
                        "id": "F-001",
                        "category": "spec_violation",
                        "severity": "high",
                        "description": "Missing requirement",
                        "dimension": "spec_compliance",
                    }
                ],
                "review_tests": [],
                "verdict": "fail",
                "summary": "Spec compliance issue",
                "dimension_coverage": {
                    "spec_compliance": "covered",
                    "code_quality": "no_findings",
                    "goal_alignment": "covered",
                },
            }
        )
        agent.invoke = AsyncMock(
            return_value=(mock_response, AgentMetrics(agent_type="code_reviewer", model="test"))
        )

        result = await agent.evaluate(context)

        assert result.output.dimension_coverage["spec_compliance"] == "covered"
        assert result.output.dimension_coverage["code_quality"] == "no_findings"
        assert result.output.dimension_coverage["goal_alignment"] == "covered"
        assert result.output.findings[0].dimension == "spec_compliance"


class TestCodeReviewerBatchEvaluation:
    """Tests for batch evaluation."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield CodeReviewerAgent(model="test-model")

    @pytest.fixture
    def contexts(self):
        ci_results = CIResults(
            commit_hash="abc123",
            timestamp=datetime.now(),
            lint_passed=True,
            type_check_passed=True,
            coverage_overall=80.0,
        )
        return [
            CodeReviewerContext(
                canonical_spec="# Spec",
                builder_spec="# Builder",
                code_diff="+code1",
                ci_results=ci_results,
                step_id="step-1",
                commit_hash="abc123",
            ),
            CodeReviewerContext(
                canonical_spec="# Spec",
                builder_spec="# Builder",
                code_diff="+code2",
                ci_results=ci_results,
                step_id="step-2",
                commit_hash="def456",
            ),
        ]

    @pytest.mark.asyncio
    async def test_evaluate_batch_empty(self, agent):
        results = await agent.evaluate_batch([])
        assert results == {}

    @pytest.mark.asyncio
    async def test_evaluate_batch_single(self, agent, contexts):
        mock_response = json.dumps(
            {
                "findings": [],
                "review_tests": [],
                "verdict": "pass",
                "summary": "OK",
            }
        )
        agent.invoke = AsyncMock(
            return_value=(mock_response, AgentMetrics(agent_type="code_reviewer", model="test"))
        )

        results = await agent.evaluate_batch([contexts[0]])

        assert len(results) == 1
        assert "step-1" in results

    @pytest.mark.asyncio
    async def test_evaluate_batch_multiple(self, agent, contexts):
        mock_response = json.dumps(
            {
                "by_step": {
                    "step-1": {
                        "findings": [
                            {
                                "id": "F-1",
                                "description": "Issue 1",
                                "category": "logic_gap",
                                "severity": "low",
                            }
                        ],
                        "review_tests": [],
                        "verdict": "pass",
                        "summary": "OK",
                    },
                    "step-2": {
                        "findings": [],
                        "review_tests": [],
                        "verdict": "pass",
                        "summary": "OK",
                    },
                },
                "cross_step_findings": [],
            }
        )
        agent.invoke = AsyncMock(
            return_value=(
                mock_response,
                AgentMetrics(
                    agent_type="code_reviewer", model="test", input_tokens=200, output_tokens=400
                ),
            )
        )

        results = await agent.evaluate_batch(contexts)

        assert len(results) == 2
        assert "step-1" in results
        assert "step-2" in results
        assert len(results["step-1"].output.findings) == 1
        assert len(results["step-2"].output.findings) == 0

    @pytest.mark.asyncio
    async def test_evaluate_batch_with_cross_step_findings(self, agent, contexts):
        mock_response = json.dumps(
            {
                "by_step": {
                    "step-1": {
                        "findings": [],
                        "review_tests": [],
                        "verdict": "pass",
                        "summary": "OK",
                    },
                    "step-2": {
                        "findings": [],
                        "review_tests": [],
                        "verdict": "pass",
                        "summary": "OK",
                    },
                },
                "cross_step_findings": [
                    {
                        "id": "XF-1",
                        "affected_steps": ["step-1", "step-2"],
                        "category": "spec_drift",
                        "severity": "medium",
                        "description": "API inconsistency across steps",
                    }
                ],
            }
        )
        agent.invoke = AsyncMock(
            return_value=(mock_response, AgentMetrics(agent_type="code_reviewer", model="test"))
        )

        results = await agent.evaluate_batch(contexts)

        # Cross-step findings should be added to relevant steps
        assert len(results["step-1"].output.cross_step_findings) == 1
        assert len(results["step-2"].output.cross_step_findings) == 1
