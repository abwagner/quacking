"""Tests for Formula system."""

import tempfile
from pathlib import Path

import pytest

from quacking.core.formula import (
    Formula,
    FormulaError,
    FormulaManager,
    FormulaStep,
    FormulaVariable,
)


class TestFormulaVariable:
    """Tests for FormulaVariable dataclass."""

    def test_create_variable(self):
        var = FormulaVariable(
            name="project_name",
            description="Name of the project",
        )

        assert var.name == "project_name"
        assert var.description == "Name of the project"
        assert var.required is False
        assert var.default is None

    def test_required_variable(self):
        var = FormulaVariable(
            name="api_key",
            description="API key for service",
            required=True,
        )

        assert var.required is True

    def test_variable_with_default(self):
        var = FormulaVariable(
            name="port",
            description="Server port",
            default="8080",
        )

        assert var.default == "8080"


class TestFormulaStep:
    """Tests for FormulaStep dataclass."""

    def test_create_step(self):
        step = FormulaStep(
            id="step-1",
            title="Initialize Project",
            description="Set up project structure",
        )

        assert step.id == "step-1"
        assert step.title == "Initialize Project"
        assert step.needs == []
        assert step.review_focus is None

    def test_step_with_dependencies(self):
        step = FormulaStep(
            id="step-2",
            title="Add Features",
            description="Implement features",
            needs=["step-1"],
        )

        assert step.needs == ["step-1"]

    def test_step_with_review_focus(self):
        step = FormulaStep(
            id="security-step",
            title="Security Implementation",
            description="Implement auth",
            review_focus="authentication_bypass",
        )

        assert step.review_focus == "authentication_bypass"


class TestFormula:
    """Tests for Formula class."""

    @pytest.fixture
    def formula_dir(self):
        """Create a temporary directory for formula files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    def test_load_basic_formula(self, formula_dir):
        """Test loading a basic formula from TOML."""
        formula_content = """
formula = "basic-test"
description = "A basic test formula"
version = 1

[[steps]]
id = "step-1"
title = "First Step"
description = "Do the first thing"
"""
        formula_file = formula_dir / "basic-test.formula.toml"
        formula_file.write_text(formula_content)

        formula = Formula.load(formula_file)

        assert formula.name == "basic-test"
        assert formula.description == "A basic test formula"
        assert formula.version == 1
        assert len(formula.steps) == 1
        assert formula.steps[0].id == "step-1"

    def test_load_formula_with_variables(self, formula_dir):
        """Test loading a formula with variable definitions."""
        formula_content = """
formula = "with-vars"
description = "Formula with variables"
version = 1

[vars.project_name]
description = "Name of the project"
required = true

[vars.port]
description = "Server port"
default = "3000"

[[steps]]
id = "step-1"
title = "Setup {{project_name}}"
description = "Initialize {{project_name}} on port {{port}}"
"""
        formula_file = formula_dir / "with-vars.formula.toml"
        formula_file.write_text(formula_content)

        formula = Formula.load(formula_file)

        assert "project_name" in formula.variables
        assert formula.variables["project_name"].required is True
        assert formula.variables["port"].default == "3000"

    def test_load_formula_with_traps(self, formula_dir):
        """Test loading a formula with traps."""
        formula_content = """
formula = "with-traps"
description = "Formula with traps"
version = 1

[[steps]]
id = "step-1"
title = "Step"
description = "Do something"

[[traps]]
id = "trap-1"
description = "Hidden edge case"
hidden = true
"""
        formula_file = formula_dir / "with-traps.formula.toml"
        formula_file.write_text(formula_content)

        formula = Formula.load(formula_file)

        assert len(formula.traps) == 1
        assert formula.traps[0].id == "trap-1"
        assert formula.traps[0].hidden is True

    def test_load_formula_with_ci(self, formula_dir):
        """Test loading a formula with CI configuration."""
        formula_content = """
formula = "with-ci"
description = "Formula with CI"
version = 1

[[steps]]
id = "step-1"
title = "Step"
description = "Do something"

[ci]
[[ci.pre_commit_hooks]]
name = "lint"
command = "npm run lint"
blocking = true
timeout_seconds = 60

[[ci.post_commit_runners]]
name = "test"
command = "npm test"
produces_coverage = true
"""
        formula_file = formula_dir / "with-ci.formula.toml"
        formula_file.write_text(formula_content)

        formula = Formula.load(formula_file)

        assert len(formula.ci_hooks) == 1
        assert formula.ci_hooks[0].name == "lint"
        assert formula.ci_hooks[0].blocking is True

        assert len(formula.ci_runners) == 1
        assert formula.ci_runners[0].name == "test"
        assert formula.ci_runners[0].produces_coverage is True

    def test_load_formula_with_spec_template(self, formula_dir):
        """Test loading a formula with spec template."""
        formula_content = '''
formula = "with-spec"
description = "Formula with spec template"
version = 1

[[steps]]
id = "step-1"
title = "Step"
description = "Do something"

[[spec_sections]]
template = """
# {{project_name}} API

## Endpoints
- GET /api/health
"""
'''
        formula_file = formula_dir / "with-spec.formula.toml"
        formula_file.write_text(formula_content)

        formula = Formula.load(formula_file)

        assert formula.spec_template is not None
        assert "{{project_name}}" in formula.spec_template

    def test_load_nonexistent_formula(self, formula_dir):
        """Test that loading non-existent formula raises error."""
        with pytest.raises(FormulaError, match="not found"):
            Formula.load(formula_dir / "nonexistent.formula.toml")

    def test_load_invalid_toml(self, formula_dir):
        """Test that invalid TOML raises error."""
        formula_file = formula_dir / "invalid.formula.toml"
        formula_file.write_text("this is not valid toml [[[")

        with pytest.raises(FormulaError, match="Invalid TOML"):
            Formula.load(formula_file)

    def test_validate_variables_all_provided(self, formula_dir):
        """Test validation when all required variables provided."""
        formula_content = """
formula = "test"
description = "Test"
version = 1

[vars.required_var]
description = "Required"
required = true

[vars.optional_var]
description = "Optional"
required = false
"""
        formula_file = formula_dir / "test.formula.toml"
        formula_file.write_text(formula_content)

        formula = Formula.load(formula_file)
        errors = formula.validate_variables({"required_var": "value"})

        assert errors == []

    def test_validate_variables_missing_required(self, formula_dir):
        """Test validation when required variable missing."""
        formula_content = """
formula = "test"
description = "Test"
version = 1

[vars.required_var]
description = "Required"
required = true
"""
        formula_file = formula_dir / "test.formula.toml"
        formula_file.write_text(formula_content)

        formula = Formula.load(formula_file)
        errors = formula.validate_variables({})

        assert len(errors) == 1
        assert "required_var" in errors[0]

    def test_render_substitutes_variables(self, formula_dir):
        """Test that render substitutes variables."""
        formula_content = """
formula = "render-test"
description = "{{project_name}} project"
version = 1

[vars.project_name]
description = "Project name"
required = true

[[steps]]
id = "step-1"
title = "Setup {{project_name}}"
description = "Initialize {{project_name}}"
"""
        formula_file = formula_dir / "render-test.formula.toml"
        formula_file.write_text(formula_content)

        formula = Formula.load(formula_file)
        rendered = formula.render({"project_name": "MyApp"})

        assert rendered.description == "MyApp project"
        assert rendered.steps[0].title == "Setup MyApp"
        assert rendered.steps[0].description == "Initialize MyApp"

    def test_render_uses_defaults(self, formula_dir):
        """Test that render uses default values."""
        formula_content = """
formula = "default-test"
description = "Port: {{port}}"
version = 1

[vars.port]
description = "Port"
default = "8080"
"""
        formula_file = formula_dir / "default-test.formula.toml"
        formula_file.write_text(formula_content)

        formula = Formula.load(formula_file)
        rendered = formula.render({})  # No variables provided

        assert rendered.description == "Port: 8080"

    def test_render_overrides_defaults(self, formula_dir):
        """Test that provided variables override defaults."""
        formula_content = """
formula = "override-test"
description = "Port: {{port}}"
version = 1

[vars.port]
description = "Port"
default = "8080"
"""
        formula_file = formula_dir / "override-test.formula.toml"
        formula_file.write_text(formula_content)

        formula = Formula.load(formula_file)
        rendered = formula.render({"port": "3000"})

        assert rendered.description == "Port: 3000"

    def test_to_build_plan_steps(self, formula_dir):
        """Test conversion to build plan steps."""
        formula_content = """
formula = "plan-test"
description = "Test"
version = 1

[[steps]]
id = "step-1"
title = "First"
description = "First step"

[[steps]]
id = "step-2"
title = "Second"
description = "Second step"
needs = ["step-1"]
review_focus = "security"
"""
        formula_file = formula_dir / "plan-test.formula.toml"
        formula_file.write_text(formula_content)

        formula = Formula.load(formula_file)
        plan_steps = formula.to_build_plan_steps()

        assert len(plan_steps) == 2
        assert plan_steps[0]["step_id"] == "step-1"
        assert plan_steps[0]["dependencies"] == []
        assert plan_steps[1]["step_id"] == "step-2"
        assert plan_steps[1]["dependencies"] == ["step-1"]
        assert plan_steps[1]["review_focus"] == "security"


class TestFormulaManager:
    """Tests for FormulaManager class."""

    @pytest.fixture
    def quacking_data_dir(self):
        """Create temporary .quacking directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            quacking_data_dir = Path(tmpdir) / ".quacking"
            quacking_data_dir.mkdir()
            yield quacking_data_dir

    @pytest.fixture
    def user_dir(self):
        """Create temporary user .quacking directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            user_dir = Path(tmpdir) / ".quacking"
            user_dir.mkdir()
            yield user_dir

    def test_init_creates_formulas_dir(self, quacking_data_dir):
        """Test that init creates formulas directory."""
        formulas_dir = quacking_data_dir / "formulas"
        assert not formulas_dir.exists()

        manager = FormulaManager(quacking_data_dir)

        assert formulas_dir.exists()

    def test_list_formulas_includes_builtin(self, quacking_data_dir):
        """Test that listing formulas includes builtin formulas."""
        manager = FormulaManager(quacking_data_dir)
        formulas = manager.list_formulas()

        # Should have builtin formulas
        builtin_formulas = [f for f in formulas if f["source"] == "builtin"]
        assert len(builtin_formulas) > 0

    def test_list_formulas_from_project(self, quacking_data_dir):
        """Test listing formulas from project directory."""
        manager = FormulaManager(quacking_data_dir)

        # Create a formula
        formula_content = """
formula = "project-formula"
description = "Project-level formula"
version = 1
"""
        formula_file = manager.project_formulas_dir / "project-formula.formula.toml"
        formula_file.write_text(formula_content)

        formulas = manager.list_formulas()

        # Should have the project formula
        project_formulas = [f for f in formulas if f["source"] == "project"]
        assert len(project_formulas) == 1
        assert project_formulas[0]["name"] == "project-formula"

    def test_list_formulas_priority_project_over_user(self, quacking_data_dir, user_dir):
        """Test that project formulas take priority over user."""
        manager = FormulaManager(quacking_data_dir, user_dir=user_dir)

        # Create same-named formula in both places
        project_content = """
formula = "shared-name"
description = "Project version"
version = 1
"""
        user_content = """
formula = "shared-name"
description = "User version"
version = 1
"""
        user_formulas_dir = user_dir / "formulas"
        user_formulas_dir.mkdir()

        (manager.project_formulas_dir / "shared-name.formula.toml").write_text(project_content)
        (user_formulas_dir / "shared-name.formula.toml").write_text(user_content)

        formulas = manager.list_formulas()

        # Should only show project version
        matching = [f for f in formulas if f["name"] == "shared-name"]
        assert len(matching) == 1
        assert matching[0]["source"] == "project"
        assert matching[0]["description"] == "Project version"

    def test_get_formula_success(self, quacking_data_dir):
        """Test getting a formula by name."""
        manager = FormulaManager(quacking_data_dir)

        formula_content = """
formula = "get-test"
description = "Test formula"
version = 1

[[steps]]
id = "step-1"
title = "Step"
description = "Do something"
"""
        (manager.project_formulas_dir / "get-test.formula.toml").write_text(formula_content)

        formula = manager.get_formula("get-test")

        assert formula.name == "get-test"
        assert len(formula.steps) == 1

    def test_get_formula_not_found(self, quacking_data_dir):
        """Test getting non-existent formula."""
        manager = FormulaManager(quacking_data_dir)

        with pytest.raises(FormulaError, match="not found"):
            manager.get_formula("nonexistent")

    def test_cook_validates_and_renders(self, quacking_data_dir):
        """Test cook method validates and renders."""
        manager = FormulaManager(quacking_data_dir)

        formula_content = """
formula = "cook-test"
description = "{{app_name}} app"
version = 1

[vars.app_name]
description = "App name"
required = true

[[steps]]
id = "step-1"
title = "Setup {{app_name}}"
description = "Initialize"
"""
        (manager.project_formulas_dir / "cook-test.formula.toml").write_text(formula_content)

        rendered = manager.cook("cook-test", {"app_name": "MyApp"})

        assert rendered.description == "MyApp app"
        assert rendered.steps[0].title == "Setup MyApp"

    def test_cook_fails_on_missing_required(self, quacking_data_dir):
        """Test cook fails when required variable missing."""
        manager = FormulaManager(quacking_data_dir)

        formula_content = """
formula = "cook-fail"
description = "Test"
version = 1

[vars.required_var]
description = "Required"
required = true
"""
        (manager.project_formulas_dir / "cook-fail.formula.toml").write_text(formula_content)

        with pytest.raises(FormulaError, match="Invalid variables"):
            manager.cook("cook-fail", {})
