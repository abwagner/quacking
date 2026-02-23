"""Tests for project decomposition module."""

import pytest

from quacking.core.decomposition import (
    DecompositionPlan,
    InterfaceContract,
    SubProject,
    _compute_dependency_order,
    filter_spec_for_subproject,
    parse_decomposition,
    scope_ci_command,
)


class TestSubProject:
    """Tests for SubProject dataclass."""

    def test_basic_creation(self):
        sp = SubProject(name="auth", steps=["step-01", "step-02"])
        assert sp.name == "auth"
        assert sp.steps == ["step-01", "step-02"]
        assert sp.file_namespace == ""
        assert sp.shared_interfaces == []
        assert sp.depends_on == []

    def test_with_interfaces(self):
        iface = InterfaceContract(
            module="auth.models",
            exports=["User", "Session"],
            types=["UserID = str"],
            description="Auth data models",
        )
        sp = SubProject(
            name="api",
            steps=["step-03"],
            shared_interfaces=[iface],
            depends_on=["auth"],
        )
        assert len(sp.shared_interfaces) == 1
        assert sp.shared_interfaces[0].module == "auth.models"
        assert sp.depends_on == ["auth"]


class TestDecompositionPlan:
    """Tests for DecompositionPlan dataclass."""

    def test_is_decomposed_true(self):
        plan = DecompositionPlan(
            sub_projects=[
                SubProject(name="core", steps=["step-01"]),
                SubProject(name="api", steps=["step-02"]),
            ]
        )
        assert plan.is_decomposed is True

    def test_is_decomposed_false_single(self):
        plan = DecompositionPlan(
            sub_projects=[SubProject(name="all", steps=["step-01"])]
        )
        assert plan.is_decomposed is False

    def test_is_decomposed_false_empty(self):
        plan = DecompositionPlan(sub_projects=[])
        assert plan.is_decomposed is False


class TestParseDecomposition:
    """Tests for parse_decomposition function."""

    def _make_planning_output(self, num_steps=15, decomp=None):
        """Helper to create planning output with N steps."""
        steps = [{"step_id": f"step-{i:02d}"} for i in range(1, num_steps + 1)]
        output = {"build_plan": {"steps": steps}}
        if decomp is not None:
            output["decomposition"] = decomp
        return output

    def test_returns_none_when_no_decomposition(self):
        output = self._make_planning_output(num_steps=15)
        result = parse_decomposition(output)
        assert result is None

    def test_returns_none_when_below_threshold(self):
        output = self._make_planning_output(
            num_steps=8,
            decomp={
                "sub_projects": [
                    {"name": "a", "steps": ["step-01"]},
                    {"name": "b", "steps": ["step-02"]},
                ],
            },
        )
        result = parse_decomposition(output, threshold=12)
        assert result is None

    def test_returns_none_for_single_sub_project(self):
        output = self._make_planning_output(
            num_steps=15,
            decomp={"sub_projects": [{"name": "all", "steps": ["step-01"]}]},
        )
        result = parse_decomposition(output)
        assert result is None

    def test_parses_valid_decomposition(self):
        output = self._make_planning_output(
            num_steps=15,
            decomp={
                "sub_projects": [
                    {
                        "name": "core",
                        "steps": ["step-01", "step-02"],
                        "file_namespace": "src/core/",
                    },
                    {
                        "name": "api",
                        "steps": ["step-03", "step-04"],
                        "file_namespace": "src/api/",
                        "depends_on": ["core"],
                        "shared_interfaces": [
                            {
                                "module": "core.models",
                                "exports": ["User"],
                                "types": ["UserID = str"],
                                "description": "Core data models",
                            }
                        ],
                    },
                ],
                "integration_tests": ["tests/test_integration.py"],
                "dependency_order": [["core"], ["api"]],
            },
        )
        result = parse_decomposition(output)

        assert result is not None
        assert result.is_decomposed is True
        assert len(result.sub_projects) == 2
        assert result.sub_projects[0].name == "core"
        assert result.sub_projects[1].depends_on == ["core"]
        assert result.sub_projects[1].shared_interfaces[0].module == "core.models"
        assert result.integration_tests == ["tests/test_integration.py"]
        assert result.dependency_order == [["core"], ["api"]]

    def test_custom_threshold(self):
        output = self._make_planning_output(
            num_steps=5,
            decomp={
                "sub_projects": [
                    {"name": "a", "steps": ["step-01"]},
                    {"name": "b", "steps": ["step-02"]},
                ],
            },
        )
        # Below threshold
        assert parse_decomposition(output, threshold=10) is None
        # Above threshold
        result = parse_decomposition(output, threshold=3)
        assert result is not None


class TestComputeDependencyOrder:
    """Tests for _compute_dependency_order function."""

    def test_no_dependencies(self):
        sps = [
            SubProject(name="a", steps=[]),
            SubProject(name="b", steps=[]),
            SubProject(name="c", steps=[]),
        ]
        order = _compute_dependency_order(sps)
        # All should be in one group (parallel)
        assert len(order) == 1
        assert set(order[0]) == {"a", "b", "c"}

    def test_linear_dependencies(self):
        sps = [
            SubProject(name="a", steps=[], depends_on=[]),
            SubProject(name="b", steps=[], depends_on=["a"]),
            SubProject(name="c", steps=[], depends_on=["b"]),
        ]
        order = _compute_dependency_order(sps)
        assert len(order) == 3
        assert order[0] == ["a"]
        assert order[1] == ["b"]
        assert order[2] == ["c"]

    def test_diamond_dependencies(self):
        sps = [
            SubProject(name="base", steps=[], depends_on=[]),
            SubProject(name="left", steps=[], depends_on=["base"]),
            SubProject(name="right", steps=[], depends_on=["base"]),
            SubProject(name="top", steps=[], depends_on=["left", "right"]),
        ]
        order = _compute_dependency_order(sps)
        assert len(order) == 3
        assert order[0] == ["base"]
        assert set(order[1]) == {"left", "right"}
        assert order[2] == ["top"]

    def test_ignores_unknown_dependencies(self):
        sps = [
            SubProject(name="a", steps=[], depends_on=["nonexistent"]),
            SubProject(name="b", steps=[]),
        ]
        order = _compute_dependency_order(sps)
        # "nonexistent" is not a sub-project, so "a" has no real deps
        assert len(order) == 1
        assert set(order[0]) == {"a", "b"}


class TestScopeCICommand:
    """Tests for scope_ci_command function."""

    def test_scopes_pytest_command(self):
        sp = SubProject(name="auth", steps=[], file_namespace="src/auth/")
        result = scope_ci_command("pytest --tb=short -q", sp)
        assert "tests/test_auth" in result
        assert "pytest --tb=short -q" in result

    def test_no_namespace_returns_unchanged(self):
        sp = SubProject(name="all", steps=[], file_namespace="")
        result = scope_ci_command("pytest --tb=short", sp)
        assert result == "pytest --tb=short"

    def test_non_pytest_command_unchanged(self):
        sp = SubProject(name="auth", steps=[], file_namespace="src/auth/")
        result = scope_ci_command("ruff check .", sp)
        assert result == "ruff check ."


class TestFilterSpecForSubproject:
    """Tests for filter_spec_for_subproject function."""

    def test_filters_by_subproject_name(self):
        spec = """# Project Spec

## Overview
General project info.

## Auth Module
Auth requirements here.

## API Module
API requirements here.
"""
        sp = SubProject(name="auth", steps=["step-01"])
        filtered = filter_spec_for_subproject(spec, sp)
        assert "Auth Module" in filtered
        assert "Auth requirements" in filtered
        assert "Overview" in filtered  # Always included
        assert "API Module" not in filtered

    def test_empty_subproject_returns_full_spec(self):
        spec = "# Full spec content"
        sp = SubProject(name="", steps=[])
        result = filter_spec_for_subproject(spec, sp)
        assert result == spec

    def test_no_matching_sections_returns_full_spec(self):
        spec = """## Section A
Content A

## Section B
Content B
"""
        sp = SubProject(name="nonexistent", steps=["step-99"])
        result = filter_spec_for_subproject(spec, sp)
        # When nothing matches, return full spec as fallback
        assert result == spec

    def test_includes_general_sections(self):
        spec = """## General
Shared config.

## Auth
Auth stuff.

## Payments
Payment stuff.
"""
        sp = SubProject(name="auth", steps=[])
        filtered = filter_spec_for_subproject(spec, sp)
        assert "General" in filtered
        assert "Auth" in filtered
        assert "Payments" not in filtered
