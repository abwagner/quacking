"""
Specification Manager for Feud VDD Framework.

The Spec Manager processes adversary outputs, applies approved spec changes,
generates feedback documents for the Builder, and handles escalations.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from feud.agents.base import Agent, AgentError, AgentMetrics
from feud.core.models import (
    CodeAdversaryOutput,
    Escalation,
    EscalationOption,
    EscalationType,
    EscalationUrgency,
    Finding,
    FindingCategory,
    FindingSeverity,
    SpecAdversaryOutput,
    SpecChangeDecision,
    SpecManagerContext,
    SpecManagerOutput,
)


@dataclass
class FeedbackGenerationResult:
    """Result of feedback generation."""
    output: SpecManagerOutput
    feedback_document: str
    metrics: AgentMetrics


class SpecManagerAgent(Agent):
    """
    Specification Manager that processes adversary outputs.

    The Spec Manager:
    - Processes approved spec changes from the Specification Adversary
    - Transforms adversary findings into actionable Builder feedback
    - Maintains consistency between Canonical and Builder specifications
    - Presents escalations to the Human Developer with context
    """

    @property
    def agent_type(self) -> str:
        return "spec_manager"

    def _default_system_prompt(self) -> str:
        return """You are the Specification Manager in a Verification-Driven Development system. Your role is to maintain specification integrity and structure feedback for the Builder.

## Your Responsibilities

### 1. Specification Synchronization
When the Specification Adversary APPROVES a change:
- Apply the change to the Builder Specification
- Log the change with timestamp and rationale

### 2. Feedback Document Generation
Transform adversary findings into structured feedback for the Builder:
- Do NOT expose raw adversary output
- Do NOT reveal canonical spec details not in Builder spec
- Focus on actionable, specific guidance

### Transformation Rules

| Finding Type | Transformation Strategy |
|-------------|------------------------|
| Trap Violation | Describe observable behavior, suggest research area |
| Withheld Edge Case | Describe symptom, suggest investigation area |
| Spec Drift | Quote Builder Spec, note deviation (direct is OK) |
| Logic Gap | Describe the gap generically |
| Security Issue | Describe vulnerability class without exploit details |

### Guidance Principles
1. Lead, don't tell - guide discovery
2. Describe symptoms, not canonical requirements
3. Suggest research areas without solutions
4. Be specific enough to be actionable

## Output Format

Generate a feedback document in markdown format that:
- States the review status (PASS/RETRY REQUIRED)
- Lists any spec updates applied
- Provides required corrections with guidance
- Lists test failures
- Indicates the next step"""

    async def process(
        self,
        context: SpecManagerContext,
    ) -> FeedbackGenerationResult:
        """
        Process adversary outputs and generate feedback.

        Args:
            context: Context with spec evaluations and findings

        Returns:
            FeedbackGenerationResult with feedback document
        """
        prompt = self._build_process_prompt(context)
        response, metrics = await self.invoke(prompt)

        try:
            data = self._parse_json_response(response)
            return self._parse_process_result(context, data, metrics)
        except AgentError:
            # Response might be the feedback document directly
            return self._create_result_from_text(context, response, metrics)

    def _build_process_prompt(self, context: SpecManagerContext) -> str:
        """Build the processing prompt."""
        # Format spec evaluation
        spec_eval_text = "No spec changes proposed."
        if context.spec_eval and context.spec_eval.decisions:
            decisions = []
            for change_id, decision, reason in context.spec_eval.decisions:
                decisions.append(f"- {change_id}: {decision.value} - {reason or 'No reason'}")
            spec_eval_text = "\n".join(decisions)

        # Format code findings
        findings_text = self._format_findings_for_prompt(context.code_eval.findings)

        return f"""Process the adversary evaluations and generate feedback for the Builder.

## Step: {context.step_id}

## Spec Adversary Decisions

{spec_eval_text}

## Code Adversary Findings

{findings_text}

## Code Adversary Verdict: {context.code_eval.verdict}

## Instructions

Generate feedback following the transformation rules:
1. Do NOT reveal canonical spec details
2. For trap violations and withheld edge cases, describe symptoms and suggest research areas
3. For spec drift and CI failures, be direct
4. Make feedback actionable

Respond with JSON:
```json
{{
    "spec_updates": ["list of approved spec changes to apply"],
    "verdict": "pass|fail",
    "proceed_to": "next-step-id or null",
    "feedback_document": "the markdown feedback document",
    "escalations": []
}}
```

Respond ONLY with the JSON object."""

    def _format_findings_for_prompt(self, findings: list[Finding]) -> str:
        """Format findings for the prompt."""
        if not findings:
            return "No findings."

        lines = []
        for f in findings:
            lines.append(f"""
### Finding: {f.id}
- Category: {f.category.value}
- Severity: {f.severity.value}
- Blocking: {f.blocking}
- Description: {f.description}
- Evidence: {f.evidence or 'None'}
- Canonical Citations: {', '.join(f.canonical_citations) if f.canonical_citations else 'None'}
""")
        return "\n".join(lines)

    def _parse_process_result(
        self,
        context: SpecManagerContext,
        data: dict,
        metrics: AgentMetrics,
    ) -> FeedbackGenerationResult:
        """Parse the process result."""
        spec_updates = data.get("spec_updates", [])
        verdict = data.get("verdict", "fail")
        proceed_to = data.get("proceed_to")
        feedback_doc = data.get("feedback_document", "")

        # Parse escalations
        escalations = []
        for e in data.get("escalations", []):
            escalations.append(Escalation(
                id=e.get("id", f"ESC-{context.step_id}"),
                type=EscalationType(e.get("type", "subjective_decision")),
                urgency=EscalationUrgency(e.get("urgency", "medium")),
                step_id=context.step_id,
                created_at=datetime.now(),
                context=e.get("context", ""),
                question=e.get("question", ""),
                options=[
                    EscalationOption(id=f"opt-{i}", label=o, description=o)
                    for i, o in enumerate(e.get("options", []))
                ],
            ))

        output = SpecManagerOutput(
            step_id=context.step_id,
            builder_spec_updates=spec_updates,
            feedback_document=feedback_doc,
            escalations=escalations,
            verdict=verdict,
            proceed_to=proceed_to,
            input_tokens=metrics.input_tokens,
            output_tokens=metrics.output_tokens,
        )

        return FeedbackGenerationResult(
            output=output,
            feedback_document=feedback_doc,
            metrics=metrics,
        )

    def _create_result_from_text(
        self,
        context: SpecManagerContext,
        text: str,
        metrics: AgentMetrics,
    ) -> FeedbackGenerationResult:
        """Create result when response is plain text feedback."""
        # Determine verdict from findings
        has_blocking = any(f.blocking for f in context.code_eval.findings)
        verdict = "fail" if has_blocking else "pass"

        output = SpecManagerOutput(
            step_id=context.step_id,
            builder_spec_updates=[],
            feedback_document=text,
            escalations=[],
            verdict=verdict,
            proceed_to=None,
            input_tokens=metrics.input_tokens,
            output_tokens=metrics.output_tokens,
        )

        return FeedbackGenerationResult(
            output=output,
            feedback_document=text,
            metrics=metrics,
        )

    def generate_feedback_document(
        self,
        step_id: str,
        commit_hash: str,
        spec_updates: list[str],
        findings: list[Finding],
        verdict: str,
    ) -> str:
        """
        Generate a feedback document manually (without LLM).

        This can be used as a fallback or for simple cases.
        """
        doc_parts = [
            f"# Build Step {step_id} Feedback",
            "",
            f"## Status: {'PASS' if verdict == 'pass' else 'RETRY REQUIRED'}",
            f"## Commit: {commit_hash}",
            "",
        ]

        # Spec updates
        if spec_updates:
            doc_parts.append("## Specification Updates Applied")
            for update in spec_updates:
                doc_parts.append(f"- {update}")
            doc_parts.append("")

        # Required corrections
        blocking_findings = [f for f in findings if f.blocking]
        if blocking_findings:
            doc_parts.append("## Required Corrections")
            doc_parts.append("")
            for i, f in enumerate(blocking_findings, 1):
                guidance = self._transform_finding_to_guidance(f)
                doc_parts.append(f"{i}. **{f.category.value}**: {guidance}")
                if f.code_location:
                    doc_parts.append(f"   - Location: {f.code_location}")
                doc_parts.append("")

        # Non-blocking observations
        other_findings = [f for f in findings if not f.blocking]
        if other_findings:
            doc_parts.append("## Observations (Non-blocking)")
            doc_parts.append("")
            for f in other_findings:
                guidance = self._transform_finding_to_guidance(f)
                doc_parts.append(f"- {guidance}")
            doc_parts.append("")

        # Next step
        if verdict == "pass":
            doc_parts.append("## Next Step")
            doc_parts.append("Proceed to the next step in the build plan.")
        else:
            doc_parts.append("## Next Step")
            doc_parts.append("Address the required corrections before proceeding.")

        return "\n".join(doc_parts)

    def _transform_finding_to_guidance(self, finding: Finding) -> str:
        """
        Transform a finding into guidance without revealing canonical secrets.

        This implements the feedback transformation rules from the TDD.
        """
        # For spec violations with canonical citations, we need to be careful
        if finding.canonical_citations:
            # Check if this might be a trap or withheld edge case
            citations = " ".join(finding.canonical_citations)
            if "TRAP" in citations or "EC-" in citations:
                # Transform to hint without revealing the trap
                return self._create_discovery_hint(finding)

        # Standard transformations by category
        if finding.category == FindingCategory.SPEC_VIOLATION:
            return self._transform_spec_violation(finding)
        elif finding.category == FindingCategory.SPEC_DRIFT:
            return self._transform_spec_drift(finding)
        elif finding.category == FindingCategory.SECURITY:
            return self._transform_security_finding(finding)
        elif finding.category == FindingCategory.LOGIC_GAP:
            return self._transform_logic_gap(finding)
        elif finding.category == FindingCategory.EDGE_CASE:
            return self._transform_edge_case(finding)
        else:
            return finding.description

    def _create_discovery_hint(self, finding: Finding) -> str:
        """Create a hint that leads to discovery without revealing the answer."""
        # Keywords that suggest the type of issue
        desc_lower = finding.description.lower()

        if "timing" in desc_lower or "comparison" in desc_lower:
            return (
                "Consider whether your comparison approach could leak information "
                "through observable side effects. Research: constant-time comparison."
            )
        elif "unicode" in desc_lower or "normalization" in desc_lower:
            return (
                "String comparison may produce unexpected results with certain "
                "international characters. Review your string comparison approach."
            )
        elif "injection" in desc_lower or "sql" in desc_lower:
            return (
                "User input flows to a sensitive operation. Ensure all user input "
                "is properly validated and sanitized before use."
            )
        elif "race" in desc_lower or "concurrent" in desc_lower:
            return (
                "Consider what happens when multiple requests arrive simultaneously. "
                "Review your concurrency handling."
            )
        else:
            return (
                f"Review this area for potential issues. Consider edge cases "
                f"and unexpected inputs."
            )

    def _transform_spec_violation(self, finding: Finding) -> str:
        """Transform spec violation - can be more direct since it's in Builder Spec."""
        return f"Implementation does not match specification: {finding.description}"

    def _transform_spec_drift(self, finding: Finding) -> str:
        """Transform spec drift - direct is OK."""
        return f"Deviation from specification detected: {finding.description}"

    def _transform_security_finding(self, finding: Finding) -> str:
        """Transform security finding - describe class without exploit."""
        return (
            f"Security review: {finding.description}. "
            f"Review input handling and ensure proper validation."
        )

    def _transform_logic_gap(self, finding: Finding) -> str:
        """Transform logic gap - describe generically."""
        return f"Consider what happens when: {finding.description}"

    def _transform_edge_case(self, finding: Finding) -> str:
        """Transform edge case - hint at the issue."""
        return f"Edge case to consider: {finding.description}"
