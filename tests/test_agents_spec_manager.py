"""Tests for Specification Manager Agent."""

import json
from unittest.mock import AsyncMock, patch

import pytest

from quacking.agents.base import AgentMetrics
from quacking.agents.spec_manager import (
    FeedbackGenerationResult,
    SpecManagerAgent,
)
from quacking.core.models import (
    CodeReviewerOutput,
    EscalationType,
    EscalationUrgency,
    Finding,
    FindingCategory,
    FindingSeverity,
    SpecChangeDecision,
    SpecManagerContext,
    SpecManagerOutput,
    SpecReviewerOutput,
)


class TestFeedbackGenerationResult:
    """Tests for FeedbackGenerationResult dataclass."""

    def test_create_result(self):
        output = SpecManagerOutput(
            step_id="step-1",
            builder_spec_updates=[],
            feedback_document="# Feedback",
        )
        metrics = AgentMetrics(agent_type="spec_manager", model="test")

        result = FeedbackGenerationResult(
            output=output,
            feedback_document="# Feedback",
            metrics=metrics,
        )

        assert result.output.step_id == "step-1"
        assert result.feedback_document == "# Feedback"


class TestSpecManagerAgent:
    """Tests for SpecManagerAgent class."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield SpecManagerAgent(model="test-model")

    def test_agent_type(self, agent):
        assert agent.agent_type == "spec_manager"

    def test_default_system_prompt(self, agent):
        prompt = agent._default_system_prompt()
        assert "Specification Manager" in prompt
        assert "Verification-Driven Development" in prompt
        assert "Specification Synchronization" in prompt
        assert "Feedback Document Generation" in prompt
        assert "Transformation Rules" in prompt


class TestSpecManagerProcess:
    """Tests for process method."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield SpecManagerAgent(model="test-model")

    @pytest.fixture
    def context(self):
        code_eval = CodeReviewerOutput(
            step_id="step-1",
            findings=[
                Finding(
                    id="F-001",
                    category=FindingCategory.LOGIC_GAP,
                    severity=FindingSeverity.MEDIUM,
                    description="Missing null check",
                    step_id="step-1",
                    commit_hash="abc123",
                ),
            ],
            verdict="pass",
        )
        return SpecManagerContext(
            canonical_spec="# Canonical",
            builder_spec="# Builder",
            spec_eval=None,
            code_eval=code_eval,
            step_id="step-1",
        )

    @pytest.mark.asyncio
    async def test_process_json_response(self, agent, context):
        mock_response = json.dumps(
            {
                "spec_updates": ["Update section 2.1"],
                "verdict": "pass",
                "proceed_to": "step-2",
                "feedback_document": "# Feedback\n\nAll checks passed.",
                "escalations": [],
            }
        )
        agent.invoke = AsyncMock(
            return_value=(
                mock_response,
                AgentMetrics(
                    agent_type="spec_manager", model="test", input_tokens=200, output_tokens=100
                ),
            )
        )

        result = await agent.process(context)

        assert result.output.verdict == "pass"
        assert result.output.proceed_to == "step-2"
        assert "Update section 2.1" in result.output.builder_spec_updates
        assert "All checks passed" in result.feedback_document

    @pytest.mark.asyncio
    async def test_process_plain_text_fallback(self, agent, context):
        # When JSON parsing fails, should use plain text as feedback
        agent.invoke = AsyncMock(
            return_value=(
                "# Feedback\n\nThe implementation looks good.",
                AgentMetrics(agent_type="spec_manager", model="test"),
            )
        )

        result = await agent.process(context)

        assert result.feedback_document == "# Feedback\n\nThe implementation looks good."
        assert result.output.verdict == "pass"  # No blocking findings

    @pytest.mark.asyncio
    async def test_process_plain_text_with_blocking_findings(self, agent):
        code_eval = CodeReviewerOutput(
            step_id="step-1",
            findings=[
                Finding(
                    id="F-001",
                    category=FindingCategory.SPEC_VIOLATION,
                    severity=FindingSeverity.HIGH,
                    description="Critical issue",
                    step_id="step-1",
                    commit_hash="abc123",
                    blocking=True,
                ),
            ],
            verdict="fail",
        )
        context = SpecManagerContext(
            canonical_spec="# Canonical",
            builder_spec="# Builder",
            spec_eval=None,
            code_eval=code_eval,
            step_id="step-1",
        )

        agent.invoke = AsyncMock(
            return_value=(
                "Please fix the critical issue.",
                AgentMetrics(agent_type="spec_manager", model="test"),
            )
        )

        result = await agent.process(context)

        assert result.output.verdict == "fail"  # Has blocking findings

    @pytest.mark.asyncio
    async def test_process_with_escalations(self, agent, context):
        mock_response = json.dumps(
            {
                "spec_updates": [],
                "verdict": "fail",
                "proceed_to": None,
                "feedback_document": "# Feedback\n\nEscalation required.",
                "escalations": [
                    {
                        "id": "ESC-001",
                        "type": "subjective_decision",
                        "urgency": "high",
                        "context": "Ambiguous requirement",
                        "question": "How should we handle edge case X?",
                        "options": ["Option A", "Option B"],
                    }
                ],
            }
        )
        agent.invoke = AsyncMock(
            return_value=(mock_response, AgentMetrics(agent_type="spec_manager", model="test"))
        )

        result = await agent.process(context)

        assert len(result.output.escalations) == 1
        escalation = result.output.escalations[0]
        assert escalation.type == EscalationType.SUBJECTIVE_DECISION
        assert escalation.urgency == EscalationUrgency.HIGH
        assert len(escalation.options) == 2


class TestBuildProcessPrompt:
    """Tests for _build_process_prompt method."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield SpecManagerAgent(model="test-model")

    def test_includes_step_id(self, agent):
        code_eval = CodeReviewerOutput(step_id="step-1", findings=[], verdict="pass")
        context = SpecManagerContext(
            canonical_spec="# Canonical",
            builder_spec="# Builder",
            spec_eval=None,
            code_eval=code_eval,
            step_id="step-1",
        )

        prompt = agent._build_process_prompt(context)

        assert "## Step: step-1" in prompt

    def test_includes_spec_eval_decisions(self, agent):
        spec_eval = SpecReviewerOutput(
            step_id="step-1",
            decisions=[
                ("SC-001", SpecChangeDecision.APPROVE, "Valid expansion"),
                ("SC-002", SpecChangeDecision.REJECT, "Contradicts canonical"),
            ],
        )
        code_eval = CodeReviewerOutput(step_id="step-1", findings=[], verdict="pass")
        context = SpecManagerContext(
            canonical_spec="# Canonical",
            builder_spec="# Builder",
            spec_eval=spec_eval,
            code_eval=code_eval,
            step_id="step-1",
        )

        prompt = agent._build_process_prompt(context)

        assert "SC-001" in prompt
        assert "approve" in prompt
        assert "SC-002" in prompt
        assert "reject" in prompt

    def test_includes_code_findings(self, agent):
        code_eval = CodeReviewerOutput(
            step_id="step-1",
            findings=[
                Finding(
                    id="F-001",
                    category=FindingCategory.LOGIC_GAP,
                    severity=FindingSeverity.MEDIUM,
                    description="Missing validation",
                    step_id="step-1",
                    commit_hash="abc123",
                ),
            ],
            verdict="pass",
        )
        context = SpecManagerContext(
            canonical_spec="# Canonical",
            builder_spec="# Builder",
            spec_eval=None,
            code_eval=code_eval,
            step_id="step-1",
        )

        prompt = agent._build_process_prompt(context)

        assert "F-001" in prompt
        assert "logic_gap" in prompt
        assert "Missing validation" in prompt

    def test_includes_verdict(self, agent):
        code_eval = CodeReviewerOutput(step_id="step-1", findings=[], verdict="fail")
        context = SpecManagerContext(
            canonical_spec="# Canonical",
            builder_spec="# Builder",
            spec_eval=None,
            code_eval=code_eval,
            step_id="step-1",
        )

        prompt = agent._build_process_prompt(context)

        assert "## Code Reviewer Verdict: fail" in prompt


class TestFormatFindingsForPrompt:
    """Tests for _format_findings_for_prompt method."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield SpecManagerAgent(model="test-model")

    def test_empty_findings(self, agent):
        result = agent._format_findings_for_prompt([])
        assert result == "No findings."

    def test_format_single_finding(self, agent):
        findings = [
            Finding(
                id="F-001",
                category=FindingCategory.SPEC_VIOLATION,
                severity=FindingSeverity.HIGH,
                description="Missing feature",
                step_id="step-1",
                commit_hash="abc123",
                blocking=True,
                evidence="Function not implemented",
                canonical_citations=["REQ-001"],
            ),
        ]

        result = agent._format_findings_for_prompt(findings)

        assert "F-001" in result
        assert "spec_violation" in result
        assert "high" in result
        assert "True" in result  # blocking
        assert "Missing feature" in result
        assert "Function not implemented" in result
        assert "REQ-001" in result


class TestGenerateFeedbackDocument:
    """Tests for generate_feedback_document method."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield SpecManagerAgent(model="test-model")

    def test_pass_verdict(self, agent):
        doc = agent.generate_feedback_document(
            step_id="step-1",
            commit_hash="abc123",
            spec_updates=[],
            findings=[],
            verdict="pass",
        )

        assert "# Build Step step-1 Feedback" in doc
        assert "## Status: PASS" in doc
        assert "## Commit: abc123" in doc
        assert "Proceed to the next step" in doc

    def test_fail_verdict(self, agent):
        findings = [
            Finding(
                id="F-001",
                category=FindingCategory.LOGIC_GAP,
                severity=FindingSeverity.MEDIUM,
                description="Missing check",
                step_id="step-1",
                commit_hash="abc123",
                blocking=True,
            ),
        ]

        doc = agent.generate_feedback_document(
            step_id="step-1",
            commit_hash="abc123",
            spec_updates=[],
            findings=findings,
            verdict="fail",
        )

        assert "## Status: RETRY REQUIRED" in doc
        assert "## Required Corrections" in doc
        assert "Address the required corrections" in doc

    def test_includes_spec_updates(self, agent):
        doc = agent.generate_feedback_document(
            step_id="step-1",
            commit_hash="abc123",
            spec_updates=["Updated section 2.1", "Added clarification"],
            findings=[],
            verdict="pass",
        )

        assert "## Specification Updates Applied" in doc
        assert "Updated section 2.1" in doc
        assert "Added clarification" in doc

    def test_separates_blocking_and_non_blocking(self, agent):
        findings = [
            Finding(
                id="F-001",
                category=FindingCategory.SPEC_VIOLATION,
                severity=FindingSeverity.HIGH,
                description="Critical issue",
                step_id="step-1",
                commit_hash="abc123",
                blocking=True,
            ),
            Finding(
                id="F-002",
                category=FindingCategory.LOGIC_GAP,
                severity=FindingSeverity.LOW,
                description="Minor issue",
                step_id="step-1",
                commit_hash="abc123",
                blocking=False,
            ),
        ]

        doc = agent.generate_feedback_document(
            step_id="step-1",
            commit_hash="abc123",
            spec_updates=[],
            findings=findings,
            verdict="fail",
        )

        assert "## Required Corrections" in doc
        assert "## Observations (Non-blocking)" in doc


class TestTransformFindingToGuidance:
    """Tests for _transform_finding_to_guidance method."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield SpecManagerAgent(model="test-model")

    def test_spec_violation(self, agent):
        finding = Finding(
            id="F-001",
            category=FindingCategory.SPEC_VIOLATION,
            severity=FindingSeverity.HIGH,
            description="Missing input validation",
            step_id="step-1",
            commit_hash="abc123",
        )

        result = agent._transform_finding_to_guidance(finding)

        assert "Implementation does not match specification" in result
        assert "Missing input validation" in result

    def test_spec_drift(self, agent):
        finding = Finding(
            id="F-001",
            category=FindingCategory.SPEC_DRIFT,
            severity=FindingSeverity.MEDIUM,
            description="API changed without approval",
            step_id="step-1",
            commit_hash="abc123",
        )

        result = agent._transform_finding_to_guidance(finding)

        assert "Deviation from specification" in result

    def test_security_finding(self, agent):
        finding = Finding(
            id="F-001",
            category=FindingCategory.SECURITY,
            severity=FindingSeverity.CRITICAL,
            description="SQL injection vulnerability",
            step_id="step-1",
            commit_hash="abc123",
        )

        result = agent._transform_finding_to_guidance(finding)

        assert "Security review" in result
        assert "proper validation" in result

    def test_logic_gap(self, agent):
        finding = Finding(
            id="F-001",
            category=FindingCategory.LOGIC_GAP,
            severity=FindingSeverity.MEDIUM,
            description="Empty input not handled",
            step_id="step-1",
            commit_hash="abc123",
        )

        result = agent._transform_finding_to_guidance(finding)

        assert "Consider what happens when" in result

    def test_edge_case(self, agent):
        finding = Finding(
            id="F-001",
            category=FindingCategory.EDGE_CASE,
            severity=FindingSeverity.LOW,
            description="Null input case",
            step_id="step-1",
            commit_hash="abc123",
        )

        result = agent._transform_finding_to_guidance(finding)

        assert "Edge case to consider" in result


class TestCreateDiscoveryHint:
    """Tests for _create_discovery_hint method."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield SpecManagerAgent(model="test-model")

    def test_timing_hint(self, agent):
        finding = Finding(
            id="F-001",
            category=FindingCategory.SECURITY,
            severity=FindingSeverity.HIGH,
            description="Timing attack vulnerability in password comparison",
            step_id="step-1",
            commit_hash="abc123",
            canonical_citations=["TRAP-001-1"],
        )

        result = agent._transform_finding_to_guidance(finding)

        assert "constant-time comparison" in result

    def test_unicode_hint(self, agent):
        finding = Finding(
            id="F-001",
            category=FindingCategory.EDGE_CASE,
            severity=FindingSeverity.MEDIUM,
            description="Unicode normalization issue",
            step_id="step-1",
            commit_hash="abc123",
            canonical_citations=["EC-001-5"],
        )

        result = agent._transform_finding_to_guidance(finding)

        assert "international characters" in result

    def test_injection_hint(self, agent):
        finding = Finding(
            id="F-001",
            category=FindingCategory.SECURITY,
            severity=FindingSeverity.CRITICAL,
            description="Possible SQL injection in query",
            step_id="step-1",
            commit_hash="abc123",
            canonical_citations=["TRAP-002-1"],
        )

        result = agent._transform_finding_to_guidance(finding)

        assert "User input" in result
        assert "sanitized" in result

    def test_race_condition_hint(self, agent):
        finding = Finding(
            id="F-001",
            category=FindingCategory.LOGIC_GAP,
            severity=FindingSeverity.HIGH,
            description="Race condition in concurrent access",
            step_id="step-1",
            commit_hash="abc123",
            canonical_citations=["TRAP-003-1"],
        )

        result = agent._transform_finding_to_guidance(finding)

        assert "multiple requests" in result
        assert "concurrency" in result

    def test_generic_hint(self, agent):
        finding = Finding(
            id="F-001",
            category=FindingCategory.LOGIC_GAP,
            severity=FindingSeverity.MEDIUM,
            description="Some obscure issue",
            step_id="step-1",
            commit_hash="abc123",
            canonical_citations=["TRAP-004-1"],
        )

        result = agent._transform_finding_to_guidance(finding)

        assert "edge cases" in result
        assert "unexpected inputs" in result


class TestParseProcessResult:
    """Tests for _parse_process_result method."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield SpecManagerAgent(model="test-model")

    @pytest.fixture
    def context(self):
        code_eval = CodeReviewerOutput(step_id="step-1", findings=[], verdict="pass")
        return SpecManagerContext(
            canonical_spec="# Canonical",
            builder_spec="# Builder",
            spec_eval=None,
            code_eval=code_eval,
            step_id="step-1",
        )

    def test_parse_complete_result(self, agent, context):
        data = {
            "spec_updates": ["Update 1", "Update 2"],
            "verdict": "pass",
            "proceed_to": "step-2",
            "feedback_document": "# Feedback",
            "escalations": [],
        }
        metrics = AgentMetrics(
            agent_type="spec_manager", model="test", input_tokens=100, output_tokens=50
        )

        result = agent._parse_process_result(context, data, metrics)

        assert result.output.builder_spec_updates == ["Update 1", "Update 2"]
        assert result.output.verdict == "pass"
        assert result.output.proceed_to == "step-2"
        assert result.output.feedback_document == "# Feedback"
        assert result.output.input_tokens == 100
        assert result.output.output_tokens == 50

    def test_parse_with_escalations(self, agent, context):
        data = {
            "spec_updates": [],
            "verdict": "fail",
            "proceed_to": None,
            "feedback_document": "# Feedback",
            "escalations": [
                {
                    "id": "ESC-001",
                    "type": "spec_conflict",
                    "urgency": "high",
                    "context": "Conflicting requirements",
                    "question": "Which approach to use?",
                    "options": ["A", "B", "C"],
                }
            ],
        }
        metrics = AgentMetrics(agent_type="spec_manager", model="test")

        result = agent._parse_process_result(context, data, metrics)

        assert len(result.output.escalations) == 1
        esc = result.output.escalations[0]
        assert esc.type == EscalationType.SPEC_CONFLICT
        assert esc.urgency == EscalationUrgency.HIGH
        assert len(esc.options) == 3

    def test_parse_defaults(self, agent, context):
        data = {}
        metrics = AgentMetrics(agent_type="spec_manager", model="test")

        result = agent._parse_process_result(context, data, metrics)

        assert result.output.builder_spec_updates == []
        assert result.output.verdict == "fail"  # default
        assert result.output.proceed_to is None
        assert result.output.feedback_document == ""


class TestCreateResultFromText:
    """Tests for _create_result_from_text method."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield SpecManagerAgent(model="test-model")

    def test_no_blocking_findings_pass(self, agent):
        code_eval = CodeReviewerOutput(
            step_id="step-1",
            findings=[
                Finding(
                    id="F-001",
                    category=FindingCategory.LOGIC_GAP,
                    severity=FindingSeverity.LOW,
                    description="Minor issue",
                    step_id="step-1",
                    commit_hash="abc123",
                    blocking=False,
                ),
            ],
            verdict="pass",
        )
        context = SpecManagerContext(
            canonical_spec="# Canonical",
            builder_spec="# Builder",
            spec_eval=None,
            code_eval=code_eval,
            step_id="step-1",
        )
        metrics = AgentMetrics(agent_type="spec_manager", model="test")

        result = agent._create_result_from_text(context, "Feedback text", metrics)

        assert result.output.verdict == "pass"
        assert result.feedback_document == "Feedback text"

    def test_blocking_findings_fail(self, agent):
        code_eval = CodeReviewerOutput(
            step_id="step-1",
            findings=[
                Finding(
                    id="F-001",
                    category=FindingCategory.SPEC_VIOLATION,
                    severity=FindingSeverity.HIGH,
                    description="Critical issue",
                    step_id="step-1",
                    commit_hash="abc123",
                    blocking=True,
                ),
            ],
            verdict="fail",
        )
        context = SpecManagerContext(
            canonical_spec="# Canonical",
            builder_spec="# Builder",
            spec_eval=None,
            code_eval=code_eval,
            step_id="step-1",
        )
        metrics = AgentMetrics(agent_type="spec_manager", model="test")

        result = agent._create_result_from_text(context, "Feedback text", metrics)

        assert result.output.verdict == "fail"
