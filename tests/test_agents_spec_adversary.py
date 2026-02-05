"""Tests for Specification Adversary Agent."""

import json
from unittest.mock import AsyncMock, patch

import pytest

from feud.agents.base import AgentError, AgentMetrics
from feud.agents.spec_adversary import (
    SpecAdversaryAgent,
    SpecEvaluationResult,
)
from feud.core.models import (
    EscalationType,
    EscalationUrgency,
    SpecAdversaryContext,
    SpecAdversaryOutput,
    SpecChangeDecision,
    SpecChangeProposal,
)


class TestSpecEvaluationResult:
    """Tests for SpecEvaluationResult dataclass."""

    def test_create_result(self):
        output = SpecAdversaryOutput(
            step_id="step-1",
            decisions=[],
            escalations=[],
        )
        metrics = AgentMetrics(agent_type="spec_adversary", model="test")

        result = SpecEvaluationResult(output=output, metrics=metrics)

        assert result.output.step_id == "step-1"
        assert result.output.decisions == []
        assert result.output.escalations == []


class TestSpecAdversaryAgent:
    """Tests for SpecAdversaryAgent class."""

    @pytest.fixture
    def agent(self):
        with patch("feud.agents.base.anthropic.AsyncAnthropic"):
            yield SpecAdversaryAgent(model="test-model")

    def test_agent_type(self, agent):
        assert agent.agent_type == "spec_adversary"

    def test_default_system_prompt(self, agent):
        prompt = agent._default_system_prompt()
        assert "Specification Adversary" in prompt
        assert "Canonical Specification" in prompt
        assert "APPROVE" in prompt
        assert "REJECT" in prompt
        assert "ESCALATE" in prompt


class TestSpecAdversaryPromptBuilding:
    """Tests for prompt building methods."""

    @pytest.fixture
    def agent(self):
        with patch("feud.agents.base.anthropic.AsyncAnthropic"):
            yield SpecAdversaryAgent(model="test-model")

    @pytest.fixture
    def context_with_changes(self):
        changes = [
            SpecChangeProposal(
                id="SC-001",
                step_id="step-1",
                change_type="expansion",
                section="Authentication",
                proposed_text="Add OAuth2 support for user login",
                rationale="User requested OAuth2 integration",
            ),
            SpecChangeProposal(
                id="SC-002",
                step_id="step-1",
                change_type="clarification",
                section="Error Handling",
                proposed_text="All errors should return JSON with error code",
                rationale=None,
            ),
        ]
        return SpecAdversaryContext(
            canonical_spec="# Canonical\nREQ-001: Users must authenticate",
            builder_spec="# Builder\nREQ-001: Implement user auth",
            proposed_changes=changes,
            step_id="step-1",
        )

    def test_build_evaluation_prompt(self, agent, context_with_changes):
        prompt = agent._build_evaluation_prompt(context_with_changes)

        # Check structure
        assert "Canonical Specification" in prompt
        assert "Current Builder Specification" in prompt
        assert "Proposed Changes" in prompt

        # Check changes are included
        assert "SC-001" in prompt
        assert "SC-002" in prompt
        assert "expansion" in prompt
        assert "clarification" in prompt
        assert "Authentication" in prompt
        assert "OAuth2" in prompt
        assert "Error Handling" in prompt

    def test_build_evaluation_prompt_with_rationale(self, agent, context_with_changes):
        prompt = agent._build_evaluation_prompt(context_with_changes)

        assert "User requested OAuth2 integration" in prompt
        assert "None provided" in prompt  # Second change has no rationale


class TestSpecAdversaryEvaluation:
    """Tests for evaluation methods."""

    @pytest.fixture
    def agent(self):
        with patch("feud.agents.base.anthropic.AsyncAnthropic"):
            yield SpecAdversaryAgent(model="test-model")

    @pytest.fixture
    def empty_context(self):
        return SpecAdversaryContext(
            canonical_spec="# Canonical",
            builder_spec="# Builder",
            proposed_changes=[],
            step_id="step-1",
        )

    @pytest.fixture
    def context_with_changes(self):
        changes = [
            SpecChangeProposal(
                id="SC-001",
                step_id="step-1",
                change_type="expansion",
                section="Auth",
                proposed_text="Add feature X",
            ),
        ]
        return SpecAdversaryContext(
            canonical_spec="# Canonical",
            builder_spec="# Builder",
            proposed_changes=changes,
            step_id="step-1",
        )

    @pytest.mark.asyncio
    async def test_evaluate_no_changes(self, agent, empty_context):
        result = await agent.evaluate(empty_context)

        assert result.output.step_id == "step-1"
        assert result.output.decisions == []
        assert result.output.escalations == []
        assert result.metrics.input_tokens == 0
        assert result.metrics.output_tokens == 0

    @pytest.mark.asyncio
    async def test_evaluate_with_approval(self, agent, context_with_changes):
        mock_response = json.dumps(
            {
                "decisions": [
                    {
                        "change_id": "SC-001",
                        "decision": "approve",
                        "reason": "Consistent with canonical intent",
                        "canonical_citations": ["REQ-001"],
                    }
                ],
                "escalations": [],
            }
        )
        agent.invoke = AsyncMock(
            return_value=(
                mock_response,
                AgentMetrics(
                    agent_type="spec_adversary", model="test", input_tokens=100, output_tokens=50
                ),
            )
        )

        result = await agent.evaluate(context_with_changes)

        assert len(result.output.decisions) == 1
        assert result.output.decisions[0][0] == "SC-001"
        assert result.output.decisions[0][1] == SpecChangeDecision.APPROVE
        assert result.output.decisions[0][2] == "Consistent with canonical intent"

    @pytest.mark.asyncio
    async def test_evaluate_with_rejection(self, agent, context_with_changes):
        mock_response = json.dumps(
            {
                "decisions": [
                    {
                        "change_id": "SC-001",
                        "decision": "reject",
                        "reason": "Contradicts requirement REQ-003",
                        "canonical_citations": ["REQ-003"],
                    }
                ],
                "escalations": [],
            }
        )
        agent.invoke = AsyncMock(
            return_value=(mock_response, AgentMetrics(agent_type="spec_adversary", model="test"))
        )

        result = await agent.evaluate(context_with_changes)

        assert len(result.output.decisions) == 1
        assert result.output.decisions[0][1] == SpecChangeDecision.REJECT
        # Check the proposal was updated
        assert context_with_changes.proposed_changes[0].decision == SpecChangeDecision.REJECT
        assert (
            context_with_changes.proposed_changes[0].rejection_reason
            == "Contradicts requirement REQ-003"
        )

    @pytest.mark.asyncio
    async def test_evaluate_with_escalation(self, agent, context_with_changes):
        mock_response = json.dumps(
            {
                "decisions": [
                    {
                        "change_id": "SC-001",
                        "decision": "escalate",
                        "reason": "Requires human judgment on scope",
                    }
                ],
                "escalations": [
                    {
                        "change_id": "SC-001",
                        "type": "scope_change",
                        "urgency": "high",
                        "question": "Should we expand scope to include feature X?",
                        "options": ["Yes, expand scope", "No, keep original scope"],
                    }
                ],
            }
        )
        agent.invoke = AsyncMock(
            return_value=(mock_response, AgentMetrics(agent_type="spec_adversary", model="test"))
        )

        result = await agent.evaluate(context_with_changes)

        assert len(result.output.decisions) == 1
        assert result.output.decisions[0][1] == SpecChangeDecision.ESCALATE

        assert len(result.output.escalations) == 1
        escalation = result.output.escalations[0]
        assert escalation.type == EscalationType.SCOPE_CHANGE
        assert escalation.urgency == EscalationUrgency.HIGH
        assert "expand scope" in escalation.question
        assert len(escalation.options) == 2

    @pytest.mark.asyncio
    async def test_evaluate_parse_error(self, agent, context_with_changes):
        agent.invoke = AsyncMock(
            return_value=(
                "invalid json response",
                AgentMetrics(agent_type="spec_adversary", model="test"),
            )
        )

        with pytest.raises(AgentError, match="Failed to parse"):
            await agent.evaluate(context_with_changes)


class TestSpecAdversaryResultParsing:
    """Tests for result parsing methods."""

    @pytest.fixture
    def agent(self):
        with patch("feud.agents.base.anthropic.AsyncAnthropic"):
            yield SpecAdversaryAgent(model="test-model")

    @pytest.fixture
    def context(self):
        changes = [
            SpecChangeProposal(
                id="SC-001",
                step_id="step-1",
                change_type="expansion",
                section="Auth",
                proposed_text="Add OAuth",
            ),
            SpecChangeProposal(
                id="SC-002",
                step_id="step-1",
                change_type="clarification",
                section="API",
                proposed_text="Clarify endpoints",
            ),
        ]
        return SpecAdversaryContext(
            canonical_spec="# Canonical",
            builder_spec="# Builder",
            proposed_changes=changes,
            step_id="step-1",
        )

    def test_parse_all_decision_types(self, agent, context):
        data = {
            "decisions": [
                {"change_id": "SC-001", "decision": "approve", "reason": "OK"},
                {"change_id": "SC-002", "decision": "reject", "reason": "Bad"},
            ],
            "escalations": [],
        }
        metrics = AgentMetrics(agent_type="spec_adversary", model="test")

        result = agent._parse_evaluation_result(context, data, metrics)

        assert len(result.output.decisions) == 2
        assert result.output.decisions[0][1] == SpecChangeDecision.APPROVE
        assert result.output.decisions[1][1] == SpecChangeDecision.REJECT

    def test_parse_default_decision_is_reject(self, agent, context):
        data = {
            "decisions": [
                {"change_id": "SC-001", "decision": "unknown_value"},
            ],
            "escalations": [],
        }
        metrics = AgentMetrics(agent_type="spec_adversary", model="test")

        result = agent._parse_evaluation_result(context, data, metrics)

        assert result.output.decisions[0][1] == SpecChangeDecision.REJECT

    def test_parse_escalation_types(self, agent, context):
        data = {
            "decisions": [],
            "escalations": [
                {"type": "spec_conflict", "urgency": "high", "question": "Q1"},
                {"type": "subjective_decision", "urgency": "medium", "question": "Q2"},
                {"type": "scope_change", "urgency": "low", "question": "Q3"},
            ],
        }
        metrics = AgentMetrics(agent_type="spec_adversary", model="test")

        result = agent._parse_evaluation_result(context, data, metrics)

        assert len(result.output.escalations) == 3
        assert result.output.escalations[0].type == EscalationType.SPEC_CONFLICT
        assert result.output.escalations[0].urgency == EscalationUrgency.HIGH
        assert result.output.escalations[1].type == EscalationType.SUBJECTIVE_DECISION
        assert result.output.escalations[1].urgency == EscalationUrgency.MEDIUM
        assert result.output.escalations[2].type == EscalationType.SCOPE_CHANGE
        assert result.output.escalations[2].urgency == EscalationUrgency.LOW

    def test_parse_escalation_options(self, agent, context):
        data = {
            "decisions": [],
            "escalations": [
                {
                    "type": "subjective_decision",
                    "urgency": "medium",
                    "question": "Choose approach",
                    "options": ["Option A", "Option B", "Option C"],
                },
            ],
        }
        metrics = AgentMetrics(agent_type="spec_adversary", model="test")

        result = agent._parse_evaluation_result(context, data, metrics)

        escalation = result.output.escalations[0]
        assert len(escalation.options) == 3
        assert escalation.options[0].label == "Option A"
        assert escalation.options[1].label == "Option B"
        assert escalation.options[2].label == "Option C"

    def test_parse_escalation_default_options(self, agent, context):
        data = {
            "decisions": [],
            "escalations": [
                {"type": "spec_conflict", "question": "Conflict found"},
            ],
        }
        metrics = AgentMetrics(agent_type="spec_adversary", model="test")

        result = agent._parse_evaluation_result(context, data, metrics)

        escalation = result.output.escalations[0]
        assert len(escalation.options) == 2
        assert escalation.options[0].label == "Approve"
        assert escalation.options[1].label == "Reject"

    def test_parse_updates_original_proposals(self, agent, context):
        data = {
            "decisions": [
                {
                    "change_id": "SC-001",
                    "decision": "approve",
                    "reason": "Good expansion",
                    "canonical_citations": ["REQ-001", "REQ-002"],
                },
            ],
            "escalations": [],
        }
        metrics = AgentMetrics(agent_type="spec_adversary", model="test")

        agent._parse_evaluation_result(context, data, metrics)

        # Check the original proposal was updated
        proposal = context.proposed_changes[0]
        assert proposal.decision == SpecChangeDecision.APPROVE
        assert proposal.evaluator == "spec_adversary"
        assert proposal.canonical_citations == ["REQ-001", "REQ-002"]

    def test_parse_token_tracking(self, agent, context):
        data = {"decisions": [], "escalations": []}
        metrics = AgentMetrics(
            agent_type="spec_adversary",
            model="test",
            input_tokens=500,
            output_tokens=200,
        )

        result = agent._parse_evaluation_result(context, data, metrics)

        assert result.output.input_tokens == 500
        assert result.output.output_tokens == 200

    def test_parse_escalation_id_generation(self, agent, context):
        data = {
            "decisions": [],
            "escalations": [
                {"type": "spec_conflict", "question": "Q1"},
                {"type": "spec_conflict", "question": "Q2"},
            ],
        }
        metrics = AgentMetrics(agent_type="spec_adversary", model="test")

        result = agent._parse_evaluation_result(context, data, metrics)

        assert result.output.escalations[0].id == "ESC-step-1-1"
        assert result.output.escalations[1].id == "ESC-step-1-2"


class TestSpecAdversaryMultipleChanges:
    """Tests for handling multiple spec changes."""

    @pytest.fixture
    def agent(self):
        with patch("feud.agents.base.anthropic.AsyncAnthropic"):
            yield SpecAdversaryAgent(model="test-model")

    @pytest.fixture
    def context_multiple_changes(self):
        changes = [
            SpecChangeProposal(
                id="SC-001",
                step_id="step-1",
                change_type="expansion",
                section="Auth",
                proposed_text="Add OAuth",
            ),
            SpecChangeProposal(
                id="SC-002",
                step_id="step-1",
                change_type="clarification",
                section="API",
                proposed_text="Clarify endpoints",
            ),
            SpecChangeProposal(
                id="SC-003",
                step_id="step-1",
                change_type="correction",
                section="DB",
                proposed_text="Fix schema",
            ),
        ]
        return SpecAdversaryContext(
            canonical_spec="# Canonical",
            builder_spec="# Builder",
            proposed_changes=changes,
            step_id="step-1",
        )

    @pytest.mark.asyncio
    async def test_evaluate_multiple_changes_mixed_decisions(self, agent, context_multiple_changes):
        mock_response = json.dumps(
            {
                "decisions": [
                    {"change_id": "SC-001", "decision": "approve", "reason": "Valid"},
                    {"change_id": "SC-002", "decision": "reject", "reason": "Conflicts"},
                    {"change_id": "SC-003", "decision": "escalate", "reason": "Needs human"},
                ],
                "escalations": [
                    {
                        "change_id": "SC-003",
                        "type": "subjective_decision",
                        "urgency": "medium",
                        "question": "How to fix?",
                    },
                ],
            }
        )
        agent.invoke = AsyncMock(
            return_value=(mock_response, AgentMetrics(agent_type="spec_adversary", model="test"))
        )

        result = await agent.evaluate(context_multiple_changes)

        assert len(result.output.decisions) == 3
        assert result.output.decisions[0][1] == SpecChangeDecision.APPROVE
        assert result.output.decisions[1][1] == SpecChangeDecision.REJECT
        assert result.output.decisions[2][1] == SpecChangeDecision.ESCALATE
        assert len(result.output.escalations) == 1
