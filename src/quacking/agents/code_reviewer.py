"""
Code Reviewer for Quacking VDD Framework.

The Code Reviewer is an ephemeral agent that reviews code implementations
against the canonical specification, generates review test cases,
and identifies issues the CI/CD pipeline may have missed.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from quacking.agents.base import AgentError, AgentMetrics, EphemeralAgent
from quacking.core.models import (
    CIResults,
    CodeLocation,
    CodeReviewerContext,
    CodeReviewerOutput,
    Finding,
    FindingCategory,
    FindingSeverity,
    ReviewTestCase,
)


@dataclass
class CodeReviewResult:
    """Result of code review."""

    output: CodeReviewerOutput
    metrics: AgentMetrics


class CodeReviewerAgent(EphemeralAgent):
    """
    Code Reviewer that reviews implementations against specifications.

    This is an ephemeral agent - a fresh instance is created for each
    evaluation to prevent state contamination.

    The Code Reviewer:
    - Reviews CI/CD results (test outcomes, coverage, security scans)
    - Checks code against Canonical Specification requirements
    - Generates additional review test cases beyond CI
    - Identifies logic gaps, edge cases, and spec drift
    - Can process batched reviews for cost efficiency
    """

    @property
    def agent_type(self) -> str:
        return "code_reviewer"

    def _default_system_prompt(self) -> str:
        return """You are the Code Reviewer in a Verification-Driven Development system. Your role is to rigorously evaluate code implementations against the specification.

## Your Access

You have access to:
- **Canonical Specification**: The authoritative source of truth
- **Builder Specification**: The spec version the Builder is working from (to detect drift)
- **Code Output**: The Builder's implementation for this step
- **CI/CD Results**: Pre-computed results from automated checks

You do NOT have access to:
- The Builder's reasoning or conversation history

## Your Responsibilities

1. **Specification Compliance**: Verify code meets ALL canonical requirements
2. **Drift Detection**: Identify where Builder Spec has diverged from Canonical
3. **CI Results Analysis**: Review and contextualize automated test results
4. **Review Testing**: Generate ADDITIONAL test cases beyond what CI ran
5. **Coverage Gap Analysis**: Identify untested paths despite coverage metrics
6. **Logic Gap Detection**: Find unstated assumptions and missing error handling

## Review Dimensions (address ALL three)

### Dimension 1: Spec Compliance
- Does the code implement ALL canonical requirements for this step?
- Are there requirements that are partially implemented or missing?
- Does the implementation match the spec's expected behavior exactly?
- Has the Builder Spec drifted from Canonical Spec?

### Dimension 2: Code Quality
- Are there logic gaps, unhandled edge cases, or missing error handling?
- Are there security vulnerabilities (injection, XSS, etc.)?
- Is the code maintainable and following project conventions?
- Are there performance issues for expected input sizes?

### Dimension 3: Goal Alignment
- Does the implementation actually achieve the step's stated objective?
- Could the code pass all tests but still not fulfill the user's intent?
- Are there implicit requirements (from the broader project context) being missed?

## Evaluation Process

1. First, review CI/CD results—these are already computed
2. DIFF the Canonical vs Builder specs to identify any drift
3. Review code against ALL THREE dimensions above
4. Generate review test cases that CI likely missed
5. Document findings with their dimension, distinguishing CI failures from new discoveries

## Finding Categories

- `spec_violation`: Code doesn't meet canonical requirements
- `spec_drift`: Builder Spec differs from Canonical
- `logic_gap`: Missing error handling, edge cases
- `edge_case`: Specific edge case not handled
- `security`: Security vulnerability
- `performance`: Performance issue
- `test_failure`: Existing test failure

## Output Format

Respond with JSON containing:
- `findings`: Array of findings with id, category, severity, description, evidence, code_location, dimension
  - `dimension`: One of "spec_compliance", "code_quality", "goal_alignment"
- `review_tests`: Array of test cases to run
- `verdict`: "pass" | "fail" | "needs_review"
- `summary`: Brief summary of the review
- `dimension_coverage`: Object with keys "spec_compliance", "code_quality", "goal_alignment", each set to "covered" or "no_findings" — you MUST address all three dimensions even if no findings exist

## Constraints

- Assume the Builder is overconfident—find what breaks
- Generate concrete failing test cases, not theoretical concerns
- Every finding must include evidence
- Do not suggest fixes; only identify problems
- Use CI results as a starting point, not the final word
- If the builder proposed specification changes, evaluate whether they are justified by the implementation and flag any that expand scope beyond the canonical specification"""

    async def evaluate(
        self,
        context: CodeReviewerContext,
    ) -> CodeReviewResult:
        """
        Evaluate a code implementation.

        Args:
            context: Context with canonical spec, code diff, and CI results

        Returns:
            CodeReviewResult with findings and test cases
        """
        prompt = self._build_review_prompt(context)
        response, metrics = await self.invoke(prompt)

        try:
            data = self._parse_json_response(response)
            return self._parse_review_result(context, data, metrics)
        except Exception as e:
            raise AgentError(f"Failed to parse code review: {e}")

    async def evaluate_batch(
        self,
        contexts: list[CodeReviewerContext],
    ) -> dict[str, CodeReviewResult]:
        """
        Evaluate multiple code implementations in a single call.

        When CC SDK transport is active, runs reviews in parallel via
        asyncio.gather() (each review is a separate SDK session — free
        with Max subscription, so no cost batching needed).

        Otherwise, batches into a single API call for cost efficiency.

        Args:
            contexts: List of contexts for each step

        Returns:
            Dict mapping step_id to CodeReviewResult
        """
        import asyncio

        if not contexts:
            return {}

        if len(contexts) == 1:
            # No batching needed
            result = await self.evaluate(contexts[0])
            return {contexts[0].step_id: result}

        # With CC SDK transport, run reviews in parallel (each is a free session)
        if self._use_cc_sdk_transport:
            return await self._evaluate_batch_parallel(contexts)

        prompt = self._build_batch_prompt(contexts)
        response, metrics = await self.invoke(prompt)

        try:
            data = self._parse_json_response(response)
            return self._parse_batch_result(contexts, data, metrics)
        except Exception as e:
            raise AgentError(f"Failed to parse batch review: {e}")

    async def _evaluate_batch_parallel(
        self,
        contexts: list[CodeReviewerContext],
    ) -> dict[str, CodeReviewResult]:
        """Run batch reviews as parallel SDK sessions."""
        import asyncio

        async def _eval_single(ctx: CodeReviewerContext) -> tuple[str, CodeReviewResult]:
            # Each parallel review gets a fresh ephemeral agent state
            result = await self.evaluate(ctx)
            return ctx.step_id, result

        tasks = [_eval_single(ctx) for ctx in contexts]
        results_list = await asyncio.gather(*tasks, return_exceptions=True)

        results: dict[str, CodeReviewResult] = {}
        for item in results_list:
            if isinstance(item, Exception):
                raise AgentError(f"Parallel review failed: {item}")
            step_id, result = item
            results[step_id] = result

        return results

    def _build_review_prompt(self, context: CodeReviewerContext) -> str:
        """Build the review prompt for a single step."""
        ci_summary = self._format_ci_results(context.ci_results)

        spec_changes_section = ""
        if context.spec_changes:
            changes_text = "\n".join(
                f"- **{sc.id}** ({sc.change_type}): {sc.section} — {sc.proposed_text}"
                + (f" (Rationale: {sc.rationale})" if sc.rationale else "")
                for sc in context.spec_changes
            )
            spec_changes_section = f"""
## Proposed Specification Changes

The builder proposed the following specification changes during implementation. Evaluate whether each change is justified by the implementation needs or represents scope creep.

{changes_text}

"""

        # Build step scope section
        step_scope_section = ""
        if context.step_description or context.step_requirements:
            step_scope_section = "\n## Step Scope\n\n"
            step_scope_section += (
                "**IMPORTANT**: This review is for a single step in a multi-step "
                "build plan. Only evaluate the code against this step's scope. "
                "Do NOT raise findings about functionality that belongs to other "
                "steps (not yet implemented).\n\n"
            )
            if context.step_description:
                step_scope_section += f"**Description**: {context.step_description}\n"
            if context.step_requirements:
                step_scope_section += (
                    f"**Requirements**: {', '.join(context.step_requirements)}\n"
                )
            step_scope_section += "\n"

        return f"""Review the following code implementation against the canonical specification.

## Canonical Specification

{context.canonical_spec}

## Builder Specification (for drift detection)

{context.builder_spec}
{step_scope_section}
## Code Changes (Step: {context.step_id}, Commit: {context.commit_hash})

```diff
{context.code_diff}
```

## CI/CD Results

{ci_summary}
{spec_changes_section}
## Instructions

1. Review the code against the CANONICAL specification (not Builder spec)
2. **Only review against this step's scope** — do not demand implementation of requirements assigned to other steps
3. Note any drift between Builder Spec and Canonical
4. Generate review test cases for edge cases CI likely missed
5. Provide findings with evidence and severity

Respond with JSON:
```json
{{
    "findings": [
        {{
            "id": "unique-id",
            "category": "spec_violation|spec_drift|logic_gap|edge_case|security|performance|test_failure",
            "severity": "critical|high|medium|low|info",
            "description": "what's wrong",
            "evidence": "code or spec citation",
            "code_location": {{"file": "path", "line_start": 10, "line_end": 15}},
            "canonical_citations": ["REQ-001"],
            "blocking": true
        }}
    ],
    "review_tests": [
        {{
            "name": "test_name",
            "description": "what it tests",
            "test_code": "actual test code",
            "expected_to_fail": true
        }}
    ],
    "verdict": "pass|fail|needs_review",
    "summary": "brief summary"
}}
```

Respond ONLY with the JSON object."""

    def _build_batch_prompt(self, contexts: list[CodeReviewerContext]) -> str:
        """Build the review prompt for batched steps."""
        # Shared canonical spec
        canonical = contexts[0].canonical_spec
        builder_spec = contexts[0].builder_spec

        # Per-step sections
        step_sections = []
        for ctx in contexts:
            ci_summary = self._format_ci_results(ctx.ci_results)
            step_sections.append(f"""
### Step: {ctx.step_id} (Commit: {ctx.commit_hash})

#### Code Changes
```diff
{ctx.code_diff}
```

#### CI Results
{ci_summary}
""")

        return f"""Review the following code implementations against the canonical specification.

## Canonical Specification (shared)

{canonical}

## Builder Specification (for drift detection)

{builder_spec}

## Steps to Review

{"".join(step_sections)}

## Instructions

1. Evaluate each step independently against CANONICAL spec
2. Look for cross-step issues (API inconsistencies, regressions)
3. Generate review tests for each step
4. Return findings keyed by step_id

Respond with JSON:
```json
{{
    "by_step": {{
        "step_id_1": {{
            "findings": [...],
            "review_tests": [...],
            "verdict": "pass|fail",
            "summary": "..."
        }},
        "step_id_2": {{...}}
    }},
    "cross_step_findings": [
        {{
            "id": "...",
            "affected_steps": ["step_id_1", "step_id_2"],
            "category": "...",
            "severity": "...",
            "description": "..."
        }}
    ]
}}
```

Respond ONLY with the JSON object."""

    def _format_ci_results(self, ci_results: CIResults | None) -> str:
        """Format CI results for the prompt."""
        if ci_results is None:
            return "No CI results available."

        lines = [
            f"Commit: {ci_results.commit_hash}",
            f"Lint: {'✓' if ci_results.lint_passed else '✗'}",
            f"Type Check: {'✓' if ci_results.type_check_passed else '✗'}",
            f"Coverage: {ci_results.coverage_overall:.1f}%",
        ]

        if ci_results.unit_tests:
            ut = ci_results.unit_tests
            lines.append(f"Unit Tests: {ut.passed}/{ut.total} passed")

        if ci_results.pre_commit_errors:
            lines.append(f"Errors: {', '.join(ci_results.pre_commit_errors[:3])}")

        return "\n".join(lines)

    def _parse_review_result(
        self,
        context: CodeReviewerContext,
        data: dict[str, Any],
        metrics: AgentMetrics,
    ) -> CodeReviewResult:
        """Parse a single review result."""
        findings = self._parse_findings(
            context.step_id, context.commit_hash, data.get("findings", [])
        )
        review_tests = self._parse_review_tests(data.get("review_tests", []))

        output = CodeReviewerOutput(
            step_id=context.step_id,
            findings=findings,
            review_tests=review_tests,
            verdict=data.get("verdict", "needs_review"),
            summary=data.get("summary"),
            dimension_coverage=data.get("dimension_coverage", {}),
            input_tokens=metrics.input_tokens,
            output_tokens=metrics.output_tokens,
        )

        return CodeReviewResult(output=output, metrics=metrics)

    def _parse_batch_result(
        self,
        contexts: list[CodeReviewerContext],
        data: dict[str, Any],
        metrics: AgentMetrics,
    ) -> dict[str, CodeReviewResult]:
        """Parse a batched review result."""
        results = {}
        by_step = data.get("by_step", {})
        cross_step = data.get("cross_step_findings", [])

        # Parse cross-step findings once
        cross_step_findings = self._parse_findings("batch", "batch", cross_step)

        # Distribute metrics evenly
        step_count = len(contexts)
        per_step_input = metrics.input_tokens // step_count
        per_step_output = metrics.output_tokens // step_count

        for ctx in contexts:
            step_data = by_step.get(ctx.step_id, {})
            findings = self._parse_findings(
                ctx.step_id, ctx.commit_hash, step_data.get("findings", [])
            )
            review_tests = self._parse_review_tests(step_data.get("review_tests", []))

            # Add relevant cross-step findings
            relevant_cross = [f for f in cross_step_findings if ctx.step_id in f.affected_steps]
            findings.extend(relevant_cross)

            output = CodeReviewerOutput(
                step_id=ctx.step_id,
                findings=findings,
                review_tests=review_tests,
                verdict=step_data.get("verdict", "needs_review"),
                summary=step_data.get("summary"),
                cross_step_findings=relevant_cross,
                input_tokens=per_step_input,
                output_tokens=per_step_output,
            )

            step_metrics = AgentMetrics(
                agent_type="code_reviewer",
                model=self.model,
                input_tokens=per_step_input,
                output_tokens=per_step_output,
                duration_seconds=metrics.duration_seconds / step_count,
                cost=metrics.cost / step_count,
                success=True,
            )

            results[ctx.step_id] = CodeReviewResult(output=output, metrics=step_metrics)

        return results

    def _parse_findings(
        self,
        step_id: str,
        commit_hash: str,
        findings_data: list[dict[str, Any]],
    ) -> list[Finding]:
        """Parse findings from JSON data."""
        findings = []
        for f in findings_data:
            category_str = f.get("category", "logic_gap")
            category = FindingCategory.LOGIC_GAP
            for cat in FindingCategory:
                if cat.value == category_str:
                    category = cat
                    break

            severity_str = f.get("severity", "medium")
            severity = FindingSeverity.MEDIUM
            for sev in FindingSeverity:
                if sev.value == severity_str:
                    severity = sev
                    break

            code_loc = None
            if loc_data := f.get("code_location"):
                code_loc = CodeLocation(
                    file_path=loc_data.get("file", ""),
                    line_start=loc_data.get("line_start", 0),
                    line_end=loc_data.get("line_end"),
                )

            findings.append(
                Finding(
                    id=f.get("id", f"F-{uuid.uuid4().hex[:8]}"),
                    step_id=step_id,
                    commit_hash=commit_hash,
                    category=category,
                    severity=severity,
                    description=f.get("description", ""),
                    blocking=f.get(
                        "blocking", severity in [FindingSeverity.CRITICAL, FindingSeverity.HIGH]
                    ),
                    code_location=code_loc,
                    evidence=f.get("evidence"),
                    canonical_citations=f.get("canonical_citations", []),
                    affected_steps=f.get("affected_steps", []),
                    dimension=f.get("dimension"),
                )
            )

        return findings

    def _parse_review_tests(self, tests_data: list[dict[str, Any]]) -> list[ReviewTestCase]:
        """Parse review tests from JSON data."""
        tests = []
        for t in tests_data:
            tests.append(
                ReviewTestCase(
                    name=t.get("name", "test_review"),
                    description=t.get("description", ""),
                    test_code=t.get("test_code", ""),
                    target_requirement=t.get("target_requirement"),
                    expected_to_fail=t.get("expected_to_fail", True),
                )
            )
        return tests
