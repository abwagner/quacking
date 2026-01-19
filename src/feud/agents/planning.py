"""
Planning Agent for Feud VDD Framework.

The Planning Agent runs once at the start of a project to:
- Analyze the canonical specification
- Create an optimal build plan with steps and dependencies
- Design the CI/CD infrastructure
- Derive the Builder Specification from the Canonical Specification
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional

from feud.agents.base import Agent, AgentError, AgentMetrics
from feud.core.models import (
    BuildPlan,
    BuildStep,
    CIConfig,
    ComponentPlan,
    CoverageRequirements,
    HookConfig,
    RunnerConfig,
)


@dataclass
class PlanningResult:
    """Result of the planning phase."""
    build_plan: BuildPlan
    ci_config: CIConfig
    builder_spec: str
    metrics: AgentMetrics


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

VDD uses a Builder Agent that works on one step at a time, with each step reviewed by Adversarial Agents. Key constraints you must plan for:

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
   - Results feed back to the orchestrator for adversary context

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

    async def create_plan(
        self,
        canonical_spec: str,
        project_context: Optional[dict] = None,
    ) -> PlanningResult:
        """
        Create a complete build plan from the canonical specification.

        Args:
            canonical_spec: The canonical specification content
            project_context: Optional context (language, framework, etc.)

        Returns:
            PlanningResult with build plan, CI config, and builder spec
        """
        context_str = ""
        if project_context:
            context_str = f"\n\nProject Context:\n{json.dumps(project_context, indent=2)}"

        prompt = f"""Analyze this canonical specification and create a complete build plan.

## Canonical Specification

{canonical_spec}
{context_str}

## Required Output

Respond with a JSON object containing:

1. `build_plan`: Object with:
   - `project_id`: A short identifier for the project
   - `components`: Array of component objects with name, description, steps, dependencies
   - `steps`: Array of step objects with step_id, component, description, requirements, dependencies, estimated_loc, estimated_hours

2. `ci_config`: Object with:
   - `pre_commit_hooks`: Array of hook configs (name, command, blocking, timeout)
   - `post_commit_runners`: Array of runner configs (name, command, blocking, timeout, produces_coverage)
   - `coverage_requirements`: Object with minimum_overall, minimum_new_code, fail_on_decrease

3. `builder_spec`: The derived Builder Specification as a markdown string.
   - Remove all items marked with `### Trap` or `TRAP-XXX-X` identifiers
   - Remove ~20% of edge cases that test for "gotchas"
   - Reorganize by component
   - Add navigation aids between related requirements

Respond ONLY with the JSON object, no additional text."""

        response, metrics = await self.invoke(prompt)

        try:
            data = self._parse_json_response(response)
            return self._parse_planning_result(data, metrics)
        except Exception as e:
            raise AgentError(f"Failed to parse planning result: {e}")

    def _parse_planning_result(self, data: dict, metrics: AgentMetrics) -> PlanningResult:
        """Parse the planning result from JSON."""
        # Parse build plan
        plan_data = data.get("build_plan", {})

        components = []
        for comp in plan_data.get("components", []):
            components.append(ComponentPlan(
                name=comp.get("name", ""),
                description=comp.get("description", ""),
                steps=comp.get("steps", []),
                dependencies=comp.get("dependencies", []),
            ))

        steps = []
        for step in plan_data.get("steps", []):
            steps.append(BuildStep(
                step_id=step.get("step_id", ""),
                component=step.get("component", ""),
                description=step.get("description", ""),
                requirements=step.get("requirements", []),
                dependencies=step.get("dependencies", []),
                estimated_loc=step.get("estimated_loc", 0),
                estimated_hours=step.get("estimated_hours", 0.0),
                parallelizable=step.get("parallelizable", True),
                testing_requirements=step.get("testing_requirements", []),
            ))

        build_plan = BuildPlan(
            project_id=plan_data.get("project_id", "project"),
            created_at=datetime.now(),
            components=components,
            steps=steps,
            total_estimated_loc=sum(s.estimated_loc for s in steps),
            total_estimated_hours=sum(s.estimated_hours for s in steps),
        )

        # Parse CI config
        ci_data = data.get("ci_config", {})

        hooks = [
            HookConfig(
                name=h.get("name", ""),
                command=h.get("command", ""),
                blocking=h.get("blocking", True),
                timeout_seconds=h.get("timeout", 30),
            )
            for h in ci_data.get("pre_commit_hooks", [])
        ]

        runners = [
            RunnerConfig(
                name=r.get("name", ""),
                command=r.get("command", ""),
                blocking=r.get("blocking", False),
                timeout_seconds=r.get("timeout", 300),
                produces_coverage=r.get("produces_coverage", False),
            )
            for r in ci_data.get("post_commit_runners", [])
        ]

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
        header = f"""# Builder Specification

> This specification is derived from the Canonical Specification.
> Some requirements and edge cases are intentionally withheld to verify
> the Builder's thoroughness during implementation.

"""
        return header + "\n".join(result_lines)
