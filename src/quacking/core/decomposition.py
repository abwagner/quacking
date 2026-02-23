"""
Project Decomposition for Quacking VDD Framework.

For large projects (15+ steps, 50+ files), decomposition breaks the project
into independent sub-projects, each running its own build pipeline. This
reduces per-agent context size, isolates CI failures, and enables future
parallel execution.

The Planning agent identifies module boundaries and outputs a decomposition
plan. The orchestrator spawns a child pipeline per sub-project, then runs
integration validation across the merged codebase.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class InterfaceContract:
    """Contract defining the boundary between two sub-projects.

    When sub-project A depends on sub-project B, the contract describes
    what B exports that A needs. The builder for A includes this contract
    in its context instead of B's full source code.
    """

    module: str  # e.g., "auth.models"
    exports: list[str] = field(default_factory=list)  # e.g., ["User", "Session"]
    types: list[str] = field(default_factory=list)  # e.g., ["UserID = str"]
    description: str = ""


@dataclass
class SubProject:
    """A self-contained unit of work within a decomposed project.

    Each sub-project gets its own builder agent instance, spec subset,
    and scoped CI (only its own test files). Sub-projects with no
    dependencies between them can run in parallel (future enhancement).
    """

    name: str
    steps: list[str]  # Step IDs belonging to this sub-project
    file_namespace: str = ""  # e.g., "src/auth/" — file path prefix
    shared_interfaces: list[InterfaceContract] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)  # Other sub-project names


@dataclass
class DecompositionPlan:
    """Plan for decomposing a large project into sub-projects.

    The dependency_order is a list of parallel groups: sub-projects
    within the same group have no dependencies on each other and can
    theoretically run concurrently. Groups must execute sequentially.

    Example: [["core", "utils"], ["api", "auth"], ["integration"]]
    means core+utils can run in parallel, then api+auth, then integration.
    """

    sub_projects: list[SubProject]
    integration_tests: list[str] = field(default_factory=list)
    dependency_order: list[list[str]] = field(default_factory=list)

    @property
    def is_decomposed(self) -> bool:
        """Whether this plan actually decomposes (more than 1 sub-project)."""
        return len(self.sub_projects) > 1


def parse_decomposition(
    planning_output: dict[str, Any],
    threshold: int = 12,
) -> DecompositionPlan | None:
    """Parse a decomposition plan from the planning agent's output.

    The planning agent may include a `decomposition` field in its output
    when the project is large enough to warrant splitting. This function
    parses that field into a structured DecompositionPlan.

    Args:
        planning_output: The full planning agent output dict.
            Expected to contain a `decomposition` key with:
            - sub_projects: list of {name, steps, file_namespace,
              shared_interfaces, depends_on}
            - integration_tests: list of test file paths
            - dependency_order: list of lists of sub-project names
        threshold: Minimum number of steps to consider decomposition.
            If the plan has fewer steps, returns None.

    Returns:
        DecompositionPlan if decomposition is warranted, None otherwise.
    """
    decomp_data = planning_output.get("decomposition")
    if not decomp_data:
        return None

    # Check if the project has enough steps to warrant decomposition
    build_plan = planning_output.get("build_plan", {})
    total_steps = len(build_plan.get("steps", []))
    if total_steps < threshold:
        return None

    sub_projects_data = decomp_data.get("sub_projects", [])
    if len(sub_projects_data) < 2:
        return None

    sub_projects = []
    for sp_data in sub_projects_data:
        interfaces = []
        for iface_data in sp_data.get("shared_interfaces", []):
            interfaces.append(
                InterfaceContract(
                    module=iface_data.get("module", ""),
                    exports=iface_data.get("exports", []),
                    types=iface_data.get("types", []),
                    description=iface_data.get("description", ""),
                )
            )

        sub_projects.append(
            SubProject(
                name=sp_data.get("name", ""),
                steps=sp_data.get("steps", []),
                file_namespace=sp_data.get("file_namespace", ""),
                shared_interfaces=interfaces,
                depends_on=sp_data.get("depends_on", []),
            )
        )

    dependency_order = decomp_data.get("dependency_order", [])
    if not dependency_order:
        # Build a simple dependency order from depends_on fields
        dependency_order = _compute_dependency_order(sub_projects)

    return DecompositionPlan(
        sub_projects=sub_projects,
        integration_tests=decomp_data.get("integration_tests", []),
        dependency_order=dependency_order,
    )


def _compute_dependency_order(sub_projects: list[SubProject]) -> list[list[str]]:
    """Compute execution order from sub-project dependencies.

    Uses topological sort to group sub-projects into parallel execution
    levels. Sub-projects with no unresolved dependencies go in the same group.

    Returns:
        List of groups, where each group is a list of sub-project names
        that can execute in parallel.
    """
    # Build dependency graph
    all_names = {sp.name for sp in sub_projects}
    deps: dict[str, set[str]] = {}
    for sp in sub_projects:
        # Only include dependencies that are actual sub-project names
        deps[sp.name] = {d for d in sp.depends_on if d in all_names}

    order: list[list[str]] = []
    resolved: set[str] = set()

    while len(resolved) < len(all_names):
        # Find all sub-projects whose dependencies are fully resolved
        ready = [
            name for name in all_names - resolved if deps.get(name, set()) <= resolved
        ]

        if not ready:
            # Circular dependency — break by including all remaining
            ready = list(all_names - resolved)

        order.append(sorted(ready))
        resolved.update(ready)

    return order


def scope_ci_command(
    base_command: str,
    sub_project: SubProject,
) -> str:
    """Modify a CI runner command to only test a sub-project's files.

    For pytest-based commands, adds path filters so only the sub-project's
    test files are executed. For other commands, returns the base command
    unchanged.

    Args:
        base_command: The original CI runner command (e.g., "pytest --tb=short -q")
        sub_project: The sub-project to scope to

    Returns:
        Modified command string scoped to the sub-project
    """
    if not sub_project.file_namespace:
        return base_command

    # For pytest commands, add the test directory
    if "pytest" in base_command:
        # Derive test path from file namespace
        # e.g., "src/auth/" -> "tests/test_auth*" or "tests/auth/"
        namespace = sub_project.file_namespace.rstrip("/")
        # Extract the last component: "src/auth" -> "auth"
        module_name = namespace.rsplit("/", 1)[-1] if "/" in namespace else namespace

        # Add test path filter
        test_paths = f"tests/test_{module_name}*.py tests/{module_name}/"
        return f"{base_command} {test_paths}"

    return base_command


def filter_spec_for_subproject(
    full_spec: str,
    sub_project: SubProject,
) -> str:
    """Extract the portion of the spec relevant to a sub-project.

    Looks for section headers matching the sub-project's name or steps,
    and includes those sections plus any shared/general sections.

    Args:
        full_spec: The full builder specification markdown
        sub_project: The sub-project to filter for

    Returns:
        Filtered specification string
    """
    if not sub_project.steps and not sub_project.name:
        return full_spec

    lines = full_spec.split("\n")
    result_lines: list[str] = []
    in_relevant_section = True  # Start by including header/preamble
    section_depth = 0

    # Keywords that indicate sections relevant to this sub-project
    keywords = {sub_project.name.lower()}
    for step_id in sub_project.steps:
        keywords.add(step_id.lower())
    if sub_project.file_namespace:
        # "src/auth/" -> "auth"
        ns = sub_project.file_namespace.strip("/").rsplit("/", 1)[-1]
        keywords.add(ns.lower())

    # Sections that are always relevant
    always_include = {"overview", "general", "shared", "common", "global", "introduction"}

    for line in lines:
        # Detect section headers (## or ###)
        header_match = re.match(r"^(#{1,4})\s+(.+)", line)
        if header_match:
            depth = len(header_match.group(1))
            title = header_match.group(2).strip().lower()

            # Check if this section is relevant
            is_relevant = (
                any(kw in title for kw in keywords)
                or any(kw in title for kw in always_include)
            )

            if depth <= 2:
                # Top-level section: toggle relevance
                in_relevant_section = is_relevant
                section_depth = depth
            elif depth > section_depth and in_relevant_section:
                # Sub-section within a relevant section: keep
                pass
            else:
                in_relevant_section = is_relevant

        if in_relevant_section:
            result_lines.append(line)

    filtered = "\n".join(result_lines)
    return filtered if filtered.strip() else full_spec
