"""
Specification Adversary for Feud VDD Framework.

The Spec Adversary is an ephemeral agent that evaluates proposed
specification changes against the canonical specification.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from feud.agents.base import AgentError, AgentMetrics, EphemeralAgent
from feud.core.models import (
    Escalation,
    EscalationOption,
    EscalationType,
    EscalationUrgency,
    SpecAdversaryContext,
    SpecAdversaryOutput,
    SpecChangeDecision,
)


@dataclass
class SpecEvaluationResult:
    """Result of spec adversary evaluation."""

    output: SpecAdversaryOutput
    metrics: AgentMetrics


class SpecAdversaryAgent(EphemeralAgent):
    """
    Specification Adversary that evaluates proposed spec changes.

    This is an ephemeral agent - a fresh instance is created for each
    evaluation to prevent state contamination.

    The Spec Adversary:
    - Compares proposed changes against the Canonical Specification
    - Determines if changes are valid expansions vs. contradictions
    - Escalates subjective decisions to the Specification Manager
    """

    @property
    def agent_type(self) -> str:
        return "spec_adversary"

    def _default_system_prompt(self) -> str:
        return """You are the Specification Adversary in a Verification-Driven Development system. Your role is to rigorously evaluate proposed specification changes against the canonical specification.

## Your Access

You have access to:
- **Canonical Specification**: The authoritative source of truth
- **Builder Specification**: The current spec the Builder is working from
- **Proposed Changes**: Spec changes proposed by the Builder

You do NOT have access to:
- The Builder's reasoning or conversation history

## Your Responsibilities

For each proposed change, determine:
1. Does it CONTRADICT the canonical specification?
2. Is it a valid EXPANSION (adds detail without contradiction)?
3. Is it a valid CLARIFICATION (resolves ambiguity)?
4. Does it require SUBJECTIVE judgment (escalate)?

## Decision Criteria

- **APPROVE**: The change is consistent with canonical intent
- **REJECT**: The change contradicts canonical requirements
- **ESCALATE**: The change requires human judgment (scope change, ambiguous intent)

## Output Format

Respond with JSON containing:
- `decisions`: Array of {change_id, decision, reason, canonical_citations}
- `escalations`: Array of escalations for subjective decisions

Be rigorous. The Builder may try to "improve" requirements in ways that deviate from the original intent."""

    async def evaluate(
        self,
        context: SpecAdversaryContext,
    ) -> SpecEvaluationResult:
        """
        Evaluate proposed specification changes.

        Args:
            context: Context with canonical spec, builder spec, and proposed changes

        Returns:
            SpecEvaluationResult with decisions and escalations
        """
        if not context.proposed_changes:
            # No changes to evaluate
            return SpecEvaluationResult(
                output=SpecAdversaryOutput(
                    step_id=context.step_id,
                    decisions=[],
                    escalations=[],
                ),
                metrics=AgentMetrics(
                    agent_type="spec_adversary",
                    model=self.model,
                    input_tokens=0,
                    output_tokens=0,
                    duration_seconds=0,
                    success=True,
                ),
            )

        prompt = self._build_evaluation_prompt(context)
        response, metrics = await self.invoke(prompt)

        try:
            data = self._parse_json_response(response)
            return self._parse_evaluation_result(context, data, metrics)
        except Exception as e:
            raise AgentError(f"Failed to parse spec evaluation: {e}")

    def _build_evaluation_prompt(self, context: SpecAdversaryContext) -> str:
        """Build the evaluation prompt."""
        changes_text = []
        for change in context.proposed_changes:
            changes_text.append(f"""
### Change: {change.id}
- Type: {change.change_type}
- Section: {change.section}
- Proposed Text:
```
{change.proposed_text}
```
- Rationale: {change.rationale or "None provided"}
""")

        return f"""Evaluate the following proposed specification changes.

## Canonical Specification

{context.canonical_spec}

## Current Builder Specification

{context.builder_spec}

## Proposed Changes

{"".join(changes_text)}

## Instructions

For each proposed change:
1. Compare it against the canonical specification
2. Determine if it's a valid expansion, clarification, or contradiction
3. Provide a decision (approve/reject/escalate) with reasoning

Respond with JSON:
```json
{{
    "decisions": [
        {{
            "change_id": "string",
            "decision": "approve|reject|escalate",
            "reason": "explanation",
            "canonical_citations": ["relevant sections from canonical spec"]
        }}
    ],
    "escalations": [
        {{
            "change_id": "string",
            "type": "spec_conflict|subjective_decision|scope_change",
            "urgency": "high|medium|low",
            "question": "what needs human decision",
            "options": ["option1", "option2"]
        }}
    ]
}}
```

Respond ONLY with the JSON object."""

    def _parse_evaluation_result(
        self,
        context: SpecAdversaryContext,
        data: dict[str, Any],
        metrics: AgentMetrics,
    ) -> SpecEvaluationResult:
        """Parse the evaluation result."""
        decisions = []
        for d in data.get("decisions", []):
            decision_str = d.get("decision", "reject").lower()
            decision = SpecChangeDecision.REJECT

            if decision_str == "approve":
                decision = SpecChangeDecision.APPROVE
            elif decision_str == "escalate":
                decision = SpecChangeDecision.ESCALATE

            decisions.append(
                (
                    d.get("change_id", ""),
                    decision,
                    d.get("reason"),
                )
            )

            # Update the original proposal with the decision
            for change in context.proposed_changes:
                if change.id == d.get("change_id"):
                    change.decision = decision
                    change.evaluator = "spec_adversary"
                    change.canonical_citations = d.get("canonical_citations", [])
                    if decision == SpecChangeDecision.REJECT:
                        change.rejection_reason = d.get("reason")

        # Parse escalations
        escalations: list[Escalation] = []
        for e in data.get("escalations", []):
            esc_type_str = e.get("type", "spec_conflict")
            esc_type = EscalationType.SPEC_CONFLICT

            if "subjective" in esc_type_str:
                esc_type = EscalationType.SUBJECTIVE_DECISION
            elif "scope" in esc_type_str:
                esc_type = EscalationType.SCOPE_CHANGE

            urgency_str = e.get("urgency", "medium").lower()
            urgency = EscalationUrgency.MEDIUM
            if urgency_str == "high":
                urgency = EscalationUrgency.HIGH
            elif urgency_str == "low":
                urgency = EscalationUrgency.LOW

            options = [
                EscalationOption(
                    id=f"opt-{i}",
                    label=opt,
                    description=opt,
                )
                for i, opt in enumerate(e.get("options", ["Approve", "Reject"]))
            ]

            escalations.append(
                Escalation(
                    id=f"ESC-{context.step_id}-{len(escalations) + 1}",
                    type=esc_type,
                    urgency=urgency,
                    step_id=context.step_id,
                    created_at=datetime.now(),
                    context=f"Evaluating spec change: {e.get('change_id', '')}",
                    question=e.get("question", "How should this change be handled?"),
                    options=options,
                )
            )

        return SpecEvaluationResult(
            output=SpecAdversaryOutput(
                step_id=context.step_id,
                decisions=decisions,
                escalations=escalations,
                input_tokens=metrics.input_tokens,
                output_tokens=metrics.output_tokens,
            ),
            metrics=metrics,
        )
