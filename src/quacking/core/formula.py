"""
Formula System for Quacking VDD Framework.

Formulas are declarative, reusable workflow templates defined in TOML.
They provide pre-built patterns for common VDD scenarios including:
- Verification workflows (security review, performance audit)
- Spec templates (REST API, auth systems)
- CI configurations (Python, Node.js, Rust)

Similar to Claude skills but specialized for the Quacking workflow.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import toml

if TYPE_CHECKING:
    from quacking.core.config import QuackingConfig


class FormulaError(Exception):
    """Raised when formula operations fail."""

    pass


@dataclass
class FormulaVariable:
    """A variable that can be substituted in a formula."""

    name: str
    description: str
    required: bool = False
    default: str | None = None


@dataclass
class FormulaStep:
    """A single step in a formula workflow."""

    id: str
    title: str
    description: str
    needs: list[str] = field(default_factory=list)
    review_focus: str | None = None
    timeout_seconds: int | None = None


@dataclass
class FormulaTrap:
    """A trap (hidden requirement) in a formula."""

    id: str
    description: str
    hidden: bool = True


@dataclass
class FormulaCIHook:
    """A CI hook definition in a formula."""

    name: str
    command: str
    blocking: bool = True
    timeout_seconds: int = 30


@dataclass
class FormulaCIRunner:
    """A CI runner definition in a formula."""

    name: str
    command: str
    blocking: bool = True
    timeout_seconds: int = 300
    produces_coverage: bool = False


@dataclass
class Formula:
    """
    A complete formula definition.

    Formulas can define:
    - Workflow steps with dependencies
    - Variables for template substitution
    - Traps (hidden requirements)
    - CI/CD configurations
    - Spec template sections
    """

    name: str
    description: str
    version: int
    variables: dict[str, FormulaVariable] = field(default_factory=dict)
    steps: list[FormulaStep] = field(default_factory=list)
    traps: list[FormulaTrap] = field(default_factory=list)
    ci_hooks: list[FormulaCIHook] = field(default_factory=list)
    ci_runners: list[FormulaCIRunner] = field(default_factory=list)
    spec_template: str | None = None

    @classmethod
    def load(cls, path: Path) -> "Formula":
        """
        Load a formula from a TOML file.

        Args:
            path: Path to the .formula.toml file

        Returns:
            Loaded Formula instance

        Raises:
            FormulaError: If the file is invalid
        """
        if not path.exists():
            raise FormulaError(f"Formula file not found: {path}")

        try:
            data = toml.load(path)
        except toml.TomlDecodeError as e:
            raise FormulaError(f"Invalid TOML in formula: {e}")

        # Parse variables
        variables = {}
        for var_name, var_data in data.get("vars", {}).items():
            variables[var_name] = FormulaVariable(
                name=var_name,
                description=var_data.get("description", ""),
                required=var_data.get("required", False),
                default=var_data.get("default"),
            )

        # Parse steps
        steps = []
        for step_data in data.get("steps", []):
            steps.append(
                FormulaStep(
                    id=step_data["id"],
                    title=step_data.get("title", step_data["id"]),
                    description=step_data.get("description", ""),
                    needs=step_data.get("needs", []),
                    review_focus=step_data.get("review_focus") or step_data.get("adversary_focus"),
                    timeout_seconds=step_data.get("timeout_seconds"),
                )
            )

        # Parse traps
        traps = []
        for trap_data in data.get("traps", []):
            traps.append(
                FormulaTrap(
                    id=trap_data["id"],
                    description=trap_data.get("description", ""),
                    hidden=trap_data.get("hidden", True),
                )
            )

        # Parse CI hooks
        ci_hooks = []
        for hook_data in data.get("ci", {}).get("pre_commit_hooks", []):
            ci_hooks.append(
                FormulaCIHook(
                    name=hook_data["name"],
                    command=hook_data["command"],
                    blocking=hook_data.get("blocking", True),
                    timeout_seconds=hook_data.get("timeout_seconds", 30),
                )
            )

        # Parse CI runners
        ci_runners = []
        for runner_data in data.get("ci", {}).get("post_commit_runners", []):
            ci_runners.append(
                FormulaCIRunner(
                    name=runner_data["name"],
                    command=runner_data["command"],
                    blocking=runner_data.get("blocking", True),
                    timeout_seconds=runner_data.get("timeout_seconds", 300),
                    produces_coverage=runner_data.get("produces_coverage", False),
                )
            )

        # Parse spec template
        spec_sections = data.get("spec_sections", [])
        spec_template = None
        if spec_sections:
            spec_template = "\n\n".join(s.get("template", "") for s in spec_sections)

        return cls(
            name=data.get("formula", path.stem.replace(".formula", "")),
            description=data.get("description", ""),
            version=data.get("version", 1),
            variables=variables,
            steps=steps,
            traps=traps,
            ci_hooks=ci_hooks,
            ci_runners=ci_runners,
            spec_template=spec_template,
        )

    def validate_variables(self, provided: dict[str, str]) -> list[str]:
        """
        Validate that all required variables are provided.

        Args:
            provided: Dictionary of variable name -> value

        Returns:
            List of error messages (empty if valid)
        """
        errors = []
        for name, var in self.variables.items():
            if var.required and name not in provided:
                errors.append(f"Required variable '{name}' not provided")
        return errors

    def render(self, variables: dict[str, str]) -> "Formula":
        """
        Render the formula with variable substitution.

        Variables in the format {{var_name}} are replaced with their values.

        Args:
            variables: Dictionary of variable name -> value

        Returns:
            New Formula instance with variables substituted
        """
        # Merge with defaults
        final_vars = {}
        for name, var in self.variables.items():
            if name in variables:
                final_vars[name] = variables[name]
            elif var.default is not None:
                final_vars[name] = var.default

        def substitute(text: str) -> str:
            """Replace {{var}} patterns with values."""
            result = text
            for name, value in final_vars.items():
                result = result.replace(f"{{{{{name}}}}}", value)
            return result

        # Render steps
        rendered_steps = []
        for step in self.steps:
            rendered_steps.append(
                FormulaStep(
                    id=step.id,
                    title=substitute(step.title),
                    description=substitute(step.description),
                    needs=step.needs,
                    review_focus=step.review_focus,
                    timeout_seconds=step.timeout_seconds,
                )
            )

        # Render traps
        rendered_traps = []
        for trap in self.traps:
            rendered_traps.append(
                FormulaTrap(
                    id=trap.id,
                    description=substitute(trap.description),
                    hidden=trap.hidden,
                )
            )

        # Render spec template
        rendered_spec = None
        if self.spec_template:
            rendered_spec = substitute(self.spec_template)

        # Render CI hooks
        rendered_hooks = []
        for hook in self.ci_hooks:
            rendered_hooks.append(
                FormulaCIHook(
                    name=hook.name,
                    command=substitute(hook.command),
                    blocking=hook.blocking,
                    timeout_seconds=hook.timeout_seconds,
                )
            )

        # Render CI runners
        rendered_runners = []
        for runner in self.ci_runners:
            rendered_runners.append(
                FormulaCIRunner(
                    name=runner.name,
                    command=substitute(runner.command),
                    blocking=runner.blocking,
                    timeout_seconds=runner.timeout_seconds,
                    produces_coverage=runner.produces_coverage,
                )
            )

        return Formula(
            name=self.name,
            description=substitute(self.description),
            version=self.version,
            variables=self.variables,
            steps=rendered_steps,
            traps=rendered_traps,
            ci_hooks=rendered_hooks,
            ci_runners=rendered_runners,
            spec_template=rendered_spec,
        )

    def to_build_plan_steps(self) -> list[dict[str, Any]]:
        """
        Convert formula steps to build plan step format.

        Returns:
            List of step dictionaries compatible with BuildPlan
        """
        return [
            {
                "step_id": step.id,
                "description": step.description,
                "dependencies": step.needs,
                "review_focus": step.review_focus,
            }
            for step in self.steps
        ]


class FormulaManager:
    """
    Manages formula discovery, loading, and execution.

    Formulas are loaded from:
    1. Project-level: .quacking/formulas/
    2. User-level: ~/.quacking/formulas/
    3. Built-in: Bundled with Quacking
    """

    BUILTIN_FORMULAS_DIR = Path(__file__).parent.parent / "formulas"

    def __init__(self, quacking_dir: Path, user_dir: Path | None = None):
        """
        Initialize the formula manager.

        Args:
            quacking_dir: Project's .quacking directory
            user_dir: User's ~/.quacking directory (optional)
        """
        self.project_formulas_dir = quacking_dir / "formulas"
        self.user_formulas_dir = user_dir or Path.home() / ".quacking" / "formulas"

        # Ensure directories exist
        self.project_formulas_dir.mkdir(parents=True, exist_ok=True)

    def _get_formula_paths(self) -> list[Path]:
        """Get all directories to search for formulas."""
        paths = [self.project_formulas_dir]

        if self.user_formulas_dir.exists():
            paths.append(self.user_formulas_dir)

        if self.BUILTIN_FORMULAS_DIR.exists():
            paths.append(self.BUILTIN_FORMULAS_DIR)

        return paths

    def list_formulas(self) -> list[dict[str, str]]:
        """
        List all available formulas.

        Returns:
            List of dicts with 'name', 'description', 'source' keys
        """
        formulas = []
        seen_names = set()

        for search_path in self._get_formula_paths():
            if not search_path.exists():
                continue

            # Determine source label
            if search_path == self.project_formulas_dir:
                source = "project"
            elif search_path == self.user_formulas_dir:
                source = "user"
            else:
                source = "builtin"

            for formula_file in search_path.glob("*.formula.toml"):
                name = formula_file.stem.replace(".formula", "")

                # First found wins (project > user > builtin)
                if name in seen_names:
                    continue
                seen_names.add(name)

                try:
                    formula = Formula.load(formula_file)
                    formulas.append(
                        {
                            "name": formula.name,
                            "description": formula.description,
                            "source": source,
                            "path": str(formula_file),
                        }
                    )
                except FormulaError:
                    # Skip invalid formulas
                    continue

        return formulas

    def get_formula(self, name: str) -> Formula:
        """
        Load a formula by name.

        Args:
            name: Formula name (without .formula.toml extension)

        Returns:
            Loaded Formula instance

        Raises:
            FormulaError: If formula not found
        """
        for search_path in self._get_formula_paths():
            formula_file = search_path / f"{name}.formula.toml"
            if formula_file.exists():
                return Formula.load(formula_file)

        raise FormulaError(f"Formula not found: {name}")

    def cook(self, name: str, variables: dict[str, str]) -> Formula:
        """
        Load and render a formula with variables.

        Args:
            name: Formula name
            variables: Variable values to substitute

        Returns:
            Rendered Formula instance

        Raises:
            FormulaError: If formula not found or variables invalid
        """
        formula = self.get_formula(name)

        # Validate variables
        errors = formula.validate_variables(variables)
        if errors:
            raise FormulaError(f"Invalid variables: {'; '.join(errors)}")

        return formula.render(variables)

    def apply_ci_config(self, formula: Formula, config: "QuackingConfig") -> "QuackingConfig":
        """
        Apply a formula's CI configuration to a Quacking config.

        Args:
            formula: Formula with CI hooks/runners
            config: Existing Quacking configuration

        Returns:
            Updated configuration
        """
        from quacking.core.config import HookDefinition, RunnerDefinition

        # Add hooks
        for hook in formula.ci_hooks:
            config.ci.pre_commit_hooks.append(
                HookDefinition(
                    name=hook.name,
                    command=hook.command,
                    blocking=hook.blocking,
                    timeout_seconds=hook.timeout_seconds,
                )
            )

        # Add runners
        for runner in formula.ci_runners:
            config.ci.post_commit_runners.append(
                RunnerDefinition(
                    name=runner.name,
                    command=runner.command,
                    blocking=runner.blocking,
                    timeout_seconds=runner.timeout_seconds,
                    produces_coverage=runner.produces_coverage,
                )
            )

        return config
