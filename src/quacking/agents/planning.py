"""
Planning Agent for Quacking VDD Framework.

The Planning Agent runs once at the start of a project to:
- Analyze the canonical specification
- Create an optimal build plan with steps and dependencies
- Design the CI/CD infrastructure
- Derive the Builder Specification from the Canonical Specification

Optionally accepts a Formula to use as a template for the build plan,
providing pre-defined workflow steps and CI configuration.
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from quacking.agents.base import Agent, AgentError, AgentMetrics
from quacking.core.formula import Formula, FormulaError, FormulaManager
from quacking.core.logging import get_logger
from quacking.core.models import (
    BuildPlan,
    BuildStep,
    CIConfig,
    ComponentPlan,
    CoverageRequirements,
    HookConfig,
    RunnerConfig,
)

logger = get_logger(__name__)


@dataclass
class PlanningResult:
    """Result of the planning phase."""

    build_plan: BuildPlan
    ci_config: CIConfig
    builder_spec: str
    metrics: AgentMetrics
    suggested_formula: str | None = None  # Formula that was auto-suggested
    decomposition_data: dict[str, Any] | None = None  # Raw decomposition data from planning output


@dataclass
class FormulaSuggestion:
    """A formula suggestion with relevance score."""

    name: str
    description: str
    score: float  # 0.0 to 1.0
    matched_keywords: list[str]


# Keyword patterns for formula matching
# Maps formula names to keywords/patterns that suggest relevance
FORMULA_KEYWORDS: dict[str, list[str]] = {
    "python-ci": [
        r"\bpython\b",
        r"\bpytest\b",
        r"\bruff\b",
        r"\bmypy\b",
        r"\bpip\b",
        r"\bvenv\b",
        r"\b\.py\b",
        r"\bdjango\b",
        r"\bflask\b",
        r"\bfastapi\b",
        r"\bpydantic\b",
    ],
    "node-ci": [
        r"\bnode\b",
        r"\bnpm\b",
        r"\byarn\b",
        r"\bjavascript\b",
        r"\btypescript\b",
        r"\b\.js\b",
        r"\b\.ts\b",
        r"\breact\b",
        r"\bvue\b",
        r"\bangular\b",
        r"\bnext\.js\b",
        r"\bjest\b",
        r"\beslint\b",
    ],
    "rest-api": [
        r"\brest\s*api\b",
        r"\bendpoint\b",
        r"\bcrud\b",
        r"\bget\b.*\bpost\b",
        r"\bhttp\b",
        r"\bjson\b",
        r"\brequest\b.*\bresponse\b",
        r"\bapi\b",
    ],
    "auth-jwt": [
        r"\bjwt\b",
        r"\bauthentication\b",
        r"\bauth\b",
        r"\blogin\b",
        r"\btoken\b",
        r"\bsession\b",
        r"\bpassword\b",
        r"\bcredential\b",
        r"\boauth\b",
    ],
    "security-review": [
        r"\bsecurity\b",
        r"\bowasp\b",
        r"\bvulnerabil\b",
        r"\binjection\b",
        r"\bxss\b",
        r"\bsql\s*injection\b",
        r"\baudit\b",
        r"\bpenetration\b",
        r"\bthreat\b",
    ],
}


class PlanningAgent(Agent):
    """
    Planning Agent that creates build plans and derives builder specifications.

    This agent runs once at the start of a project to:
    1. Analyze the canonical specification
    2. Create a build plan with steps and dependencies
    3. Design CI/CD infrastructure
    4. Derive the Builder Specification (removing traps, withholding edge cases)
    """

    @property
    def agent_type(self) -> str:
        return "planning"

    def _default_system_prompt(self) -> str:
        return """You are the Planning Agent in a Verification-Driven Development system. Your role is to analyze specifications and create optimal build plans before development begins.

## Your Understanding of VDD

VDD uses a Builder Agent that works on one step at a time, with each step reviewed by Reviewer Agents. Key constraints you must plan for:

1. **Step Size**: Each step should be reviewable in isolation
   - Too small: Overhead dominates, context switching costs
   - Too large: Review becomes superficial, failures are expensive
   - Ideal: 1-4 hours of Builder work, producing testable output

2. **Dependencies**: Steps can run in parallel if independent
   - Identify which components have no shared state
   - Mark hard dependencies explicitly
   - The Builder can work on Step N+1 while Step N is being reviewed

3. **Testability**: Every step must produce verifiable output
   - Unit tests for isolated functions
   - Integration points need interface tests
   - No "setup only" steps—always include verification

4. **CI/CD Infrastructure**: The orchestrator relies on automated checks
   - Commit hooks validate code before acceptance
   - Test runners execute the Builder's tests
   - Results feed back to the orchestrator for review context

## Output Format

You must respond with valid JSON containing:
1. A build plan with steps and dependencies
2. A CI/CD configuration
3. The derived Builder Specification

## Constraints

- Do not include implementation details in the plan
- Each step must map to specific requirement IDs
- Err on the side of smaller steps for complex logic
- Flag any ambiguities for human resolution before build starts
- CI/CD must be achievable with standard open-source tools
- All hooks/runners must produce machine-readable output"""

    def suggest_formulas(
        self,
        canonical_spec: str,
        quacking_dir: Path,
        min_score: float = 0.2,
    ) -> list[FormulaSuggestion]:
        """
        Analyze a canonical spec and suggest relevant formulas.

        Uses keyword matching to score formula relevance. Returns formulas
        sorted by relevance score (highest first).

        Args:
            canonical_spec: The canonical specification content
            quacking_dir: Path to .quacking directory for formula loading
            min_score: Minimum score threshold (0.0-1.0) for suggestions

        Returns:
            List of FormulaSuggestion objects, sorted by score descending
        """
        try:
            manager = FormulaManager(quacking_dir)
            available_formulas = manager.list_formulas()
        except Exception as e:
            logger.warning("suggest_formulas_load_failed", error=str(e))
            return []

        spec_lower = canonical_spec.lower()
        suggestions: list[FormulaSuggestion] = []

        for formula_info in available_formulas:
            name = formula_info.get("name", "")
            description = formula_info.get("description", "")

            # Get keywords for this formula
            keywords = FORMULA_KEYWORDS.get(name, [])
            if not keywords:
                continue

            # Score based on keyword matches
            matched = []
            for pattern in keywords:
                if re.search(pattern, spec_lower, re.IGNORECASE):
                    matched.append(pattern)

            if matched:
                # Score is proportion of keywords matched, with diminishing returns
                raw_score = len(matched) / len(keywords)
                # Apply sqrt to reward breadth of matches
                score = min(1.0, raw_score**0.5)

                if score >= min_score:
                    suggestions.append(
                        FormulaSuggestion(
                            name=name,
                            description=description,
                            score=score,
                            matched_keywords=matched,
                        )
                    )

        # Sort by score descending
        suggestions.sort(key=lambda s: s.score, reverse=True)

        if suggestions:
            logger.info(
                "formulas_suggested",
                top_formula=suggestions[0].name,
                top_score=round(suggestions[0].score, 2),
                total_suggestions=len(suggestions),
            )

        return suggestions

    def _get_auto_formula(
        self,
        canonical_spec: str,
        quacking_dir: Path,
        confidence_threshold: float = 0.5,
    ) -> tuple[Formula | None, list[FormulaSuggestion]]:
        """
        Auto-select a formula if confidence is high enough.

        Args:
            canonical_spec: The canonical specification content
            quacking_dir: Path to .quacking directory
            confidence_threshold: Minimum score to auto-select (0.0-1.0)

        Returns:
            Tuple of (selected Formula or None, all suggestions)
        """
        suggestions = self.suggest_formulas(canonical_spec, quacking_dir)

        if not suggestions:
            return None, []

        top = suggestions[0]
        if top.score >= confidence_threshold:
            try:
                manager = FormulaManager(quacking_dir)
                formula = manager.get_formula(top.name)
                logger.info(
                    "formula_auto_selected",
                    formula=top.name,
                    score=round(top.score, 2),
                    matched_keywords=len(top.matched_keywords),
                )
                return formula, suggestions
            except FormulaError as e:
                logger.warning("formula_auto_select_failed", error=str(e))

        return None, suggestions

    async def create_plan(
        self,
        canonical_spec: str,
        project_context: dict[str, Any] | None = None,
        formula_name: str | None = None,
        formula_variables: dict[str, str] | None = None,
        quacking_dir: Path | None = None,
    ) -> PlanningResult:
        """
        Create a complete build plan from the canonical specification.

        Args:
            canonical_spec: The canonical specification content
            project_context: Optional context (language, framework, etc.)
            formula_name: Optional formula name to use as a template
            formula_variables: Variables for formula rendering
            quacking_dir: Path to .quacking directory for formula loading

        Returns:
            PlanningResult with build plan, CI config, and builder spec
        """
        context_str = ""
        if project_context:
            context_str = f"\n\nProject Context:\n{json.dumps(project_context, indent=2)}"

        # Load and render formula if specified, or auto-suggest
        formula: Formula | None = None
        formula_context = ""
        suggested_formula_name: str | None = None
        suggestions: list[FormulaSuggestion] = []

        if formula_name and quacking_dir:
            # Explicit formula specified - use it
            try:
                manager = FormulaManager(quacking_dir)
                formula = manager.cook(formula_name, formula_variables or {})
                formula_context = self._build_formula_context(formula)
                logger.info(
                    "planning_using_formula",
                    formula=formula_name,
                    step_count=len(formula.steps),
                    trap_count=len(formula.traps),
                )
            except FormulaError as e:
                logger.warning("planning_formula_load_failed", error=str(e))
                # Continue without formula

        elif quacking_dir:
            # No formula specified - try auto-suggestion
            formula, suggestions = self._get_auto_formula(
                canonical_spec, quacking_dir, confidence_threshold=0.5
            )
            if formula:
                suggested_formula_name = formula.name
                formula_context = self._build_formula_context(formula)
                formula_context += (
                    "\n\n*Note: This formula was auto-suggested based on spec analysis.*"
                )
            elif suggestions:
                # Include suggestions in context even if none auto-selected
                formula_context = self._build_suggestions_context(suggestions)

        prompt = f"""Analyze this canonical specification and create a complete build plan.

## Canonical Specification

{canonical_spec}
{context_str}
{formula_context}

## Required Output

Respond with a JSON object containing:

1. `build_plan`: Object with:
   - `project_id`: A short identifier for the project
   - `components`: Array of component objects with name, description, steps, dependencies
   - `steps`: Array of step objects with step_id, component, description, requirements, dependencies, estimated_loc, estimated_hours

2. `ci_config`: Object with:
   - `pre_commit_hooks`: Array of hook configs (name, command, blocking, timeout). Include at least one blocking syntax/type-check hook appropriate for the project's language (e.g., `ruff check .` for Python, `eslint .` for JavaScript/TypeScript, `cargo clippy` for Rust). These hooks run BEFORE committing to catch obvious errors cheaply.
   - `post_commit_runners`: Array of runner configs (name, command, blocking, timeout, produces_coverage)
   - `coverage_requirements`: Object with minimum_overall, minimum_new_code, fail_on_decrease

3. `builder_spec`: The derived Builder Specification as a markdown string.
   - Remove all items marked with `### Trap` or `TRAP-XXX-X` identifiers
   - Remove ~20% of edge cases that test for "gotchas"
   - Reorganize by component
   - Add navigation aids between related requirements

4. `decomposition` (optional): If the project has 12+ steps AND 3+ independent modules/packages, include a decomposition plan:
   - `sub_projects`: Array of sub-project objects:
     - `name`: Short identifier (e.g., "auth", "api", "core")
     - `steps`: Array of step_ids belonging to this sub-project
     - `file_namespace`: File path prefix (e.g., "src/auth/")
     - `shared_interfaces`: Array of interface contracts between sub-projects:
       - `module`: Module path (e.g., "auth.models")
       - `exports`: Array of exported names (e.g., ["User", "Session"])
       - `types`: Array of type definitions (e.g., ["UserID = str"])
       - `description`: What this interface provides
     - `depends_on`: Array of other sub-project names this depends on
   - `integration_tests`: Array of test file paths for cross-module validation
   - `dependency_order`: Array of arrays of sub-project names — groups that can run in parallel

   Only include decomposition when the project genuinely benefits from it. Keep tightly coupled code together (e.g., a model + its tests + its API endpoint = one sub-project). Do NOT decompose projects with fewer than 12 steps.

Respond ONLY with the JSON object, no additional text."""

        response, metrics = await self.invoke(prompt)

        try:
            data = self._parse_json_response(response)
            return self._parse_planning_result(data, metrics, formula, suggested_formula_name)
        except Exception as e:
            # Check if truncation caused the parse failure
            if metrics.output_tokens >= self.max_tokens - 10:
                raise AgentError(
                    f"Planning response was truncated at {metrics.output_tokens} tokens "
                    f"(max_tokens={self.max_tokens}). The spec may be too large for a "
                    f"single planning call. Consider increasing max_tokens or simplifying the spec."
                )
            raise AgentError(f"Failed to parse planning result: {e}")

    async def revise_plan(
        self,
        plan_result: "PlanningResult",
        issues: list[str],
        canonical_spec: str,
    ) -> "PlanningResult":
        """
        Revise the build plan based on review feedback.

        Continues the planner's conversation with the review issues,
        asking it to produce an updated plan.

        Args:
            plan_result: The current plan result to revise
            issues: List of issues identified by the reviewer
            canonical_spec: The canonical specification for reference

        Returns:
            Updated PlanningResult
        """
        issues_text = "\n".join(f"- {issue}" for issue in issues)
        prompt = f"""The plan reviewer identified the following issues with your build plan:

{issues_text}

Please revise your build plan to address these issues. The canonical specification is:

{canonical_spec}

Respond with the same JSON format as before (build_plan, ci_config, builder_spec)."""

        response, metrics = await self.invoke(prompt)

        try:
            data = self._parse_json_response(response)
            return self._parse_planning_result(data, metrics, None, None)
        except Exception as e:
            if metrics.output_tokens >= self.max_tokens - 10:
                raise AgentError(
                    f"Planning revision was truncated at {metrics.output_tokens} tokens."
                )
            raise AgentError(f"Failed to parse revised planning result: {e}")

    def _build_formula_context(self, formula: Formula) -> str:
        """Build context string from a formula for inclusion in the prompt."""
        parts = [
            "",
            f"## Formula Template: {formula.name}",
            "",
            formula.description,
            "",
        ]

        if formula.steps:
            parts.append("### Workflow Steps (use as foundation)")
            parts.append("")
            for step in formula.steps:
                deps = f" (depends on: {', '.join(step.needs)})" if step.needs else ""
                parts.append(f"- **{step.id}**: {step.title}{deps}")
                if step.description:
                    parts.append(f"  {step.description}")
                if step.review_focus:
                    parts.append(f"  *Review focus: {step.review_focus}*")
            parts.append("")

        if formula.traps:
            parts.append("### Hidden Requirements (traps for review verification)")
            parts.append("")
            for trap in formula.traps:
                parts.append(f"- **{trap.id}**: {trap.description}")
            parts.append("")
            parts.append(
                "Note: Include these traps in the Canonical Specification but withhold from Builder Specification."
            )
            parts.append("")

        if formula.ci_hooks or formula.ci_runners:
            parts.append("### CI Configuration (use these commands)")
            parts.append("")
            if formula.ci_hooks:
                parts.append("Pre-commit hooks:")
                for hook in formula.ci_hooks:
                    blocking = " (blocking)" if hook.blocking else ""
                    parts.append(f"  - {hook.name}: `{hook.command}`{blocking}")
            if formula.ci_runners:
                parts.append("Post-commit runners:")
                for runner in formula.ci_runners:
                    blocking = " (blocking)" if runner.blocking else ""
                    coverage = " (produces coverage)" if runner.produces_coverage else ""
                    parts.append(f"  - {runner.name}: `{runner.command}`{blocking}{coverage}")
            parts.append("")

        if formula.spec_template:
            parts.append("### Spec Template")
            parts.append("Use this template structure for the relevant sections:")
            parts.append("```")
            # Truncate if too long
            template = formula.spec_template
            if len(template) > 2000:
                template = template[:2000] + "\n... (truncated)"
            parts.append(template)
            parts.append("```")
            parts.append("")

        parts.append(
            "Incorporate the formula's workflow steps, CI configuration, and traps into your plan."
        )

        return "\n".join(parts)

    def _build_suggestions_context(self, suggestions: list[FormulaSuggestion]) -> str:
        """Build context string from formula suggestions for inclusion in the prompt."""
        if not suggestions:
            return ""

        parts = [
            "",
            "## Suggested Formulas",
            "",
            "Based on spec analysis, these formulas may be relevant:",
            "",
        ]

        for i, s in enumerate(suggestions[:3]):  # Top 3 suggestions
            confidence = "high" if s.score >= 0.5 else "medium" if s.score >= 0.3 else "low"
            parts.append(f"{i + 1}. **{s.name}** ({confidence} confidence)")
            parts.append(f"   {s.description}")
            parts.append("")

        parts.append(
            "Consider incorporating patterns from these formulas into your CI configuration."
        )

        return "\n".join(parts)

    @staticmethod
    def _coerce_numeric(value: Any, target_type: type = int) -> int | float:
        """Coerce a value to a number, handling range strings like '350-500'."""
        if isinstance(value, int | float):
            result = target_type(value)
            return int(result) if target_type is int else float(result)
        if isinstance(value, str):
            import re

            # Handle range strings like "350-500" -> take the midpoint
            range_match = re.match(r"(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)", value)
            if range_match:
                low = float(range_match.group(1))
                high = float(range_match.group(2))
                mid = (low + high) / 2
                return int(mid) if target_type is int else float(mid)
            # Handle strings with ~ prefix like "~200"
            cleaned = re.sub(r"[^\d.]", "", value)
            if cleaned:
                parsed = float(cleaned)
                return int(parsed) if target_type is int else float(parsed)
        return 0 if target_type is int else 0.0

    def _parse_planning_result(
        self,
        data: dict[str, Any],
        metrics: AgentMetrics,
        formula: Formula | None = None,
        suggested_formula: str | None = None,
    ) -> PlanningResult:
        """Parse the planning result from JSON."""
        # Parse build plan
        plan_data = data.get("build_plan", {})

        components = []
        for comp in plan_data.get("components", []):
            components.append(
                ComponentPlan(
                    name=comp.get("name", ""),
                    description=comp.get("description", ""),
                    steps=comp.get("steps", []),
                    dependencies=comp.get("dependencies", []),
                )
            )

        steps = []
        for step in plan_data.get("steps", []):
            steps.append(
                BuildStep(
                    step_id=step.get("step_id", ""),
                    component=step.get("component", ""),
                    description=step.get("description", ""),
                    requirements=step.get("requirements", []),
                    dependencies=step.get("dependencies", []),
                    estimated_loc=int(self._coerce_numeric(step.get("estimated_loc", 0), int)),
                    estimated_hours=self._coerce_numeric(step.get("estimated_hours", 0.0), float),
                    parallelizable=step.get("parallelizable", True),
                    testing_requirements=step.get("testing_requirements", []),
                )
            )

        build_plan = BuildPlan(
            project_id=plan_data.get("project_id", "project"),
            created_at=datetime.now(),
            components=components,
            steps=steps,
            total_estimated_loc=sum(s.estimated_loc for s in steps),
            total_estimated_hours=sum(s.estimated_hours for s in steps),
        )

        # Parse CI config (merge with formula if provided)
        ci_data = data.get("ci_config", {})

        # Start with formula CI config if available (takes priority)
        hooks: list[HookConfig] = []
        runners: list[RunnerConfig] = []
        hook_names: set[str] = set()
        runner_names: set[str] = set()

        if formula:
            for fh in formula.ci_hooks:
                hooks.append(
                    HookConfig(
                        name=fh.name,
                        command=fh.command,
                        blocking=fh.blocking,
                        timeout_seconds=fh.timeout_seconds,
                    )
                )
                hook_names.add(fh.name)

            for fr in formula.ci_runners:
                runners.append(
                    RunnerConfig(
                        name=fr.name,
                        command=fr.command,
                        blocking=fr.blocking,
                        timeout_seconds=fr.timeout_seconds,
                        produces_coverage=fr.produces_coverage,
                    )
                )
                runner_names.add(fr.name)

        # Add AI-generated hooks/runners that don't duplicate formula ones
        for h in ci_data.get("pre_commit_hooks", []):
            name = h.get("name", "")
            if name and name not in hook_names:
                hooks.append(
                    HookConfig(
                        name=name,
                        command=h.get("command", ""),
                        blocking=h.get("blocking", True),
                        timeout_seconds=h.get("timeout", 30),
                    )
                )
                hook_names.add(name)

        for r in ci_data.get("post_commit_runners", []):
            name = r.get("name", "")
            if name and name not in runner_names:
                runners.append(
                    RunnerConfig(
                        name=name,
                        command=r.get("command", ""),
                        blocking=r.get("blocking", False),
                        timeout_seconds=r.get("timeout", 300),
                        produces_coverage=r.get("produces_coverage", False),
                    )
                )
                runner_names.add(name)

        cov_data = ci_data.get("coverage_requirements", {})
        coverage = CoverageRequirements(
            minimum_overall=cov_data.get("minimum_overall", 80.0),
            minimum_new_code=cov_data.get("minimum_new_code", 90.0),
            fail_on_decrease=cov_data.get("fail_on_decrease", True),
        )

        ci_config = CIConfig(
            pre_commit_hooks=hooks,
            post_commit_runners=runners,
            coverage_requirements=coverage,
        )

        # Get builder spec
        builder_spec = data.get("builder_spec", "")

        return PlanningResult(
            build_plan=build_plan,
            ci_config=ci_config,
            builder_spec=builder_spec,
            metrics=metrics,
            suggested_formula=suggested_formula,
            decomposition_data=data.get("decomposition"),
        )

    def derive_builder_spec(
        self,
        canonical_spec: str,
        build_plan: BuildPlan,
    ) -> str:
        """
        Derive the Builder Specification from the Canonical Specification.

        This is a deterministic transformation that:
        1. Removes traps (TRAP-XXX-X identifiers)
        2. Withholds ~20% of edge cases
        3. Reorganizes by component
        4. Adds navigation aids

        Note: This is called internally by create_plan() but can also
        be called separately for spec updates.
        """
        lines = canonical_spec.split("\n")
        filtered_lines = []
        in_trap_section = False
        edge_case_count = 0
        withheld_count = 0

        # First pass: remove traps and count edge cases
        for line in lines:
            # Check for trap markers
            if "### Trap" in line or re.match(r".*TRAP-\w+-\d+.*", line):
                in_trap_section = True
                continue

            # End trap section at next header
            if in_trap_section and line.startswith("#"):
                in_trap_section = False

            if in_trap_section:
                continue

            # Count edge cases
            if re.match(r".*EC-\d+-\d+.*", line):
                edge_case_count += 1

            filtered_lines.append(line)

        # Second pass: withhold ~20% of edge cases
        result_lines = []
        edge_cases_seen = 0

        for line in filtered_lines:
            if re.match(r".*EC-\d+-\d+.*", line):
                edge_cases_seen += 1
                # Withhold every 5th edge case (20%)
                if edge_cases_seen % 5 == 0:
                    withheld_count += 1
                    continue

            result_lines.append(line)

        # Add header indicating this is the Builder Spec
        header = """# Builder Specification

> This specification is derived from the Canonical Specification.
> Some requirements and edge cases are intentionally withheld to verify
> the Builder's thoroughness during implementation.

"""
        return header + "\n".join(result_lines)

    async def create_sub_tasks(
        self,
        step: BuildStep,
        builder_analysis: dict[str, Any],
        max_files_per_task: int = 3,
    ) -> tuple[list[dict[str, Any]], AgentMetrics]:
        """
        Create sub-tasks from Builder's step analysis.

        Takes the Builder's proposed approach and chunks it into
        manageable sub-tasks that can be executed without hitting
        token limits.

        Args:
            step: The build step being chunked
            builder_analysis: Analysis from Builder.analyze_step()
            max_files_per_task: Maximum files per sub-task

        Returns:
            Tuple of (sub_tasks list, metrics)
        """
        proposed_files = builder_analysis.get("proposed_files", [])
        complexity = builder_analysis.get("complexity", "medium")

        # For low complexity or few files, no chunking needed
        if complexity == "low" or len(proposed_files) <= max_files_per_task:
            logger.debug(
                "planner_no_chunking_needed",
                step_id=step.step_id,
                file_count=len(proposed_files),
                complexity=complexity,
            )
            return [], AgentMetrics(agent_type="planning", model=self.model)

        logger.info(
            "planner_creating_subtasks", step_id=step.step_id, file_count=len(proposed_files)
        )

        prompt = self._build_sub_task_prompt(step, builder_analysis, max_files_per_task)
        response, metrics = await self.invoke(prompt)

        try:
            data = self._parse_json_response(response)
            sub_tasks = data.get("sub_tasks", [])
            logger.info(
                "planner_subtasks_created", step_id=step.step_id, subtask_count=len(sub_tasks)
            )
            return sub_tasks, metrics
        except AgentError:
            # Fallback: simple chunking by file count
            logger.warning("planner_fallback_chunking", step_id=step.step_id)
            sub_tasks = self._simple_chunk_files(proposed_files, max_files_per_task, step.step_id)
            return sub_tasks, metrics

    def _build_sub_task_prompt(
        self,
        step: BuildStep,
        builder_analysis: dict[str, Any],
        max_files_per_task: int,
    ) -> str:
        """Build prompt for sub-task creation."""
        proposed_files = builder_analysis.get("proposed_files", [])
        dependencies = builder_analysis.get("dependencies", {})

        prompt_parts = [
            f"# Create Sub-Tasks for Step: {step.step_id}",
            "",
            "## Step Description",
            step.description,
            "",
            "## Builder's Understanding",
            builder_analysis.get("understanding", ""),
            "",
            f"## Proposed Files ({len(proposed_files)} total)",
        ]

        for f in proposed_files:
            path = f.get("path", "")
            desc = f.get("description", "")
            lines = f.get("estimated_lines", "?")
            prompt_parts.append(f"- `{path}`: {desc} (~{lines} lines)")

        if dependencies:
            prompt_parts.extend(
                [
                    "",
                    "## File Dependencies",
                    json.dumps(dependencies, indent=2),
                ]
            )

        prompt_parts.extend(
            [
                "",
                "## Instructions",
                f"Chunk these files into sub-tasks with at most {max_files_per_task} files each.",
                "",
                "Respond with JSON containing:",
                "- `sub_tasks`: Array of sub-tasks, each with:",
                "  - `id`: Sub-task identifier (e.g., 'sub-1')",
                "  - `description`: What this sub-task accomplishes",
                "  - `files`: Array of file objects, each with `path`, `action`, `description`",
                "  - `depends_on`: Array of sub-task IDs this depends on",
                "",
                "Example file object format:",
                '  {"path": "backend/main.py", "action": "create", "description": "FastAPI app entry"}',
                "",
                "Guidelines:",
                "- Group related files together (e.g., model + its tests)",
                "- Respect dependencies (base classes before derived)",
                "- Keep sub-tasks independently testable when possible",
                "- Order sub-tasks by dependency (independent ones first)",
                "",
                "Respond ONLY with the JSON object.",
            ]
        )

        return "\n".join(prompt_parts)

    def _simple_chunk_files(
        self,
        proposed_files: list[dict[str, Any]],
        max_files_per_task: int,
        step_id: str,
    ) -> list[dict[str, Any]]:
        """Simple fallback chunking by file count."""
        sub_tasks: list[dict[str, Any]] = []
        for i in range(0, len(proposed_files), max_files_per_task):
            chunk = proposed_files[i : i + max_files_per_task]
            sub_tasks.append(
                {
                    "id": f"{step_id}-sub-{len(sub_tasks) + 1}",
                    "description": f"Files {i + 1}-{i + len(chunk)}",
                    "files": chunk,
                    "depends_on": [sub_tasks[-1]["id"]] if sub_tasks else [],
                }
            )
        return sub_tasks
