"""
Quacking CLI - Command line interface for VDD Framework.

Provides commands for initializing projects, running orchestration,
managing escalations, and monitoring the build process.
"""

import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import click
from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table
from rich.tree import Tree

from quacking.core.config import QuackingConfig, load_config
from quacking.core.escalation_handler import EscalationHandler
from quacking.core.formula import FormulaError, FormulaManager
from quacking.core.git_manager import GitManager
from quacking.core.logging import configure_logging, get_logger
from quacking.core.models import Escalation
from quacking.core.orchestrator import OrchestratorError, ProjectResult, VDDOrchestrator

console = Console()
logger = get_logger(__name__)


# ============================================================================
# Main CLI Group
# ============================================================================


@click.group()
@click.version_option(version="0.1.0", prog_name="quacking")
@click.option("--config", "-c", type=click.Path(), help="Path to config file")
@click.option(
    "--log-level",
    "-l",
    type=click.Choice(["DEBUG", "INFO", "WARNING", "ERROR"]),
    default="INFO",
    help="Log level",
)
@click.option(
    "--log-dir", type=click.Path(), help="Directory for log files (defaults to .logs)"
)
@click.pass_context
def main(ctx: click.Context, config: str | None, log_level: str, log_dir: str | None) -> None:
    """
    Quacking - Verification-Driven Development Framework.

    A multi-agent code review system that ensures code
    implementations match their specifications.
    """
    ctx.ensure_object(dict)

    # Configure logging
    log_path = Path(log_dir) if log_dir else Path.cwd() / ".logs"
    configure_logging(log_dir=log_path, level=log_level)

    if config:
        ctx.obj["config_path"] = Path(config)
    else:
        ctx.obj["config_path"] = Path.cwd() / ".quacking" / "config.toml"


# ============================================================================
# init command
# ============================================================================


@main.command()
@click.argument("project_name", required=False)
@click.option("--spec", "-s", type=click.Path(exists=True), help="Path to canonical specification")
@click.pass_context
def init(ctx: click.Context, project_name: str | None, spec: str | None) -> None:
    """
    Initialize a new Quacking project.

    Creates the necessary directory structure and configuration files
    for a VDD project.
    """
    project_dir = Path.cwd()

    if project_name:
        project_dir = project_dir / project_name
        project_dir.mkdir(exist_ok=True)

    quacking_dir = project_dir / ".quacking"

    if quacking_dir.exists():
        console.print("[yellow]Warning:[/yellow] .quacking directory already exists")
        if not click.confirm("Reinitialize?"):
            return

    # Create directory structure
    directories = [
        quacking_dir,
        quacking_dir / "projects",
        quacking_dir / "specs",
        quacking_dir / "history",
        quacking_dir / "escalations",
    ]

    for d in directories:
        d.mkdir(parents=True, exist_ok=True)

    # Create default config
    config_path = quacking_dir / "config.toml"

    if not config_path.exists():
        default_config = """# Quacking Configuration
# See documentation for all options

[project]
id = "{project_id}"
name = "{project_name}"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."

# Models use defaults from quacking.core.config (updated with new releases)
# Uncomment to override:
# [models]
# planning = "claude-opus-4-5-20251101"
# builder = "claude-sonnet-4-5-20250929"

[builder]
max_tokens_per_step = 4000
temperature = 0.3

[reviewer]
temperature = 0.2

[batching]
enabled = true
max_batch_size = 5
timeout_seconds = 300
"""
        proj_id = project_name or project_dir.name
        config_path.write_text(
            default_config.format(
                project_id=proj_id.lower().replace(" ", "-"),
                project_name=proj_id,
            )
        )

    # Copy spec if provided
    if spec:
        spec_path = Path(spec)
        dest_path = quacking_dir / "specs" / "canonical.md"
        dest_path.write_text(spec_path.read_text())
        console.print(f"[green]✓[/green] Copied specification to {dest_path}")

    console.print(f"[green]✓[/green] Initialized Quacking project in {project_dir}")
    console.print("\nNext steps:")
    console.print("  1. Set ANTHROPIC_API_KEY environment variable")
    if not spec:
        console.print("  2. Add your canonical specification to .quacking/specs/canonical.md")
        console.print("  3. Run 'quacking run' to start the build process")
    else:
        console.print("  2. Run 'quacking run' to start the build process")


# ============================================================================
# run command
# ============================================================================


@main.command()
@click.option("--spec", "-s", type=click.Path(exists=True), help="Path to canonical specification")
@click.option("--resume", "-r", is_flag=True, help="Resume from last checkpoint")
@click.option("--dry-run", is_flag=True, help="Plan only, don't execute")
@click.option(
    "--cc-builder/--no-cc-builder",
    default=None,
    help="Use Claude Agent SDK builder (opt-in)",
)
@click.option(
    "--cc-sdk-transport/--no-cc-sdk-transport",
    default=None,
    help="Route all agent API calls through CC SDK (free with Max subscription)",
)
@click.pass_context
def run(ctx: click.Context, spec: str | None, resume: bool, dry_run: bool, cc_builder: bool | None, cc_sdk_transport: bool | None) -> None:
    """
    Run the VDD orchestration process.

    Starts or resumes the build process, coordinating all agents
    to implement the specification.
    """
    config_path = ctx.obj.get("config_path")

    # Load configuration
    try:
        config = load_config(config_path)
    except Exception as e:
        console.print(f"[red]Error loading config:[/red] {e}")
        console.print("Run 'quacking init' to create a new project")
        sys.exit(1)

    # Apply CLI overrides
    if cc_builder is not None:
        config.cc_builder.enabled = cc_builder
    if cc_sdk_transport is not None:
        config.cc_sdk_transport = cc_sdk_transport

    # Anthropic credentials are only required for the legacy direct runtime.
    if config.runtime.provider == "anthropic" and not config.anthropic_api_key:
        console.print("[red]Error:[/red] ANTHROPIC_API_KEY not set")
        console.print("Set the environment variable or add it to your config")
        sys.exit(1)

    # Load canonical spec
    if spec:
        canonical_spec = Path(spec).read_text()
    else:
        default_spec_path = config.orchestrator_repo / "specs" / "canonical.md"
        if not default_spec_path.exists():
            console.print("[red]Error:[/red] No specification found")
            console.print("Provide a spec with --spec or add one to .quacking/specs/canonical.md")
            sys.exit(1)
        canonical_spec = default_spec_path.read_text()

    if dry_run:
        console.print("[yellow]Dry run mode:[/yellow] Planning only")

    # Create orchestrator
    orchestrator = VDDOrchestrator(
        config=config,
        on_escalation=_handle_escalation,
        on_step_complete=_handle_step_complete,
    )

    console.print(
        Panel(
            f"[bold]Quacking VDD Orchestrator[/bold]\n"
            f"Project: {config.project_id}\n"
            f"Models: Planning={config.models.planning}, Builder={config.models.builder}",
            title="Starting",
        )
    )

    # Run orchestration
    try:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            console=console,
        ) as progress:
            task = progress.add_task("Running orchestration...", total=None)

            result = asyncio.run(orchestrator.run_project(canonical_spec))

            progress.update(task, description="Complete!")

        # Show results
        _display_results(result)

    except OrchestratorError as e:
        console.print(f"[red]Orchestration failed:[/red] {e}")
        sys.exit(1)
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted.[/yellow] Progress has been saved.")
        sys.exit(130)


def _handle_escalation(escalation: Escalation) -> None:
    """Handle escalation callback."""
    console.print(f"\n[yellow]⚠ Escalation:[/yellow] {escalation.question}")
    console.print(f"  Type: {escalation.type.value}, Urgency: {escalation.urgency.value}")
    console.print("  Run 'quacking escalations' to resolve")


def _handle_step_complete(step_id: str, verdict: str) -> None:
    """Handle step completion callback."""
    icon = "✓" if verdict == "pass" else "✗"
    color = "green" if verdict == "pass" else "red"
    console.print(f"[{color}]{icon}[/{color}] Step {step_id}: {verdict}")


def _display_results(result: ProjectResult) -> None:
    """Display orchestration results."""
    console.print("\n")

    # Status panel
    status_color = "green" if result.status == "complete" else "red"
    console.print(
        Panel(
            f"[bold {status_color}]{result.status.upper()}[/bold {status_color}]",
            title="Build Status",
        )
    )

    # Metrics table
    metrics = result.metrics
    table = Table(title="Metrics")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", justify="right")

    table.add_row("Total Steps", str(metrics.total_steps))
    table.add_row("Completed Steps", str(metrics.completed_steps))
    table.add_row("Total Findings", str(metrics.total_findings))
    table.add_row("Total Tokens", f"{metrics.total_tokens:,}")

    if metrics.started_at and metrics.completed_at:
        duration = (metrics.completed_at - metrics.started_at).total_seconds()
        table.add_row("Duration", f"{duration:.1f}s")

    console.print(table)

    # Findings summary
    if result.findings:
        findings_table = Table(title=f"Findings ({len(result.findings)})")
        findings_table.add_column("ID")
        findings_table.add_column("Category")
        findings_table.add_column("Severity")
        findings_table.add_column("Description")

        for f in result.findings[:10]:
            findings_table.add_row(
                f.id,
                f.category.value,
                f.severity.value,
                f.description[:50] + "..." if len(f.description) > 50 else f.description,
            )

        if len(result.findings) > 10:
            findings_table.add_row("...", "...", "...", f"({len(result.findings) - 10} more)")

        console.print(findings_table)


# ============================================================================
# status command
# ============================================================================


@main.command()
@click.option("--json", "as_json", is_flag=True, help="Output as JSON")
@click.pass_context
def status(ctx: click.Context, as_json: bool) -> None:
    """
    Show current orchestration status.

    Displays the current phase, progress, and any pending escalations.
    """
    config_path = ctx.obj.get("config_path")

    try:
        config = load_config(config_path)
    except Exception:
        console.print("[red]No Quacking project found.[/red] Run 'quacking init' first.")
        sys.exit(1)

    # Load state from disk
    state_file = config.orchestrator_repo / "projects" / config.project_id / "state.json"

    if not state_file.exists():
        if as_json:
            print(json.dumps({"status": "not_started"}))
        else:
            console.print("[yellow]No active orchestration.[/yellow]")
            console.print("Run 'quacking run' to start the build process.")
        return

    state = json.loads(state_file.read_text())

    if as_json:
        print(json.dumps(state, indent=2, default=str))
        return

    # Display status
    phase = state.get("phase", "unknown")
    phase_colors = {
        "idle": "dim",
        "planning": "blue",
        "building": "cyan",
        "reviewing": "yellow",
        "paused": "orange3",
        "complete": "green",
        "failed": "red",
    }

    console.print(
        Panel(
            f"[bold {phase_colors.get(phase, 'white')}]{phase.upper()}[/bold {phase_colors.get(phase, 'white')}]",
            title="Current Phase",
        )
    )

    # Progress
    completed = state.get("steps_completed", 0)
    total = state.get("steps_total", 0)

    if total > 0:
        pct = (completed / total) * 100
        console.print(f"Progress: {completed}/{total} steps ({pct:.0f}%)")

    # Current step
    if current := state.get("current_step"):
        console.print(f"Current step: {current}")

    # Escalations
    if pending := state.get("pending_escalations", 0):
        console.print(f"[yellow]Pending escalations: {pending}[/yellow]")
        console.print("Run 'quacking escalations' to view and resolve")


# ============================================================================
# pause/resume commands
# ============================================================================


@main.command()
@click.pass_context
def pause(ctx: click.Context) -> None:
    """
    Pause the orchestration process.

    Pauses after the current step completes. Use 'quacking resume' to continue.
    """
    config_path = ctx.obj.get("config_path")

    try:
        config = load_config(config_path)
    except Exception:
        console.print("[red]No Quacking project found.[/red]")
        sys.exit(1)

    # Write pause signal
    signal_file = config.orchestrator_repo / "projects" / config.project_id / "pause_signal"
    signal_file.parent.mkdir(parents=True, exist_ok=True)
    signal_file.write_text(datetime.now().isoformat())

    console.print("[yellow]Pause requested.[/yellow] Orchestrator will pause after current step.")


@main.command()
@click.option("--recover", "-r", is_flag=True, help="Recover from WAL (crash recovery)")
@click.pass_context
def resume(ctx: click.Context, recover: bool) -> None:
    """
    Resume a paused or crashed orchestration.

    Without --recover: Continues from a paused state.
    With --recover: Attempts to recover from a crash using the WAL.
    """
    from quacking.core.persistence import PersistentOrchestrator

    config_path = ctx.obj.get("config_path")

    try:
        config = load_config(config_path)
    except Exception:
        console.print("[red]No Quacking project found.[/red]")
        sys.exit(1)

    if recover:
        # WAL-based crash recovery
        quacking_dir = Path.cwd() / ".quacking"
        if not quacking_dir.exists():
            quacking_dir = config.project_repo / config.project_id / ".quacking"

        if not quacking_dir.exists():
            console.print("[yellow]No .quacking directory found.[/yellow]")
            sys.exit(1)

        persistence = PersistentOrchestrator(quacking_dir)

        if not persistence.should_recover():
            console.print("[green]No pending operations to recover.[/green]")
            console.print("All previous operations completed successfully.")
            return

        pending = persistence.get_recovery_operations()
        console.print(f"[yellow]Found {len(pending)} pending operation(s) to recover:[/yellow]\n")

        table = Table(show_header=True, header_style="bold")
        table.add_column("ID", style="cyan")
        table.add_column("Operation")
        table.add_column("Timestamp")
        table.add_column("Details")

        for entry in pending:
            details = ""
            if entry.data.get("step_id"):
                details = f"step={entry.data['step_id']}"
            if entry.agent_state:
                details += " (has agent state)"

            table.add_row(
                entry.id,
                entry.operation,
                entry.timestamp[:19],
                details,
            )

        console.print(table)

        console.print("\n[bold]Recovery options:[/bold]")
        console.print(
            "  1. Run 'quacking daemon' to restart - pending operations will be re-executed"
        )
        console.print("  2. Run 'quacking wal compact' to clear old entries and start fresh")

        # Check if there's a build plan to resume from
        build_plan_path = quacking_dir / "build_plan.json"
        if build_plan_path.exists():
            console.print(
                "\n[green]Build plan found.[/green] You can resume with 'quacking daemon'"
            )
        else:
            console.print(
                "\n[yellow]No build plan found.[/yellow] You may need to start fresh with 'quacking run'"
            )

    else:
        # Standard pause/resume
        signal_file = config.orchestrator_repo / "projects" / config.project_id / "pause_signal"

        if signal_file.exists():
            signal_file.unlink()
            console.print("[green]Resume signal sent.[/green] Orchestrator will continue.")
        else:
            console.print("[yellow]Orchestration is not paused.[/yellow]")
            console.print("\n[dim]Hint: Use --recover to check for crashed operations[/dim]")


# ============================================================================
# escalations command
# ============================================================================


@main.command()
@click.option("--resolve", "-r", type=str, help="Resolve escalation by ID")
@click.option("--decision", "-d", type=int, help="Decision option index (0-based)")
@click.option("--rationale", type=str, help="Rationale for decision")
@click.pass_context
def escalations(
    ctx: click.Context,
    resolve: str | None,
    decision: int | None,
    rationale: str | None,
) -> None:
    """
    View and resolve escalations.

    Escalations are decisions that require human input before
    the build can continue.
    """
    config_path = ctx.obj.get("config_path")

    try:
        config = load_config(config_path)
    except Exception:
        console.print("[red]No Quacking project found.[/red]")
        sys.exit(1)

    handler = EscalationHandler(
        config.orchestrator_repo / "escalations"
    )

    # Resolve mode
    if resolve:
        if decision is None:
            console.print("[red]Error:[/red] --decision is required with --resolve")
            sys.exit(1)

        esc = handler.get_escalation(resolve)
        if not esc:
            console.print(f"[red]Escalation not found:[/red] {resolve}")
            sys.exit(1)

        if decision < 0 or decision >= len(esc.options):
            console.print(f"[red]Invalid decision.[/red] Options: 0-{len(esc.options) - 1}")
            sys.exit(1)

        selected = esc.options[decision]
        # Write a response file that the running orchestrator can poll for
        import json as _json

        response_file = handler.escalation_dir / f"{resolve}.response.json"
        response_data = {"decision": selected.id}
        if rationale:
            response_data["rationale"] = rationale
        response_file.write_text(_json.dumps(response_data))
        console.print(f"[green]✓[/green] Resolved {resolve} with: {selected.label}")
        return

    # List mode
    pending = handler.get_pending_escalations()

    if not pending:
        console.print("[green]No pending escalations.[/green]")
        return

    for esc in pending:
        urgency_colors = {
            "high": "red",
            "medium": "yellow",
            "low": "dim",
        }
        urgency_color = urgency_colors.get(esc.urgency.value, "white")

        console.print(
            Panel(
                f"[bold]{esc.question}[/bold]\n\n"
                f"Type: {esc.type.value}\n"
                f"Step: {esc.step_id}\n"
                f"Context: {esc.context[:200]}..."
                if len(esc.context) > 200
                else esc.context,
                title=f"[{urgency_color}]{esc.id}[/{urgency_color}] ({esc.urgency.value} urgency)",
            )
        )

        console.print("Options:")
        for i, opt in enumerate(esc.options):
            console.print(f"  [{i}] {opt.label}: {opt.description}")

        console.print(f"\nResolve with: quacking escalations --resolve {esc.id} --decision <N>")
        console.print()


# ============================================================================
# wal command group
# ============================================================================


@main.group()
def wal() -> None:
    """
    Manage the Write-Ahead Log (WAL) for crash recovery.

    The WAL tracks in-progress operations so they can be recovered
    if the orchestrator crashes.
    """
    pass


@wal.command("list")
@click.option("--limit", "-n", type=int, default=20, help="Maximum entries to show")
@click.option("--pending", "-p", is_flag=True, help="Show only pending (incomplete) operations")
@click.pass_context
def wal_list(ctx: click.Context, limit: int, pending: bool) -> None:
    """
    List recent WAL entries.

    Shows operations that have been logged to the WAL, including
    pending operations that may need recovery.
    """
    from quacking.core.persistence import WriteAheadLog

    config_path = ctx.obj.get("config_path")

    try:
        config = load_config(config_path)
    except Exception:
        console.print("[red]No Quacking project found.[/red]")
        sys.exit(1)

    # Find the .quacking directory (could be in project repo)
    quacking_dir = Path.cwd() / ".quacking"
    if not quacking_dir.exists():
        quacking_dir = config.project_repo / config.project_id / ".quacking"

    if not quacking_dir.exists():
        console.print("[yellow]No .quacking directory found.[/yellow]")
        sys.exit(1)

    wal_path = quacking_dir / "wal.jsonl"
    if not wal_path.exists():
        console.print("[yellow]No WAL file found.[/yellow] No operations have been logged yet.")
        return

    wal = WriteAheadLog(wal_path)

    if pending:
        entries = wal.get_pending_operations()
        if not entries:
            console.print(
                "[green]No pending operations.[/green] All operations completed successfully."
            )
            return
        console.print(
            f"[yellow]Found {len(entries)} pending operation(s) that may need recovery:[/yellow]\n"
        )
    else:
        entries = wal.list_entries(limit=limit)
        if not entries:
            console.print("[yellow]No WAL entries found.[/yellow]")
            return
        console.print("[bold]Recent WAL entries (newest first):[/bold]\n")

    table = Table(show_header=True, header_style="bold")
    table.add_column("ID", style="cyan")
    table.add_column("Operation")
    table.add_column("Status")
    table.add_column("Timestamp")
    table.add_column("Details")

    for entry in entries:
        status_color = {
            "pending": "yellow",
            "complete": "green",
            "failed": "red",
        }.get(entry.status, "white")

        # Extract key details
        details = ""
        if entry.data.get("step_id"):
            details = f"step={entry.data['step_id']}"
        elif entry.data.get("escalation_id"):
            details = f"escalation={entry.data['escalation_id']}"
        if entry.result and entry.result.get("error"):
            details += f" error={entry.result['error'][:30]}..."

        table.add_row(
            entry.id,
            entry.operation,
            f"[{status_color}]{entry.status}[/{status_color}]",
            entry.timestamp[:19],  # Trim microseconds
            details,
        )

    console.print(table)

    if pending:
        console.print("\n[dim]To recover, run: quacking resume --recover[/dim]")


# ============================================================================
# formula command group
# ============================================================================


@main.group()
def formula() -> None:
    """
    Manage formulas (reusable workflow templates).

    Formulas provide pre-built patterns for VDD scenarios:
    - CI configurations (Python, Node.js, Rust)
    - Spec templates (REST API, authentication)
    - Verification workflows (security review, performance audit)
    """
    pass


@formula.command("list")
@click.option("--json", "as_json", is_flag=True, help="Output as JSON")
@click.pass_context
def formula_list(ctx: click.Context, as_json: bool) -> None:
    """
    List available formulas.

    Shows formulas from project, user, and builtin sources.
    Project formulas override user formulas, which override builtins.
    """
    config_path = ctx.obj.get("config_path")

    # Try to load config for project-level formulas
    quacking_dir = Path.cwd() / ".quacking"
    if config_path and config_path.exists():
        try:
            config = load_config(config_path)
            quacking_dir = config.orchestrator_repo
        except Exception:
            pass

    manager = FormulaManager(quacking_dir)
    formulas = manager.list_formulas()

    if as_json:
        print(json.dumps(formulas, indent=2))
        return

    if not formulas:
        console.print("[yellow]No formulas found.[/yellow]")
        console.print("\nBuiltin formulas should be available. Check your installation.")
        return

    table = Table(title="Available Formulas")
    table.add_column("Name", style="cyan")
    table.add_column("Description")
    table.add_column("Source", style="dim")

    source_styles = {
        "project": "green",
        "user": "yellow",
        "builtin": "dim",
    }

    for f in formulas:
        source = f.get("source", "unknown")
        style = source_styles.get(source, "white")
        table.add_row(
            f.get("name", ""),
            f.get("description", "")[:60] + ("..." if len(f.get("description", "")) > 60 else ""),
            f"[{style}]{source}[/{style}]",
        )

    console.print(table)
    console.print("\n[dim]Use 'quacking formula show <name>' for details[/dim]")


@formula.command("show")
@click.argument("name")
@click.option("--json", "as_json", is_flag=True, help="Output as JSON")
@click.pass_context
def formula_show(ctx: click.Context, name: str, as_json: bool) -> None:
    """
    Show details of a formula.

    Displays steps, variables, CI hooks, and other configuration.
    """
    config_path = ctx.obj.get("config_path")

    quacking_dir = Path.cwd() / ".quacking"
    if config_path and config_path.exists():
        try:
            config = load_config(config_path)
            quacking_dir = config.orchestrator_repo
        except Exception:
            pass

    manager = FormulaManager(quacking_dir)

    try:
        f = manager.get_formula(name)
    except FormulaError as e:
        console.print(f"[red]Error:[/red] {e}")
        console.print("\nUse 'quacking formula list' to see available formulas.")
        sys.exit(1)

    if as_json:
        data = {
            "name": f.name,
            "description": f.description,
            "version": f.version,
            "variables": {
                name: {
                    "description": v.description,
                    "required": v.required,
                    "default": v.default,
                }
                for name, v in f.variables.items()
            },
            "steps": [
                {
                    "id": s.id,
                    "title": s.title,
                    "description": s.description,
                    "needs": s.needs,
                    "review_focus": s.review_focus,
                }
                for s in f.steps
            ],
            "ci_hooks": [
                {"name": h.name, "command": h.command, "blocking": h.blocking} for h in f.ci_hooks
            ],
            "ci_runners": [
                {"name": r.name, "command": r.command, "blocking": r.blocking} for r in f.ci_runners
            ],
            "traps": [{"id": t.id, "description": t.description} for t in f.traps],
        }
        print(json.dumps(data, indent=2))
        return

    # Header
    console.print(
        Panel(
            f"[bold]{f.name}[/bold] (v{f.version})\n\n{f.description}",
            title="Formula",
        )
    )

    # Variables
    if f.variables:
        var_table = Table(title="Variables")
        var_table.add_column("Name", style="cyan")
        var_table.add_column("Description")
        var_table.add_column("Required")
        var_table.add_column("Default", style="dim")

        for var_name, var in f.variables.items():
            var_table.add_row(
                f"{{{{{var_name}}}}}",
                var.description,
                "[red]yes[/red]" if var.required else "no",
                var.default or "-",
            )
        console.print(var_table)

    # Steps
    if f.steps:
        step_tree = Tree("[bold]Workflow Steps[/bold]")
        for step in f.steps:
            step_label = f"[cyan]{step.id}[/cyan]: {step.title}"
            if step.needs:
                step_label += f" [dim](needs: {', '.join(step.needs)})[/dim]"
            step_node = step_tree.add(step_label)
            if step.description:
                step_node.add(
                    f"[dim]{step.description[:80]}...[/dim]"
                    if len(step.description) > 80
                    else f"[dim]{step.description}[/dim]"
                )
            if step.review_focus:
                step_node.add(f"[yellow]Review focus: {step.review_focus}[/yellow]")
        console.print(step_tree)

    # CI Hooks
    if f.ci_hooks:
        hook_table = Table(title="Pre-commit Hooks")
        hook_table.add_column("Name", style="cyan")
        hook_table.add_column("Command")
        hook_table.add_column("Blocking")

        for hook in f.ci_hooks:
            hook_table.add_row(
                hook.name,
                hook.command,
                "[red]yes[/red]" if hook.blocking else "no",
            )
        console.print(hook_table)

    # CI Runners
    if f.ci_runners:
        runner_table = Table(title="Post-commit Runners")
        runner_table.add_column("Name", style="cyan")
        runner_table.add_column("Command")
        runner_table.add_column("Blocking")
        runner_table.add_column("Coverage")

        for runner in f.ci_runners:
            runner_table.add_row(
                runner.name,
                runner.command,
                "[red]yes[/red]" if runner.blocking else "no",
                "[green]yes[/green]" if runner.produces_coverage else "no",
            )
        console.print(runner_table)

    # Traps
    if f.traps:
        console.print(
            f"\n[yellow]Traps ({len(f.traps)}):[/yellow] Hidden requirements for review verification"
        )
        for trap in f.traps[:3]:
            console.print(f"  - {trap.id}: {trap.description[:60]}...")
        if len(f.traps) > 3:
            console.print(f"  [dim]...and {len(f.traps) - 3} more[/dim]")

    # Spec template preview
    if f.spec_template:
        console.print(f"\n[bold]Spec Template:[/bold] {len(f.spec_template)} chars")
        console.print("[dim]Use 'quacking formula cook' to render with variables[/dim]")


@formula.command("cook")
@click.argument("name")
@click.option("--var", "-v", multiple=True, help="Variable in key=value format")
@click.option("--output", "-o", type=click.Path(), help="Write rendered spec to file")
@click.pass_context
def formula_cook(ctx: click.Context, name: str, var: tuple[str, ...], output: str | None) -> None:
    """
    Render a formula with variable substitution.

    Variables are provided as key=value pairs:

        quacking formula cook rest-api -v resource=users -v plural=users
    """
    config_path = ctx.obj.get("config_path")

    quacking_dir = Path.cwd() / ".quacking"
    if config_path and config_path.exists():
        try:
            config = load_config(config_path)
            quacking_dir = config.orchestrator_repo
        except Exception:
            pass

    manager = FormulaManager(quacking_dir)

    # Parse variables
    variables = {}
    for v in var:
        if "=" not in v:
            console.print(f"[red]Error:[/red] Invalid variable format: {v}")
            console.print("Use: --var key=value")
            sys.exit(1)
        key, value = v.split("=", 1)
        variables[key] = value

    try:
        rendered = manager.cook(name, variables)
    except FormulaError as e:
        console.print(f"[red]Error:[/red] {e}")
        sys.exit(1)

    # Output spec template if available
    if rendered.spec_template:
        if output:
            Path(output).write_text(rendered.spec_template)
            console.print(f"[green]✓[/green] Wrote rendered spec to {output}")
        else:
            console.print(Panel(rendered.spec_template, title="Rendered Spec Template"))

    # Show rendered steps
    if rendered.steps:
        console.print("\n[bold]Rendered Steps:[/bold]")
        for step in rendered.steps:
            console.print(f"  [cyan]{step.id}[/cyan]: {step.title}")
            if step.description:
                console.print(f"    {step.description[:100]}...")

    # Show CI commands (rendered)
    if rendered.ci_hooks or rendered.ci_runners:
        console.print("\n[bold]Rendered CI Commands:[/bold]")
        for hook in rendered.ci_hooks:
            console.print(f"  [yellow]pre-commit:[/yellow] {hook.command}")
        for runner in rendered.ci_runners:
            console.print(f"  [green]post-commit:[/green] {runner.command}")


@formula.command("apply")
@click.argument("name")
@click.option("--var", "-v", multiple=True, help="Variable in key=value format")
@click.option("--spec-output", "-s", type=click.Path(), help="Write rendered spec to file")
@click.pass_context
def formula_apply(
    ctx: click.Context, name: str, var: tuple[str, ...], spec_output: str | None
) -> None:
    """
    Apply a formula's CI configuration to the current project.

    This adds the formula's pre-commit hooks and post-commit runners
    to your project's .quacking/config.toml.

        quacking formula apply python-ci -v src_dir=myapp/ -v min_coverage=90
    """
    config_path = ctx.obj.get("config_path")

    try:
        config = load_config(config_path)
    except Exception:
        console.print("[red]No Quacking project found.[/red] Run 'quacking init' first.")
        sys.exit(1)

    manager = FormulaManager(config.orchestrator_repo)

    # Parse variables
    variables = {}
    for v in var:
        if "=" not in v:
            console.print(f"[red]Error:[/red] Invalid variable format: {v}")
            console.print("Use: --var key=value")
            sys.exit(1)
        key, value = v.split("=", 1)
        variables[key] = value

    try:
        rendered = manager.cook(name, variables)
    except FormulaError as e:
        console.print(f"[red]Error:[/red] {e}")
        sys.exit(1)

    # Apply CI config
    config = manager.apply_ci_config(rendered, config)

    # Save updated config
    import toml

    config_data = {
        "project": {
            "id": config.project_id,
            "name": config.project_name or config.project_id,
        },
        "paths": {
            "orchestrator_repo": str(config.orchestrator_repo),
            "project_repo": str(config.project_repo),
        },
        "ci": {
            "pre_commit_hooks": [
                {
                    "name": h.name,
                    "command": h.command,
                    "blocking": h.blocking,
                    "timeout_seconds": h.timeout_seconds,
                }
                for h in config.ci.pre_commit_hooks
            ],
            "post_commit_runners": [
                {
                    "name": r.name,
                    "command": r.command,
                    "blocking": r.blocking,
                    "timeout_seconds": r.timeout_seconds,
                    "produces_coverage": r.produces_coverage,
                }
                for r in config.ci.post_commit_runners
            ],
        },
    }

    config_path.write_text(toml.dumps(config_data))
    console.print(f"[green]✓[/green] Applied {name} formula to {config_path}")

    # Show what was added
    console.print("\n[bold]Added CI configuration:[/bold]")
    for hook in rendered.ci_hooks:
        console.print(f"  [yellow]pre-commit:[/yellow] {hook.name}")
    for runner in rendered.ci_runners:
        console.print(f"  [green]post-commit:[/green] {runner.name}")

    # Optionally write spec template
    if spec_output and rendered.spec_template:
        Path(spec_output).write_text(rendered.spec_template)
        console.print(f"\n[green]✓[/green] Wrote rendered spec to {spec_output}")
    elif rendered.spec_template and not spec_output:
        console.print("\n[dim]Tip: Use --spec-output to save the rendered spec template[/dim]")


# ============================================================================
# approve command group - Token approval management
# ============================================================================


@main.group()
def approve() -> None:
    """
    Manage token approval requests.

    View pending approvals, approve/reject requests, configure approval settings,
    and view request history with token usage trends.
    """
    pass


@approve.command("list")
@click.option("--json", "as_json", is_flag=True, help="Output as JSON")
def approve_list(as_json: bool) -> None:
    """List pending approval requests."""
    from quacking.core.approval import get_approval_manager

    mgr = get_approval_manager()
    if not mgr:
        console.print("[yellow]Approval manager not initialized. Start the daemon first.[/yellow]")
        return

    pending = mgr.get_pending()

    if as_json:
        console.print(json.dumps([p.to_dict() for p in pending], indent=2))
        return

    if not pending:
        console.print("[dim]No pending approval requests.[/dim]")
        return

    table = Table(title="Pending Approval Requests")
    table.add_column("ID", style="cyan")
    table.add_column("Agent", style="magenta")
    table.add_column("Step", style="green")
    table.add_column("Est. Tokens", style="yellow", justify="right")
    table.add_column("Est. Cost", style="red", justify="right")
    table.add_column("Messages", justify="right")
    table.add_column("Created", style="dim")

    for p in pending:
        table.add_row(
            p.id,
            p.agent_type,
            p.step_id or "-",
            f"{p.token_estimate.input_tokens:,}",
            f"${p.token_estimate.estimated_cost:.4f}",
            str(p.messages_count),
            p.created_at.strftime("%H:%M:%S"),
        )

    console.print(table)


@approve.command("show")
@click.argument("request_id")
def approve_show(request_id: str) -> None:
    """Show details of a pending request."""
    from quacking.core.approval import get_approval_manager

    mgr = get_approval_manager()
    if not mgr:
        console.print("[yellow]Approval manager not initialized.[/yellow]")
        return

    pending = mgr.get_pending_by_id(request_id)
    if not pending:
        console.print(f"[red]Request not found: {request_id}[/red]")
        return

    console.print(Panel(f"[bold]Request {pending.id}[/bold]", style="cyan"))
    console.print(f"[bold]Agent:[/bold] {pending.agent_type}")
    console.print(f"[bold]Model:[/bold] {pending.model}")
    console.print(f"[bold]Step:[/bold] {pending.step_id or 'N/A'}")
    console.print(f"[bold]Phase:[/bold] {pending.phase or 'N/A'}")
    console.print(f"[bold]Messages in conversation:[/bold] {pending.messages_count}")
    console.print()
    console.print("[bold]Token Estimate:[/bold]")
    console.print(f"  Input tokens: {pending.token_estimate.input_tokens:,}")
    console.print(f"  Cached tokens: {pending.token_estimate.cached_tokens:,}")
    console.print(f"  Max output: {pending.token_estimate.estimated_output_tokens:,}")
    console.print(f"  Estimated cost: ${pending.token_estimate.estimated_cost:.4f}")
    console.print()
    console.print("[bold]System Prompt Preview:[/bold]")
    console.print(f"[dim]{pending.system_prompt_preview}[/dim]")
    console.print()
    console.print("[bold]User Message Preview:[/bold]")
    console.print(f"{pending.user_message_preview}")


@approve.command("yes")
@click.argument("request_id")
def approve_yes(request_id: str) -> None:
    """Approve a pending request."""
    from quacking.core.approval import get_approval_manager

    mgr = get_approval_manager()
    if not mgr:
        console.print("[yellow]Approval manager not initialized.[/yellow]")
        return

    if mgr.approve(request_id, resolved_by="cli"):
        console.print(f"[green]✓ Approved request {request_id}[/green]")
    else:
        console.print(f"[red]Request not found: {request_id}[/red]")


@approve.command("no")
@click.argument("request_id")
@click.option("--reason", "-r", default="Rejected via CLI", help="Rejection reason")
def approve_no(request_id: str, reason: str) -> None:
    """Reject a pending request."""
    from quacking.core.approval import get_approval_manager

    mgr = get_approval_manager()
    if not mgr:
        console.print("[yellow]Approval manager not initialized.[/yellow]")
        return

    if mgr.reject(request_id, reason=reason, resolved_by="cli"):
        console.print(f"[red]✗ Rejected request {request_id}[/red]")
    else:
        console.print(f"[red]Request not found: {request_id}[/red]")


@approve.command("history")
@click.option("--limit", "-n", default=20, help="Number of entries to show")
@click.option("--json", "as_json", is_flag=True, help="Output as JSON")
def approve_history(limit: int, as_json: bool) -> None:
    """Show request history with token usage."""
    from quacking.core.approval import get_approval_manager

    mgr = get_approval_manager()
    if not mgr:
        console.print("[yellow]Approval manager not initialized.[/yellow]")
        return

    history = mgr.get_history(limit)
    stats = mgr.get_stats()

    if as_json:
        console.print(
            json.dumps(
                {
                    "history": [e.to_dict() for e in history],
                    "stats": stats,
                },
                indent=2,
            )
        )
        return

    # Show stats summary
    console.print(Panel("[bold]Token Usage Summary[/bold]", style="cyan"))
    console.print(f"Total requests: {stats['total_requests']:,}")
    console.print(f"Total input tokens: {stats['total_input_tokens']:,}")
    console.print(f"Total output tokens: {stats['total_output_tokens']:,}")
    console.print(f"Total cost: ${stats['total_cost']:.4f}")
    console.print(f"Rejected requests: {stats['rejected_requests']}")
    console.print()

    if not history:
        console.print("[dim]No request history.[/dim]")
        return

    table = Table(title=f"Recent Requests (last {limit})")
    table.add_column("Time", style="dim")
    table.add_column("Agent", style="magenta")
    table.add_column("Step", style="green")
    table.add_column("Input", justify="right")
    table.add_column("Output", justify="right")
    table.add_column("Cache", justify="right", style="cyan")
    table.add_column("Cost", justify="right", style="yellow")
    table.add_column("Status")

    for e in history:
        cache_info = ""
        if e.cache_read_tokens > 0:
            cache_info = f"R:{e.cache_read_tokens:,}"
        if e.cache_write_tokens > 0:
            cache_info += (
                f" W:{e.cache_write_tokens:,}" if cache_info else f"W:{e.cache_write_tokens:,}"
            )

        status = "[green]✓[/green]" if e.success else "[red]✗[/red]"

        table.add_row(
            e.timestamp.strftime("%H:%M:%S"),
            e.agent_type,
            e.step_id or "-",
            f"{e.input_tokens:,}",
            f"{e.output_tokens:,}",
            cache_info or "-",
            f"${e.cost:.4f}",
            status,
        )

    console.print(table)


@approve.command("config")
@click.option("--mode", type=click.Choice(["never", "always", "threshold"]), help="Approval mode")
@click.option("--threshold", type=int, help="Token threshold for approval (threshold mode)")
def approve_config(mode: str | None, threshold: int | None) -> None:
    """View or configure approval settings."""
    from quacking.core.approval import ApprovalMode, get_approval_manager

    mgr = get_approval_manager()
    if not mgr:
        console.print("[yellow]Approval manager not initialized.[/yellow]")
        return

    # Update if options provided
    if mode:
        mgr.mode = ApprovalMode(mode)
        console.print(f"[green]✓ Set approval mode to: {mode}[/green]")

    if threshold is not None:
        mgr.token_threshold = threshold
        console.print(f"[green]✓ Set token threshold to: {threshold:,}[/green]")

    # Show current config
    console.print()
    console.print("[bold]Current Approval Configuration:[/bold]")
    console.print(f"  Mode: [cyan]{mgr.mode.value}[/cyan]")
    console.print(f"  Token threshold: [yellow]{mgr.token_threshold:,}[/yellow]")
    console.print()
    console.print("[dim]Modes:[/dim]")
    console.print("  never     - No approval required (fully automated)")
    console.print("  always    - Every request requires approval")
    console.print("  threshold - Require approval when tokens exceed threshold")


@approve.command("watch")
@click.option("--auto-approve", is_flag=True, help="Auto-approve requests under threshold")
def approve_watch(auto_approve: bool) -> None:
    """
    Watch for pending approvals interactively.

    Shows real-time approval requests and prompts for decisions.
    """
    import time

    from quacking.core.approval import get_approval_manager

    mgr = get_approval_manager()
    if not mgr:
        console.print("[yellow]Approval manager not initialized. Start the daemon first.[/yellow]")
        return

    console.print("[bold]Watching for approval requests...[/bold]")
    console.print("Press Ctrl+C to stop\n")

    try:
        while True:
            pending = mgr.get_pending()

            if pending:
                for p in pending:
                    console.print(f"\n[bold yellow]New approval request: {p.id}[/bold yellow]")
                    console.print(f"Agent: {p.agent_type} | Step: {p.step_id or 'N/A'}")
                    console.print(
                        f"Estimated tokens: {p.token_estimate.input_tokens:,} | Cost: ${p.token_estimate.estimated_cost:.4f}"
                    )
                    console.print(f"Messages: {p.messages_count}")
                    console.print(f"\n[dim]{p.user_message_preview[:200]}...[/dim]\n")

                    if auto_approve and p.token_estimate.input_tokens < mgr.token_threshold:
                        mgr.approve(p.id, resolved_by="cli-auto")
                        console.print("[green]✓ Auto-approved (under threshold)[/green]")
                    else:
                        # Interactive prompt
                        response = click.prompt(
                            "Approve? [y]es / [n]o / [s]how more",
                            type=click.Choice(["y", "n", "s"], case_sensitive=False),
                            default="y",
                        )

                        if response == "y":
                            mgr.approve(p.id, resolved_by="cli")
                            console.print("[green]✓ Approved[/green]")
                        elif response == "n":
                            reason = click.prompt("Rejection reason", default="Rejected via CLI")
                            mgr.reject(p.id, reason=reason, resolved_by="cli")
                            console.print("[red]✗ Rejected[/red]")
                        elif response == "s":
                            console.print(
                                f"\n[bold]Full message:[/bold]\n{p.full_user_message[:2000]}"
                            )
                            if len(p.full_user_message) > 2000:
                                console.print("[dim]... (truncated)[/dim]")
                            response2 = click.prompt(
                                "Approve?",
                                type=click.Choice(["y", "n"], case_sensitive=False),
                                default="y",
                            )
                            if response2 == "y":
                                mgr.approve(p.id, resolved_by="cli")
                                console.print("[green]✓ Approved[/green]")
                            else:
                                mgr.reject(p.id, reason="Rejected after review", resolved_by="cli")
                                console.print("[red]✗ Rejected[/red]")

            time.sleep(1)  # Poll every second

    except KeyboardInterrupt:
        console.print("\n[yellow]Stopped watching.[/yellow]")


# ============================================================================
# doctor command
# ============================================================================


@main.command()
@click.pass_context
def doctor(ctx: click.Context) -> None:
    """
    Check system prerequisites and configuration.

    Verifies that all required tools and configurations are in place.
    """
    checks = []

    # Check Python version
    py_version = sys.version_info
    py_ok = py_version >= (3, 11)
    checks.append(
        ("Python >= 3.11", py_ok, f"{py_version.major}.{py_version.minor}.{py_version.micro}")
    )

    # Check for git
    import shutil

    git_path = shutil.which("git")
    checks.append(("Git installed", git_path is not None, git_path or "not found"))

    # Check for API key
    from quacking.core.auth import get_api_key

    api_key = get_api_key()
    if api_key:
        checks.append(("Anthropic API key", True, f"Set (****{api_key[-4:]})"))
    else:
        checks.append(("Anthropic API key", False, "Not set. Export ANTHROPIC_API_KEY"))

    # Check for config file
    config_path = ctx.obj.get("config_path")
    config_exists = config_path.exists() if config_path else False
    checks.append(
        ("Config file exists", config_exists, str(config_path) if config_exists else "not found")
    )

    # Check .quacking directory
    quacking_dir = Path.cwd() / ".quacking"
    quacking_exists = quacking_dir.is_dir()
    checks.append(
        (
            ".quacking directory",
            quacking_exists,
            str(quacking_dir) if quacking_exists else "not found",
        )
    )

    # Check for pytest
    pytest_path = shutil.which("pytest")
    checks.append(("pytest installed", pytest_path is not None, pytest_path or "not found"))

    # Check for ruff (optional)
    ruff_path = shutil.which("ruff")
    checks.append(("ruff installed (optional)", ruff_path is not None, ruff_path or "not found"))

    # Display results
    table = Table(title="System Check")
    table.add_column("Check", style="cyan")
    table.add_column("Status")
    table.add_column("Details", style="dim")

    all_ok = True
    for name, ok, details in checks:
        status = "[green]✓[/green]" if ok else "[red]✗[/red]"
        if not ok and "optional" not in name.lower():
            all_ok = False
        table.add_row(name, status, details)

    console.print(table)

    if all_ok:
        console.print("\n[green]All checks passed![/green] Ready to run Quacking.")
    else:
        console.print("\n[yellow]Some checks failed.[/yellow] Fix the issues above before running.")
        sys.exit(1)


# ============================================================================
# daemon command
# ============================================================================


@main.command()
@click.option("--port", "-p", type=int, default=8765, help="WebSocket port")
@click.option("--host", type=str, default="localhost", help="Host to bind to")
@click.option("--auth-token", type=str, default=None, help="Auth token for client connections")
@click.pass_context
def daemon(ctx: click.Context, port: int, host: str, auth_token: str | None) -> None:
    """
    Run Quacking in daemon mode with WebSocket API.

    Provides a WebSocket interface for IDE integrations and
    real-time status monitoring.
    """
    config_path = ctx.obj.get("config_path")

    try:
        config = load_config(config_path)
    except Exception:
        console.print("[red]No Quacking project found.[/red] Run 'quacking init' first.")
        sys.exit(1)

    console.print(f"[bold]Starting Quacking daemon on ws://{host}:{port}[/bold]")
    console.print("Press Ctrl+C to stop")

    try:
        asyncio.run(_run_daemon(config, host, port, auth_token=auth_token))
    except KeyboardInterrupt:
        console.print("\n[yellow]Daemon stopped.[/yellow]")


async def _run_daemon(
    config: QuackingConfig, host: str, port: int, *, auth_token: str | None = None
) -> None:
    """Run the WebSocket daemon."""
    try:
        import websockets
    except ImportError:
        console.print("[red]Error:[/red] websockets package not installed")
        console.print("Install with: pip install websockets")
        sys.exit(1)

    from quacking.core.approval import (
        ApprovalManager,
        ApprovalMode,
        PendingRequest,
        set_approval_manager,
    )
    from quacking.core.orchestrator import VDDOrchestrator
    from quacking.core.persistence import PersistentOrchestrator

    clients: set[Any] = set()
    daemon_state: dict[str, Any] = {
        "orchestrator": None,
        "orchestrator_task": None,
        "auth_token": auth_token,
    }

    # Initialize daemon-level persistence for approvals
    # This uses the orchestrator_repo since approvals happen before project-specific orchestrator exists
    daemon_persistence = PersistentOrchestrator(config.orchestrator_repo)

    # Track WAL operation IDs for approvals (approval_id -> wal_op_id)
    approval_wal_ops: dict[str, str] = {}

    # Initialize approval manager
    history_file = config.orchestrator_repo / "approval_history.json"
    approval_manager = ApprovalManager(
        mode=ApprovalMode.ALWAYS,  # Require approval for all requests
        history_file=history_file,
    )
    set_approval_manager(approval_manager)

    def on_approval_needed(pending: PendingRequest) -> None:
        """Callback when a new approval is needed."""
        asyncio.create_task(
            broadcast(
                {
                    "type": "event",
                    "event": "approval.needed",
                    "data": pending.to_dict(),
                }
            )
        )

    def on_approval_persisted(pending: PendingRequest) -> None:
        """Callback to persist approval to WAL for crash recovery."""
        approval_data = pending.to_dict()
        # Also include full_user_message for proper restoration
        approval_data["full_user_message"] = pending.full_user_message
        wal_op_id = daemon_persistence.begin_approval(approval_data)
        approval_wal_ops[pending.id] = wal_op_id
        console.print(f"[dim]Approval {pending.id} persisted to WAL[/dim]")

    # Set the callbacks
    approval_manager.on_approval_needed = on_approval_needed
    approval_manager.on_approval_persisted = on_approval_persisted

    # Restore any pending approvals from previous daemon session
    for approval_data in daemon_persistence.get_pending_approvals():
        approval_manager.restore_pending(approval_data)
        console.print(
            f"[yellow]Restored pending approval: {approval_data.get('id')} ({approval_data.get('agent_type')})[/yellow]"
        )

    async def broadcast(event: dict[str, Any]) -> None:
        """Broadcast event to all connected clients."""
        if clients:
            message = json.dumps(event)
            await asyncio.gather(*[c.send(message) for c in clients], return_exceptions=True)

    def on_escalation(escalation: Escalation) -> None:
        """Callback when escalation is created."""
        asyncio.create_task(
            broadcast(
                {
                    "type": "event",
                    "event": "escalation.new",
                    "data": {"id": escalation.id, "question": escalation.question},
                }
            )
        )

    def on_step_complete(step_id: str, commit_hash: str) -> None:
        """Callback when step completes."""
        asyncio.create_task(
            broadcast(
                {
                    "type": "event",
                    "event": "step.complete",
                    "data": {"step_id": step_id, "commit_hash": commit_hash},
                }
            )
        )

    def on_rate_limit(info: dict[str, Any]) -> None:
        """Callback when an agent hits a rate limit."""
        asyncio.create_task(
            broadcast(
                {
                    "type": "event",
                    "event": "rate_limit.hit",
                    "data": info,
                }
            )
        )

    async def run_orchestration(
        spec_content: str, project_name: str | None = None, project_folder: str | None = None
    ) -> None:
        """Run the orchestration process in background."""
        project_dir = config.orchestrator_repo / "projects" / config.project_id
        project_name = project_name or config.project_id
        canonical_spec_file = project_dir / "canonical_spec.md"
        console.print(f"[cyan]Starting orchestration for project {project_name}[/cyan]")

        try:
            # Anthropic credentials are only required for the legacy direct runtime.
            if config.runtime.provider == "anthropic" and not config.anthropic_api_key:
                raise ValueError(
                    "ANTHROPIC_API_KEY not set. Export the environment variable first."
                )

            # Override project_repo if custom folder specified
            if project_folder:
                config.project_repo = Path(project_folder)
                console.print(f"[cyan]Using custom project folder: {project_folder}[/cyan]")

            console.print("[cyan]Creating orchestrator...[/cyan]")
            console.print(f"[dim]  Project repo: {config.project_repo / project_name}[/dim]")
            console.print(f"[dim]  Orchestrator repo: {config.orchestrator_repo}[/dim]")

            # Create orchestrator with project name for tracking
            orchestrator = VDDOrchestrator(
                config=config,
                project_name=project_name,
                on_escalation=on_escalation,
                on_step_complete=on_step_complete,
            )
            orchestrator.on_rate_limit = on_rate_limit
            daemon_state["orchestrator"] = orchestrator
            # Update project_folder to actual project path (for transcript lookup)
            daemon_state["project_folder"] = str(orchestrator.proj_repo)

            console.print(f"[green]  Git repo initialized at: {orchestrator.proj_repo}[/green]")

            # Update state file with full persistence info
            state_file = project_dir / "state.json"
            state_file.write_text(
                json.dumps(
                    {
                        "phase": "planning",
                        "project_id": config.project_id,
                        "project_name": project_name,
                        "started_at": datetime.now().isoformat(),
                        "steps_completed": 0,
                        "steps_total": 0,
                        "project_repo": str(orchestrator.proj_repo),
                        "orchestrator_repo": str(orchestrator.orch_repo),
                        "spec_file": str(canonical_spec_file),
                    }
                )
            )

            await broadcast({"type": "event", "event": "orchestration.started"})

            console.print("[cyan]Running Planning Agent...[/cyan]")

            # Run the project with progress logging
            result = await orchestrator.run_project(
                spec_content, on_progress=lambda msg: console.print(f"[dim]{msg}[/dim]")
            )

            # Update final state with full persistence info
            state_file.write_text(
                json.dumps(
                    {
                        "phase": result.status,
                        "project_id": config.project_id,
                        "project_name": project_name,
                        "completed_at": datetime.now().isoformat(),
                        "steps_completed": orchestrator.metrics.completed_steps,
                        "steps_total": orchestrator.metrics.total_steps,
                        "project_repo": str(orchestrator.proj_repo),
                        "orchestrator_repo": str(orchestrator.orch_repo),
                    }
                )
            )

            await broadcast(
                {"type": "event", "event": "orchestration.complete", "status": result.status}
            )

        except Exception as e:
            import traceback

            console.print(f"[red]Orchestration error:[/red] {e}")
            console.print(f"[red]{traceback.format_exc()}[/red]")
            state_file = project_dir / "state.json"
            state_file.write_text(
                json.dumps(
                    {
                        "phase": "failed",
                        "error": str(e),
                    }
                )
            )
            await broadcast({"type": "event", "event": "orchestration.failed", "error": str(e)})

        finally:
            daemon_state["orchestrator"] = None
            daemon_state["orchestrator_task"] = None

    async def handler(websocket: Any) -> None:
        # Validate auth token if configured
        if auth_token:
            auth_header = websocket.request.headers.get("Authorization", "")
            expected = f"Bearer {auth_token}"
            if auth_header != expected:
                await websocket.close(4001, "Unauthorized")
                return

        clients.add(websocket)
        try:
            async for message in websocket:
                data = json.loads(message)
                response = await _handle_daemon_message(
                    data,
                    config,
                    daemon_state,
                    run_orchestration,
                    on_escalation,
                    on_step_complete,
                    broadcast,
                    daemon_persistence,
                    approval_wal_ops,
                    on_rate_limit,
                )
                # Echo back request_id for client correlation
                if "request_id" in data:
                    response["request_id"] = data["request_id"]
                await websocket.send(json.dumps(response))
        finally:
            clients.discard(websocket)

    async with websockets.serve(handler, host, port):
        console.print(f"[green]Daemon running on ws://{host}:{port}[/green]")
        await asyncio.Future()  # Run forever


async def _handle_daemon_message(
    data: dict[str, Any],
    config: QuackingConfig,
    daemon_state: dict[str, Any],
    run_orchestration: Any,
    on_escalation: Any,
    on_step_complete: Any,
    broadcast: Any,
    daemon_persistence: Any | None = None,
    approval_wal_ops: dict[str, str] | None = None,
    on_rate_limit: Any = None,
) -> dict[str, Any]:
    """Handle a daemon WebSocket message."""
    action = data.get("action")
    project_dir = config.orchestrator_repo / "projects" / config.project_id
    orchestrator = daemon_state.get("orchestrator")

    def get_github_url_for_project(folder: str | None) -> str | None:
        """Get the GitHub URL for a project folder."""
        if not folder:
            return None
        try:
            git_mgr = GitManager(Path(folder))
            return git_mgr.get_github_url()
        except Exception:
            return None

    if action == "status":
        # If orchestrator is running, get live status
        if orchestrator:
            state = orchestrator.get_state()
            proj_folder = str(orchestrator.proj_repo)
            return {
                "type": "status",
                "data": {
                    "phase": state.phase,
                    "current_step": state.current_step,
                    "steps_completed": state.steps_completed,
                    "steps_total": state.steps_total,
                    "pending_escalations": state.pending_escalations,
                    "builder_busy": state.builder_busy,
                    "project_name": daemon_state.get("project_name", config.project_id),
                    "project_folder": proj_folder,
                    "github_url": get_github_url_for_project(proj_folder),
                },
            }

        # Determine which directory to look for state files
        # Prefer loaded project's .quacking/ directory if a project is loaded
        loaded_project_folder = daemon_state.get("project_folder")
        if loaded_project_folder:
            state_dir = Path(loaded_project_folder) / ".quacking"
        else:
            state_dir = project_dir

        # Try to read from state file (persisted state)
        state_file = state_dir / "state.json"
        if state_file.exists():
            state_data = json.loads(state_file.read_text())
            # Ensure key fields are present for GUI
            state_data.setdefault("steps_completed", 0)
            state_data.setdefault("steps_total", 0)
            state_data.setdefault("pending_escalations", 0)
            state_data.setdefault("builder_busy", False)
            # Include project_folder from daemon_state if available
            if loaded_project_folder:
                state_data["project_folder"] = loaded_project_folder
                state_data["github_url"] = get_github_url_for_project(loaded_project_folder)
            return {"type": "status", "data": state_data}

        # If we have a loaded project with a build plan, construct status from that
        if loaded_project_folder:
            build_plan_file = state_dir / "build_plan.json"
            if build_plan_file.exists():
                try:
                    build_plan = json.loads(build_plan_file.read_text())
                    steps = build_plan.get("steps", [])
                    completed = sum(1 for s in steps if s.get("status") == "completed")
                    failed = sum(1 for s in steps if s.get("status") == "failed")
                    phase = (
                        "failed"
                        if failed > 0
                        else ("completed" if completed == len(steps) else "building")
                    )
                    return {
                        "type": "status",
                        "data": {
                            "phase": phase,
                            "steps_completed": completed,
                            "steps_total": len(steps),
                            "pending_escalations": 0,
                            "builder_busy": False,
                            "project_name": daemon_state.get("project_name"),
                            "project_folder": loaded_project_folder,
                            "github_url": get_github_url_for_project(loaded_project_folder),
                        },
                    }
                except Exception:
                    pass

        # Return basic status with project info from daemon_state if available
        status_data: dict[str, Any] = {"phase": "not_started"}
        if daemon_state.get("project_name"):
            status_data["project_name"] = daemon_state["project_name"]
        if loaded_project_folder:
            status_data["project_folder"] = loaded_project_folder
            status_data["github_url"] = get_github_url_for_project(loaded_project_folder)
        return {"type": "status", "data": status_data}

    elif action == "start":
        # Check if there's an ACTIVE orchestration task (not just stale state)
        task = daemon_state.get("orchestrator_task")
        if task and not task.done():
            return {"type": "error", "message": "Orchestration already running"}
        # Clear stale task reference if it's done
        if task and task.done():
            daemon_state["orchestrator_task"] = None
            daemon_state["orchestrator"] = None

        # Get spec content, project name, and folder
        spec_content = data.get("spec_content")
        spec_path = data.get("spec_path")
        project_name = data.get("project_name") or config.project_id
        project_folder = data.get("project_folder")

        try:
            project_dir.mkdir(parents=True, exist_ok=True)

            # Save or load spec
            canonical_spec_file = project_dir / "canonical_spec.md"
            if spec_content:
                canonical_spec_file.write_text(spec_content)
            elif spec_path:
                source = Path(spec_path)
                if source.exists():
                    spec_content = source.read_text()
                    canonical_spec_file.write_text(spec_content)
                else:
                    return {"type": "error", "message": f"Spec file not found: {spec_path}"}
            else:
                return {"type": "error", "message": "No spec_content or spec_path provided"}

            # Store project name and folder in daemon state
            daemon_state["project_name"] = project_name
            daemon_state["project_folder"] = project_folder

            # Start orchestration in background
            task = asyncio.create_task(
                run_orchestration(spec_content, project_name, project_folder)
            )
            daemon_state["orchestrator_task"] = task

            # Add callback to log any unhandled exceptions
            def task_done_callback(t: Any) -> None:
                if t.exception():
                    console.print(f"[red]Orchestration task failed:[/red] {t.exception()}")

            task.add_done_callback(task_done_callback)

            return {"type": "ack", "action": "start", "phase": "planning"}
        except Exception as e:
            return {"type": "error", "message": str(e)}

    elif action == "pause":
        signal_file = project_dir / "pause_signal"
        signal_file.parent.mkdir(parents=True, exist_ok=True)
        signal_file.write_text(datetime.now().isoformat())
        return {"type": "ack", "action": "pause"}

    elif action == "resume":
        signal_file = project_dir / "pause_signal"
        if signal_file.exists():
            signal_file.unlink()
        return {"type": "ack", "action": "resume"}

    elif action == "abort":
        orchestrator = daemon_state.get("orchestrator")
        if orchestrator:
            orchestrator.abort()
        else:
            # Write abort signal file for a not-yet-started orchestration
            signal_file = project_dir / "abort_signal"
            signal_file.parent.mkdir(parents=True, exist_ok=True)
            signal_file.write_text(datetime.now().isoformat())
        return {"type": "ack", "action": "abort"}

    elif action == "skip_step":
        step_id = data.get("step_id")
        if not step_id:
            return {"type": "error", "message": "step_id is required"}
        orchestrator = daemon_state.get("orchestrator")
        if orchestrator:
            try:
                orchestrator.skip_step(step_id)
                return {"type": "ack", "action": "skip_step", "step_id": step_id}
            except Exception as e:
                return {"type": "error", "message": str(e)}
        return {"type": "error", "message": "No active orchestration"}

    elif action == "escalations":
        handler = EscalationHandler(project_dir / "escalations")
        pending = handler.get_pending_escalations()
        return {
            "type": "escalations",
            "data": [
                {
                    "id": e.id,
                    "type": e.type.value,
                    "urgency": e.urgency.value,
                    "question": e.question,
                    "options": [{"id": o.id, "label": o.label} for o in e.options],
                }
                for e in pending
            ],
        }

    elif action == "resolve":
        handler = EscalationHandler(project_dir / "escalations")
        esc_id = data.get("escalation_id")
        decision = data.get("decision")
        rationale = data.get("rationale")

        if esc_id is None or decision is None:
            return {"type": "error", "message": "escalation_id and decision are required"}

        try:
            handler.resolve(esc_id, decision, rationale)
            return {"type": "ack", "action": "resolve", "escalation_id": esc_id}
        except Exception as e:
            return {"type": "error", "message": str(e)}

    elif action == "progress":
        # Return step progress from orchestrator or file
        if orchestrator and orchestrator.build_plan:
            steps = []
            current_step_id = getattr(orchestrator, "current_step_id", None)

            for step in orchestrator.build_plan.steps:
                step_status = "pending"
                started_at = None
                completed_at = None
                commit_hash = None
                retry_count = 0
                files_changed: list[str] = []

                if orchestrator.scheduler:
                    try:
                        item = orchestrator.scheduler.get_build_item(step.step_id)
                        step_status = item.status.value
                        if item.assigned_at:
                            started_at = item.assigned_at.isoformat()
                        if item.committed_at:
                            completed_at = item.committed_at.isoformat()
                        commit_hash = item.commit_hash
                        retry_count = item.retry_count
                    except Exception:
                        pass

                # Determine current activity for in-progress steps
                current_activity = None
                sub_tasks: list[dict[str, Any]] = []
                if step.step_id == current_step_id and step_status == "in_progress":
                    current_activity = getattr(orchestrator, "current_activity", "Working...")
                    sub_tasks = getattr(orchestrator, "current_sub_tasks", [])

                steps.append(
                    {
                        "step_id": step.step_id,
                        "description": step.description,
                        "status": step_status,
                        "component": step.component,
                        "dependencies": step.dependencies,
                        "estimated_loc": step.estimated_loc,
                        "testing_requirements": step.testing_requirements,
                        "started_at": started_at,
                        "completed_at": completed_at,
                        "commit_hash": commit_hash,
                        "retry_count": retry_count,
                        "current_activity": current_activity,
                        "sub_tasks": sub_tasks,
                        "files_changed": files_changed,
                    }
                )
            return {"type": "progress", "data": {"steps": steps}}

        # Determine which directory to look for state files
        # Prefer loaded project's .quacking/ directory if a project is loaded
        loaded_project_folder = daemon_state.get("project_folder")
        if loaded_project_folder:
            state_dir = Path(loaded_project_folder) / ".quacking"
        else:
            state_dir = project_dir

        # Try steps.json first
        steps_file = state_dir / "steps.json"
        if steps_file.exists():
            steps = json.loads(steps_file.read_text())
            return {"type": "progress", "data": {"steps": steps}}

        # Fall back to build_plan.json if available
        build_plan_file = state_dir / "build_plan.json"
        if build_plan_file.exists():
            try:
                build_plan = json.loads(build_plan_file.read_text())
                steps = []
                for step in build_plan.get("steps", []):
                    steps.append(
                        {
                            "step_id": step.get("step_id", ""),
                            "description": step.get("description", ""),
                            "status": step.get("status", "pending"),
                            "component": step.get("component", ""),
                            "dependencies": step.get("dependencies", []),
                        }
                    )
                return {"type": "progress", "data": {"steps": steps}}
            except Exception:
                pass

        return {"type": "progress", "data": {"steps": []}}

    elif action == "metrics":
        # Return metrics from persistent database
        if orchestrator:
            metrics = orchestrator.get_persisted_metrics()
            return {"type": "metrics", "data": metrics}

        # Fall back to database lookup by project name
        from quacking.tracking.database import TrackingDatabase
        from quacking.tracking.metrics import MetricsTracker

        db_path = config.orchestrator_repo / "quacking_tracking.db"
        if db_path.exists():
            db = TrackingDatabase(db_path)
            project_name = daemon_state.get("project_name", config.project_id)
            project = db.get_project_by_name(project_name)
            if project:
                tracker = MetricsTracker(db, project["id"])
                summary = tracker.get_summary()
                return {
                    "type": "metrics",
                    "data": {
                        "project_name": project_name,
                        "total_input_tokens": summary.total_input_tokens,
                        "total_output_tokens": summary.total_output_tokens,
                        "total_tokens": summary.total_tokens,
                        "total_cost": summary.total_cost,
                        "total_invocations": summary.total_invocations,
                        "by_agent": {
                            agent_type: {
                                "input_tokens": agent.total_input_tokens,
                                "output_tokens": agent.total_output_tokens,
                                "total_tokens": agent.total_tokens,
                                "cost": agent.total_cost,
                                "invocations": agent.invocation_count,
                            }
                            for agent_type, agent in summary.by_agent.items()
                        },
                    },
                }

        return {
            "type": "metrics",
            "data": {
                "total_input_tokens": 0,
                "total_output_tokens": 0,
                "total_cost": 0.0,
                "by_agent": {},
            },
        }

    elif action == "history":
        # Return history DAG
        limit = data.get("limit", 50)
        history_file = project_dir / "history.json"
        if history_file.exists():
            history = json.loads(history_file.read_text())
            nodes = history.get("nodes", [])[:limit]
            edges = history.get("edges", [])
            return {"type": "history", "data": {"nodes": nodes, "edges": edges}}
        return {"type": "history", "data": {"nodes": [], "edges": []}}

    elif action == "config":
        # Return current configuration
        return {
            "type": "config",
            "data": {
                "project_id": config.project_id,
                "models": {
                    "builder": config.models.builder,
                    "reviewer": config.models.reviewer,
                    "planning": config.models.planning,
                },
                "batching": {
                    "max_batch_size": config.batching.max_batch_size,
                    "batch_timeout_seconds": config.batching.batch_timeout_seconds,
                },
            },
        }

    elif action == "list_recoverable":
        # List projects that can be recovered (scans project_repo for .quacking directories)
        recoverable = VDDOrchestrator.get_recoverable_projects(config.project_repo)
        return {"type": "recoverable_projects", "data": recoverable}

    elif action == "resume_project":
        # Resume a project from saved build plan
        # Check if there's an ACTIVE orchestration task
        task = daemon_state.get("orchestrator_task")
        if task and not task.done():
            return {"type": "error", "message": "Orchestration already running"}
        if task and task.done():
            daemon_state["orchestrator_task"] = None
            daemon_state["orchestrator"] = None

        resume_project_id = data.get("project_id")
        if not resume_project_id:
            return {"type": "error", "message": "project_id required for resume"}

        try:
            # Update config with the project to resume
            config.project_id = resume_project_id

            # Store project name in daemon state
            daemon_state["project_name"] = resume_project_id

            async def resume_orchestration() -> None:
                """Resume orchestration from saved build plan."""
                console.print(f"[cyan]Resuming project: {resume_project_id}[/cyan]")

                try:
                    orch = VDDOrchestrator(
                        config=config,
                        project_name=resume_project_id,
                        on_escalation=on_escalation,
                        on_step_complete=on_step_complete,
                    )
                    orch.on_rate_limit = on_rate_limit
                    daemon_state["orchestrator"] = orch

                    result = await orch.resume_from_plan(
                        on_progress=lambda msg: console.print(f"[dim]{msg}[/dim]")
                    )

                    console.print(f"[green]Project resumed and completed: {result.status}[/green]")
                    await broadcast(
                        {
                            "type": "event",
                            "event": "orchestration.complete",
                            "status": result.status,
                        }
                    )

                except Exception as e:
                    import traceback

                    console.print(f"[red]Resume failed:[/red] {e}")
                    console.print(f"[red]{traceback.format_exc()}[/red]")
                    await broadcast(
                        {"type": "event", "event": "orchestration.failed", "error": str(e)}
                    )

                finally:
                    daemon_state["orchestrator"] = None
                    daemon_state["orchestrator_task"] = None

            task = asyncio.create_task(resume_orchestration())
            daemon_state["orchestrator_task"] = task

            return {"type": "ack", "action": "resume_project", "project_id": resume_project_id}

        except Exception as e:
            return {"type": "error", "message": str(e)}

    elif action == "load_project":
        # Load an existing project from a directory
        # Check if there's an ACTIVE orchestration task (not just stale state)
        task = daemon_state.get("orchestrator_task")
        if task and not task.done():
            return {"type": "error", "message": "Orchestration already running"}
        # Clear stale task reference if it's done
        if task and task.done():
            daemon_state["orchestrator_task"] = None
            daemon_state["orchestrator"] = None

        project_path = data.get("project_path")
        if not project_path:
            return {"type": "error", "message": "project_path required for load"}

        try:
            proj_path = Path(project_path)
            if not proj_path.exists():
                return {"type": "error", "message": f"Directory not found: {project_path}"}

            project_id = proj_path.name

            # Project data is stored in the project's .quacking/ directory (portable)
            quacking_data_dir = proj_path / ".quacking"
            build_plan_path = quacking_data_dir / "build_plan.json"

            # Update config with the loaded project
            config.project_id = project_id
            config.project_repo = (
                proj_path.parent
            )  # Parent dir since proj_repo/project_id = full path

            # Store project info in daemon state
            daemon_state["project_name"] = project_id
            daemon_state["project_folder"] = str(proj_path)

            # Log what we found
            console.print(f"[dim]Project .quacking dir: {quacking_data_dir}[/dim]")
            console.print(f"[dim]Build plan exists: {build_plan_path.exists()}[/dim]")

            # Check if we can resume from build plan
            if build_plan_path.exists():
                # Has build plan - can resume
                async def resume_loaded_project() -> None:
                    """Resume loaded project from saved build plan."""
                    console.print(f"[cyan]Loading and resuming project: {project_id}[/cyan]")

                    try:
                        orch = VDDOrchestrator(
                            config=config,
                            project_name=project_id,
                            on_escalation=on_escalation,
                            on_step_complete=on_step_complete,
                        )
                        orch.on_rate_limit = on_rate_limit
                        daemon_state["orchestrator"] = orch

                        result = await orch.resume_from_plan(
                            on_progress=lambda msg: console.print(f"[dim]{msg}[/dim]")
                        )

                        console.print(
                            f"[green]Project loaded and completed: {result.status}[/green]"
                        )
                        await broadcast(
                            {
                                "type": "event",
                                "event": "orchestration.complete",
                                "status": result.status,
                            }
                        )

                    except Exception as e:
                        import traceback

                        console.print(f"[red]Load/resume failed:[/red] {e}")
                        console.print(f"[red]{traceback.format_exc()}[/red]")
                        await broadcast(
                            {"type": "event", "event": "orchestration.failed", "error": str(e)}
                        )

                    finally:
                        daemon_state["orchestrator"] = None
                        daemon_state["orchestrator_task"] = None

                task = asyncio.create_task(resume_loaded_project())
                daemon_state["orchestrator_task"] = task

                return {
                    "type": "ack",
                    "action": "load_project",
                    "project_id": project_id,
                    "has_build_plan": True,
                }
            else:
                # No build plan - just load project info for viewing
                # User may need to re-plan or start fresh with a spec
                console.print(f"[yellow]Project loaded (no build plan): {project_id}[/yellow]")
                return {
                    "type": "ack",
                    "action": "load_project",
                    "project_id": project_id,
                    "has_build_plan": False,
                }

        except Exception as e:
            return {"type": "error", "message": str(e)}

    elif action == "project_info":
        # Get detailed info about the currently loaded project
        project_name = daemon_state.get("project_name")
        project_folder = daemon_state.get("project_folder")

        if not project_name:
            return {"type": "project_info", "data": {"loaded": False}}

        # Check for spec and build plan files in project's .quacking/ directory
        project_data_dir: Path | None = (
            Path(project_folder) / ".quacking" if project_folder else None
        )

        if project_data_dir and project_data_dir.exists():
            spec_path = project_data_dir / "canonical-spec.md"
            alt_spec_path = project_data_dir / "canonical_spec.md"
            build_plan_path = project_data_dir / "build_plan.json"

            has_spec = spec_path.exists() or alt_spec_path.exists()
            has_build_plan = build_plan_path.exists()

            # Debug logging
            console.print(f"[dim]project_info: quacking_data_dir={project_data_dir}[/dim]")
            console.print(
                f"[dim]project_info: has_spec={has_spec}, has_build_plan={has_build_plan}[/dim]"
            )

            return {
                "type": "project_info",
                "data": {
                    "loaded": True,
                    "project_name": project_name,
                    "project_folder": project_folder,
                    "has_spec": has_spec,
                    "has_build_plan": has_build_plan,
                    "spec_path": str(spec_path if spec_path.exists() else alt_spec_path)
                    if has_spec
                    else None,
                    "quacking_data_dir": str(project_data_dir),
                },
            }
        else:
            # No .quacking directory yet
            console.print("[dim]project_info: no .quacking directory found[/dim]")
            return {
                "type": "project_info",
                "data": {
                    "loaded": True,
                    "project_name": project_name,
                    "project_folder": project_folder,
                    "has_spec": False,
                    "has_build_plan": False,
                },
            }

    elif action == "start_planning":
        # Start planning for the currently loaded project
        console.print("[cyan]Received start_planning request[/cyan]")

        # Check if there's an ACTIVE orchestration task
        task = daemon_state.get("orchestrator_task")
        if task and not task.done():
            console.print("[yellow]Orchestration already running[/yellow]")
            return {"type": "error", "message": "Orchestration already running"}
        if task and task.done():
            daemon_state["orchestrator_task"] = None
            daemon_state["orchestrator"] = None

        project_name = daemon_state.get("project_name")
        project_folder = daemon_state.get("project_folder")
        console.print(f"[dim]project_name={project_name}, project_folder={project_folder}[/dim]")

        if not project_name:
            return {"type": "error", "message": "No project loaded"}

        # Find the spec file - check new location first, then old location for backwards compat
        spec_path = None

        # New location: project_folder/.quacking/canonical-spec.md
        if project_folder:
            quacking_data_dir = Path(project_folder) / ".quacking"
            for name in ["canonical-spec.md", "canonical_spec.md"]:
                candidate = quacking_data_dir / name
                if candidate.exists():
                    spec_path = candidate
                    break

        # Old location (backwards compat): orchestrator_repo/projects/project_name/
        if not spec_path:
            old_project_dir = config.orchestrator_repo / "projects" / project_name
            for name in ["canonical-spec.md", "canonical_spec.md"]:
                candidate = old_project_dir / name
                if candidate.exists():
                    spec_path = candidate
                    console.print(f"[yellow]Found spec in old location: {candidate}[/yellow]")
                    break

        if not spec_path:
            return {"type": "error", "message": "No specification file found for this project"}

        try:
            spec_content = spec_path.read_text()

            async def run_planning() -> None:
                """Run planning for the loaded project."""
                console.print(f"[cyan]Starting planning for: {project_name}[/cyan]")
                console.print(f"[dim]Spec content length: {len(spec_content)} chars[/dim]")
                console.print(f"[dim]API key present: {bool(config.anthropic_api_key)}[/dim]")

                try:
                    console.print("[dim]Creating VDDOrchestrator...[/dim]")
                    orch = VDDOrchestrator(
                        config=config,
                        project_name=project_name,
                        on_escalation=on_escalation,
                        on_step_complete=on_step_complete,
                    )
                    orch.on_rate_limit = on_rate_limit
                    daemon_state["orchestrator"] = orch
                    console.print("[dim]Orchestrator created, starting run...[/dim]")

                    result = await orch.run_project(
                        spec_content, on_progress=lambda msg: console.print(f"[dim]{msg}[/dim]")
                    )

                    console.print(f"[green]Project completed: {result.status}[/green]")
                    await broadcast(
                        {
                            "type": "event",
                            "event": "orchestration.complete",
                            "status": result.status,
                        }
                    )

                except Exception as e:
                    import traceback

                    console.print(f"[red]Planning failed:[/red] {e}")
                    console.print(f"[red]{traceback.format_exc()}[/red]")
                    await broadcast(
                        {"type": "event", "event": "orchestration.failed", "error": str(e)}
                    )

                finally:
                    daemon_state["orchestrator"] = None
                    daemon_state["orchestrator_task"] = None

            console.print("[cyan]Creating planning task...[/cyan]")
            task = asyncio.create_task(run_planning())
            daemon_state["orchestrator_task"] = task
            console.print(f"[green]Planning task created for {project_name}[/green]")

            return {"type": "ack", "action": "start_planning", "project_name": project_name}

        except Exception as e:
            return {"type": "error", "message": str(e)}

    # =========================================================================
    # Approval System Actions
    # =========================================================================

    elif action == "approval_pending":
        # Get list of pending approvals
        from quacking.core.approval import get_approval_manager

        mgr = get_approval_manager()
        if not mgr:
            return {"type": "approval_pending", "data": []}
        pending_requests = mgr.get_pending()

        # Filter to only show approvals for the current project
        # This prevents stale approvals from deleted/other projects from appearing
        current_project_id: str | None = None
        if orchestrator:
            current_project_id = orchestrator.project_id
        else:
            current_project_id = daemon_state.get("project_name")

        # No project loaded — no approvals to show
        if not current_project_id:
            return {"type": "approval_pending", "data": []}

        # Strict matching — only show approvals for the current project
        pending_requests = [p for p in pending_requests if p.project_id == current_project_id]

        return {
            "type": "approval_pending",
            "data": [p.to_dict() for p in pending_requests],
        }

    elif action == "approval_approve":
        # Approve a pending request
        approval_id = data.get("approval_id")
        if not approval_id:
            return {"type": "error", "message": "approval_id required"}

        from quacking.core.approval import get_approval_manager

        mgr = get_approval_manager()
        if not mgr:
            return {"type": "error", "message": "Approval manager not initialized"}

        success = mgr.approve(approval_id, resolved_by="daemon")
        if success:
            # Complete the WAL operation
            if approval_wal_ops is not None and daemon_persistence is not None:
                if approval_id in approval_wal_ops:
                    daemon_persistence.complete_approval(
                        approval_wal_ops.pop(approval_id),
                        status="approved",
                        resolved_by="daemon",
                    )
            return {"type": "ack", "action": "approval_approve", "approval_id": approval_id}
        else:
            return {"type": "error", "message": f"Request not found: {approval_id}"}

    elif action == "approval_reject":
        # Reject a pending request
        approval_id = data.get("approval_id")
        reason = data.get("reason", "Rejected via daemon API")
        if not approval_id:
            return {"type": "error", "message": "approval_id required"}

        from quacking.core.approval import get_approval_manager

        mgr = get_approval_manager()
        if not mgr:
            return {"type": "error", "message": "Approval manager not initialized"}

        success = mgr.reject(approval_id, reason=reason, resolved_by="daemon")
        if success:
            # Complete the WAL operation
            if approval_wal_ops is not None and daemon_persistence is not None:
                if approval_id in approval_wal_ops:
                    daemon_persistence.complete_approval(
                        approval_wal_ops.pop(approval_id),
                        status="rejected",
                        resolved_by="daemon",
                    )
            return {"type": "ack", "action": "approval_reject", "approval_id": approval_id}
        else:
            return {"type": "error", "message": f"Request not found: {approval_id}"}

    elif action == "approval_history":
        # Get request history
        limit = data.get("limit", 50)
        from quacking.core.approval import get_approval_manager

        mgr = get_approval_manager()
        if not mgr:
            return {"type": "approval_history", "data": {"history": [], "stats": {}}}

        return {
            "type": "approval_history",
            "data": {
                "history": [e.to_dict() for e in mgr.get_history(limit)],
                "stats": mgr.get_stats(),
                "trend": mgr.get_token_trend(20),
            },
        }

    elif action == "approval_config":
        # Get/set approval configuration
        from quacking.core.approval import ApprovalMode, get_approval_manager

        mgr = get_approval_manager()
        if not mgr:
            return {"type": "error", "message": "Approval manager not initialized"}

        # Update config if parameters provided
        if "mode" in data:
            mode_str = data["mode"]
            try:
                mgr.mode = ApprovalMode(mode_str)
            except ValueError:
                return {"type": "error", "message": f"Invalid mode: {mode_str}"}

        if "threshold" in data:
            mgr.token_threshold = int(data["threshold"])

        return {
            "type": "approval_config",
            "data": {
                "mode": mgr.mode.value,
                "threshold": mgr.token_threshold,
            },
        }

    elif action == "step_transcript":
        # Get transcript entries for a specific step
        step_id = data.get("step_id")
        if not step_id:
            return {"type": "error", "message": "step_id required"}

        limit = data.get("limit", 20)
        offset = data.get("offset", 0)

        # Get transcripts from the orchestrator's proj_repo (where they're actually stored)
        orchestrator = daemon_state.get("orchestrator")
        if not orchestrator:
            return {
                "type": "step_transcript",
                "data": {"step_id": step_id, "entries": [], "total": 0, "has_more": False},
            }

        from quacking.core.transcript_parser import get_transcript_entries_for_step

        transcripts_dir = orchestrator.quacking_data_dir / "transcripts"
        entries = get_transcript_entries_for_step(transcripts_dir, step_id)

        # Paginate
        total = len(entries)
        paginated = entries[offset : offset + limit]

        return {
            "type": "step_transcript",
            "data": {
                "step_id": step_id,
                "entries": [e.to_dict() for e in paginated],
                "total": total,
                "has_more": total > offset + limit,
            },
        }

    elif action == "step_invocations":
        # Get invocations (prompt/response pairs) for a specific step,
        # optionally filtered to a specific subtask
        step_id = data.get("step_id")
        if not step_id:
            return {"type": "error", "message": "step_id required"}

        subtask_id = data.get("subtask_id")

        orchestrator = daemon_state.get("orchestrator")
        transcripts_dir = None
        if orchestrator:
            transcripts_dir = orchestrator.quacking_data_dir / "transcripts"
        else:
            project_folder = daemon_state.get("project_folder")
            if project_folder:
                candidate = Path(project_folder) / ".quacking" / "transcripts"
                if candidate.exists():
                    transcripts_dir = candidate

        if not transcripts_dir:
            return {
                "type": "step_invocations",
                "data": {
                    "step_id": step_id,
                    "subtask_id": subtask_id,
                    "invocations": [],
                    "total": 0,
                },
            }

        from quacking.core.transcript_parser import (
            get_invocations_for_step,
            get_invocations_for_subtask,
        )

        if subtask_id:
            invocations = get_invocations_for_subtask(transcripts_dir, step_id, subtask_id)
        else:
            invocations = get_invocations_for_step(transcripts_dir, step_id)

        return {
            "type": "step_invocations",
            "data": {
                "step_id": step_id,
                "subtask_id": subtask_id,
                "invocations": [inv.to_dict() for inv in invocations],
                "total": len(invocations),
            },
        }

    elif action == "subtask_invocations":
        # Get invocations for a specific subtask within a step
        step_id = data.get("step_id")
        subtask_id = data.get("subtask_id")
        if not step_id or not subtask_id:
            return {"type": "error", "message": "step_id and subtask_id required"}

        orchestrator = daemon_state.get("orchestrator")
        transcripts_dir = None
        if orchestrator:
            transcripts_dir = orchestrator.quacking_data_dir / "transcripts"
        else:
            project_folder = daemon_state.get("project_folder")
            if project_folder:
                candidate = Path(project_folder) / ".quacking" / "transcripts"
                if candidate.exists():
                    transcripts_dir = candidate

        if not transcripts_dir:
            return {
                "type": "subtask_invocations",
                "data": {
                    "step_id": step_id,
                    "subtask_id": subtask_id,
                    "invocations": [],
                    "total": 0,
                },
            }

        from quacking.core.transcript_parser import get_invocations_for_subtask

        invocations = get_invocations_for_subtask(transcripts_dir, step_id, subtask_id)

        return {
            "type": "subtask_invocations",
            "data": {
                "step_id": step_id,
                "subtask_id": subtask_id,
                "invocations": [inv.to_dict() for inv in invocations],
                "total": len(invocations),
            },
        }

    elif action == "step_approvals":
        # Get pending approvals, optionally filtered by step_id
        from quacking.core.approval import get_approval_manager

        filter_step_id = data.get("step_id")

        mgr = get_approval_manager()
        if not mgr:
            return {"type": "step_approvals", "data": []}

        pending_approvals = mgr.get_pending()

        # Filter to only show approvals for the current project
        current_proj_id: str | None = None
        if orchestrator:
            current_proj_id = orchestrator.project_id
        else:
            current_proj_id = daemon_state.get("project_name")

        # No project loaded — no approvals to show
        if not current_proj_id:
            return {"type": "step_approvals", "data": []}

        # Strict matching — only show approvals for the current project
        pending_approvals = [p for p in pending_approvals if p.project_id == current_proj_id]

        # Filter by step_id if provided
        if filter_step_id:
            pending_approvals = [p for p in pending_approvals if p.step_id == filter_step_id]

        return {
            "type": "step_approvals",
            "data": [p.to_dict() for p in pending_approvals],
        }

    elif action == "activity_timeline":
        # Get recent transcript activity for the activity timeline view
        limit = data.get("limit", 30)

        orchestrator = daemon_state.get("orchestrator")
        if not orchestrator:
            return {
                "type": "activity_timeline",
                "data": {"entries": [], "total": 0},
            }

        from quacking.core.transcript_parser import get_all_transcript_entries

        transcripts_dir = orchestrator.quacking_data_dir / "transcripts"
        entries = get_all_transcript_entries(transcripts_dir)

        # Take most recent entries
        recent = entries[:limit]

        return {
            "type": "activity_timeline",
            "data": {
                "entries": [e.to_dict() for e in recent],
                "total": len(entries),
            },
        }

    return {"type": "error", "message": f"Unknown action: {action}"}


# ============================================================================
# ci command group
# ============================================================================


@main.group()
def ci() -> None:
    """
    CI/CD integration commands.

    Commands for running hooks and integrating with CI pipelines.
    """
    pass


@ci.command(name="pre-commit")
@click.option("--commit", "-c", type=str, help="Commit hash to check")
@click.pass_context
def ci_pre_commit(ctx: click.Context, commit: str | None) -> None:
    """
    Run pre-commit hooks.

    Executes linting, type checking, and quick tests before commit.
    """
    config_path = ctx.obj.get("config_path")

    try:
        config = load_config(config_path)
    except Exception:
        console.print("[red]No Quacking project found.[/red]")
        sys.exit(1)

    from quacking.core.ci_manager import CIManager

    ci_mgr = CIManager(config.project_repo)

    console.print("[bold]Running pre-commit hooks...[/bold]")

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        task = progress.add_task("Running hooks...", total=None)
        results = asyncio.run(ci_mgr.run_pre_commit_hooks(commit))
        progress.update(task, description="Complete!")

    # Display results
    table = Table(title="Pre-commit Results")
    table.add_column("Check", style="cyan")
    table.add_column("Status")
    table.add_column("Details", style="dim")

    for hook_name, passed in results.results.items():
        status = "[green]✓[/green]" if passed else "[red]✗[/red]"
        error = results.errors.get(hook_name, "")
        details = error[:100] if error else "OK"
        table.add_row(hook_name, status, details)

    console.print(table)

    if results.passed:
        console.print("\n[green]All pre-commit checks passed![/green]")
    else:
        console.print("\n[red]Some checks failed.[/red] Fix the issues above before committing.")
        sys.exit(1)


@ci.command(name="post-commit")
@click.argument("commit_hash")
@click.pass_context
def ci_post_commit(ctx: click.Context, commit_hash: str) -> None:
    """
    Run post-commit CI runners.

    Executes full test suite, coverage analysis, and security scans.
    """
    config_path = ctx.obj.get("config_path")

    try:
        config = load_config(config_path)
    except Exception:
        console.print("[red]No Quacking project found.[/red]")
        sys.exit(1)

    from quacking.core.ci_manager import CIManager

    ci_mgr = CIManager(config.project_repo)

    console.print(f"[bold]Running post-commit CI for {commit_hash[:8]}...[/bold]")

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        task = progress.add_task("Running CI...", total=None)
        results = asyncio.run(ci_mgr.run_post_commit_runners(commit_hash))
        progress.update(task, description="Complete!")

    # Display results
    table = Table(title="CI Results")
    table.add_column("Check", style="cyan")
    table.add_column("Status")
    table.add_column("Details", style="dim")

    table.add_row(
        "Lint",
        "[green]✓[/green]" if results.lint_passed else "[red]✗[/red]",
        "Passed" if results.lint_passed else "Failed",
    )
    table.add_row(
        "Type Check",
        "[green]✓[/green]" if results.type_check_passed else "[red]✗[/red]",
        "Passed" if results.type_check_passed else "Failed",
    )
    table.add_row(
        "Coverage",
        "[green]✓[/green]" if results.coverage_overall >= 80 else "[yellow]![/yellow]",
        f"{results.coverage_overall:.1f}%",
    )

    if results.unit_tests:
        ut = results.unit_tests
        table.add_row(
            "Unit Tests",
            "[green]✓[/green]" if ut.passed == ut.total else "[red]✗[/red]",
            f"{ut.passed}/{ut.total} passed",
        )

    console.print(table)

    # TODO: Add file-level coverage display when coverage_by_file is implemented


# ============================================================================
# history command
# ============================================================================


@main.command()
@click.option("--format", "fmt", type=click.Choice(["tree", "json", "table"]), default="tree")
@click.option("--limit", "-n", type=int, default=20, help="Number of events to show")
@click.pass_context
def history(ctx: click.Context, fmt: str, limit: int) -> None:
    """
    View build history.

    Shows the history of build steps, reviews, and decisions.
    """
    config_path = ctx.obj.get("config_path")

    try:
        config = load_config(config_path)
    except Exception:
        console.print("[red]No Quacking project found.[/red]")
        sys.exit(1)

    from quacking.core.history_manager import HistoryManager

    history_mgr = HistoryManager(config.orchestrator_repo, config.project_id)
    dag = history_mgr.export_dag()

    if fmt == "json":
        print(json.dumps(dag, indent=2, default=str))
        return

    nodes = dag.get("nodes", [])

    if not nodes:
        console.print("[yellow]No history recorded yet.[/yellow]")
        return

    # Sort by timestamp
    nodes = sorted(nodes, key=lambda n: n.get("timestamp", ""), reverse=True)[:limit]

    if fmt == "table":
        table = Table(title="Build History")
        table.add_column("ID", style="dim")
        table.add_column("Type")
        table.add_column("Step")
        table.add_column("Timestamp")

        for node in nodes:
            table.add_row(
                node.get("id", "")[:8],
                node.get("type", ""),
                node.get("step_id", "-"),
                node.get("timestamp", "")[:19],
            )

        console.print(table)

    else:  # tree
        tree = Tree("[bold]Build History[/bold]")

        # Group by step
        steps: dict[str, list[dict[str, Any]]] = {}
        for node in nodes:
            step_id = node.get("step_id", "orchestrator")
            if step_id not in steps:
                steps[step_id] = []
            steps[step_id].append(node)

        for step_id, step_nodes in steps.items():
            step_branch = tree.add(f"[cyan]{step_id}[/cyan]")
            for node in step_nodes[:5]:
                node_type = node.get("type", "unknown")
                timestamp = node.get("timestamp", "")[:19]
                step_branch.add(f"{node_type} ({timestamp})")

        console.print(tree)


# ============================================================================
# gui command
# ============================================================================


@main.command()
@click.option("--port", "-p", type=int, default=8501, help="Port for Streamlit server")
@click.option(
    "--daemon-url", type=str, default="ws://localhost:8765", help="Quacking daemon WebSocket URL"
)
@click.option("--browser/--no-browser", default=True, help="Open browser automatically")
def gui(port: int, daemon_url: str, browser: bool) -> None:
    """
    Launch the Quacking GUI dashboard.

    Opens a web-based dashboard for monitoring and controlling
    the VDD orchestration process. Requires the GUI extras:

        uv sync --extra gui

    The GUI connects to a running Quacking daemon (quacking daemon).
    """
    try:
        import streamlit.web.cli as stcli
    except ImportError:
        console.print("[red]Error:[/red] Streamlit not installed")
        console.print("Install with: uv sync --extra gui")
        sys.exit(1)

    import subprocess

    # Get the path to the app module
    gui_app_path = Path(__file__).parent / "gui" / "app.py"

    if not gui_app_path.exists():
        console.print(f"[red]Error:[/red] GUI app not found at {gui_app_path}")
        sys.exit(1)

    console.print(f"[bold]Starting Quacking GUI on http://localhost:{port}[/bold]")
    console.print(f"Connecting to daemon at {daemon_url}")
    console.print("Press Ctrl+C to stop")

    # Build streamlit command
    args = [
        "streamlit",
        "run",
        str(gui_app_path),
        f"--server.port={port}",
        "--server.headless=true" if not browser else "",
        "--",
        f"--daemon-url={daemon_url}",
    ]
    args = [a for a in args if a]  # Remove empty strings

    try:
        subprocess.run(args, check=True)
    except KeyboardInterrupt:
        console.print("\n[yellow]GUI stopped.[/yellow]")
    except subprocess.CalledProcessError as e:
        console.print(f"[red]GUI failed:[/red] {e}")
        sys.exit(1)


# ============================================================================
# gui-next command (NiceGUI-based dashboard)
# ============================================================================


@main.command("gui-next")
@click.option("--port", "-p", type=int, default=8080, help="Port for NiceGUI server")
@click.option(
    "--daemon-url", type=str, default="ws://localhost:8765", help="Quacking daemon WebSocket URL"
)
@click.option("--reload", is_flag=True, help="Enable auto-reload for development")
@click.option("--browser/--no-browser", default=True, help="Open browser automatically")
def gui_next(port: int, daemon_url: str, reload: bool, browser: bool) -> None:
    """
    Launch the next-generation Quacking GUI dashboard.

    A real-time dashboard built with NiceGUI featuring:
    - WebSocket push updates (no polling)
    - DAG visualization for build dependencies
    - Interactive step management

    Requires the gui-next extras:

        uv sync --extra gui-next

    The GUI connects to a running Quacking daemon (quacking daemon).
    """
    try:
        from quacking.gui_next.main import run_app
    except ImportError:
        console.print("[red]Error:[/red] NiceGUI not installed")
        console.print("Install with: uv sync --extra gui-next")
        sys.exit(1)

    console.print(f"[bold]Starting Quacking GUI (Next) on http://localhost:{port}[/bold]")
    console.print(f"Connecting to daemon at {daemon_url}")
    console.print("Press Ctrl+C to stop")

    if browser:
        import webbrowser

        webbrowser.open(f"http://localhost:{port}")

    try:
        run_app(port=port, daemon_url=daemon_url, reload=reload)
    except KeyboardInterrupt:
        console.print("\n[yellow]GUI stopped.[/yellow]")


# ============================================================================
# metrics command
# ============================================================================


@main.command()
@click.option("--project", "-p", type=str, help="Project name to show metrics for")
@click.option("--all", "show_all", is_flag=True, help="Show all projects")
@click.pass_context
def metrics(ctx: click.Context, project: str | None, show_all: bool) -> None:
    """
    View token usage and cost metrics.

    Shows persisted metrics from the tracking database.
    """
    config_path = ctx.obj.get("config_path")

    try:
        config = load_config(config_path)
    except Exception:
        console.print("[red]No Quacking project found.[/red] Run 'quacking init' first.")
        sys.exit(1)

    from quacking.tracking.database import TrackingDatabase
    from quacking.tracking.metrics import MetricsTracker

    db_path = config.orchestrator_repo / "quacking_tracking.db"
    if not db_path.exists():
        console.print("[yellow]No tracking data found.[/yellow] Run a project first.")
        return

    db = TrackingDatabase(db_path)

    if show_all:
        # Show all projects
        projects = db.get_all_projects()
        if not projects:
            console.print("[yellow]No projects found.[/yellow]")
            return

        table = Table(title="All Projects - Token Usage")
        table.add_column("Project", style="cyan")
        table.add_column("Input Tokens", justify="right")
        table.add_column("Output Tokens", justify="right")
        table.add_column("Total Cost", justify="right", style="green")
        table.add_column("Last Updated", style="dim")

        for p in projects:
            table.add_row(
                p["name"],
                f"{p.get('total_input_tokens', 0):,}",
                f"{p.get('total_output_tokens', 0):,}",
                f"${p.get('total_cost', 0):.4f}",
                p.get("updated_at", "")[:19] if p.get("updated_at") else "",
            )

        console.print(table)
    else:
        # Show specific project or current
        project_name = project or config.project_id

        proj = db.get_project_by_name(project_name)
        if not proj:
            console.print(f"[yellow]Project '{project_name}' not found.[/yellow]")
            console.print("Use --all to see all projects.")
            return

        tracker = MetricsTracker(db, proj["id"])
        summary = tracker.get_summary()

        # Main stats
        console.print(
            Panel(
                f"[bold]Project:[/bold] {project_name}\n"
                f"[bold]Total Tokens:[/bold] {summary.total_tokens:,}\n"
                f"  Input: {summary.total_input_tokens:,}\n"
                f"  Output: {summary.total_output_tokens:,}\n"
                f"[bold]Total Cost:[/bold] ${summary.total_cost:.4f}\n"
                f"[bold]API Calls:[/bold] {summary.total_invocations}",
                title="Token Usage Summary",
            )
        )

        # By agent breakdown
        if summary.by_agent:
            table = Table(title="By Agent")
            table.add_column("Agent", style="cyan")
            table.add_column("Input", justify="right")
            table.add_column("Output", justify="right")
            table.add_column("Cost", justify="right", style="green")
            table.add_column("Calls", justify="right")

            for agent_type, agent in sorted(summary.by_agent.items()):
                table.add_row(
                    agent_type,
                    f"{agent.total_input_tokens:,}",
                    f"{agent.total_output_tokens:,}",
                    f"${agent.total_cost:.4f}",
                    str(agent.invocation_count),
                )

            console.print(table)


# ============================================================================
# test-flow command
# ============================================================================


@main.command(name="test-flow")
@click.option("--daemon-url", default="ws://localhost:8765", help="Daemon WebSocket URL")
@click.option("--start-daemon", is_flag=True, help="Start daemon in background")
@click.option("--quick", is_flag=True, help="Quick test (status only, no planning)")
@click.option("--timeout", type=int, default=60, help="Timeout in seconds for planning")
@click.pass_context
def test_flow(
    ctx: click.Context, daemon_url: str, start_daemon: bool, quick: bool, timeout: int
) -> None:
    """
    Test the daemon flow end-to-end.

    Exercises the main code paths to catch integration issues:
    - Daemon connection
    - Status request responsiveness
    - Planning agent execution (unless --quick)

    Examples:

        quacking test-flow --quick           # Test connection and status only
        quacking test-flow                   # Full test with planning
        quacking test-flow --start-daemon    # Start daemon first, then test
    """
    import signal
    import subprocess
    import time

    config_path = ctx.obj.get("config_path")

    try:
        config = load_config(config_path)
    except Exception:
        console.print("[red]No Quacking project found.[/red] Run 'quacking init' first.")
        sys.exit(1)

    daemon_process = None
    results = []

    def record(name: str, passed: bool, details: str = "") -> None:
        results.append((name, passed, details))
        status = "[green]✓ PASS[/green]" if passed else "[red]✗ FAIL[/red]"
        console.print(f"  {status} {name}" + (f" - {details}" if details else ""))

    try:
        # Step 1: Optionally start daemon
        if start_daemon:
            console.print("\n[bold]Starting daemon in background...[/bold]")
            daemon_process = subprocess.Popen(
                ["uv", "run", "quacking", "daemon"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                cwd=Path.cwd(),
            )
            time.sleep(2)  # Give daemon time to start

            if daemon_process.poll() is not None:
                output = daemon_process.stdout.read().decode() if daemon_process.stdout else ""
                record("Start daemon", False, f"Daemon exited immediately: {output[:200]}")
                sys.exit(1)
            record("Start daemon", True, f"PID {daemon_process.pid}")

        # Step 2: Import and connect client
        console.print("\n[bold]Testing daemon connection...[/bold]")
        try:
            from quacking.gui.client import QuackingDaemonClient

            client = QuackingDaemonClient(url=daemon_url)
            record("Import client", True)
        except Exception as e:
            record("Import client", False, str(e))
            sys.exit(1)

        # Step 3: Connect to daemon
        connected = client.connect()
        if not connected:
            record("Connect to daemon", False, f"Could not connect to {daemon_url}")
            console.print("\n[yellow]Hint:[/yellow] Is the daemon running? Try: quacking daemon")
            sys.exit(1)
        record("Connect to daemon", True, daemon_url)

        # Step 4: Test status responsiveness
        console.print("\n[bold]Testing status responsiveness...[/bold]")
        try:
            import time as t

            start = t.time()
            status = client.get_status()
            elapsed = t.time() - start

            if elapsed > 2.0:
                record("Status response time", False, f"{elapsed:.2f}s (>2s timeout risk)")
            else:
                record("Status response time", True, f"{elapsed:.2f}s")

            record("Status connected", status.connected, f"phase={status.phase}")
        except Exception as e:
            record("Status request", False, str(e))
            sys.exit(1)

        # Step 5: Test status during simulated load (multiple rapid requests)
        console.print("\n[bold]Testing rapid status requests...[/bold]")
        try:
            failures = 0
            for i in range(5):
                try:
                    s = client.get_status()
                    if not s.connected:
                        failures += 1
                except Exception:
                    failures += 1
                time.sleep(0.1)

            if failures == 0:
                record("Rapid status requests", True, "5/5 succeeded")
            else:
                record("Rapid status requests", False, f"{5 - failures}/5 succeeded")
        except Exception as e:
            record("Rapid status requests", False, str(e))

        if quick:
            console.print("\n[bold]Quick test complete (skipping planning).[/bold]")
        else:
            # Step 6: Test planning with minimal spec
            console.print("\n[bold]Testing planning agent...[/bold]")
            console.print("  [dim]This may take 30-60 seconds...[/dim]")

            minimal_spec = """# Minimal Test Project

## Overview
A simple CLI tool that prints "Hello, World!".

## Requirements
- REQ-001: Print "Hello, World!" to stdout
- REQ-002: Exit with code 0 on success
"""
            try:
                success, error = client.start(
                    spec_content=minimal_spec, project_name="test-flow-project"
                )
                if not success:
                    record("Start planning", False, error or "Unknown error")
                else:
                    record("Start planning", True, "Orchestration started")

                    # Poll for completion or error
                    start_time = time.time()
                    last_phase = None

                    while time.time() - start_time < timeout:
                        # Test that status still responds during planning
                        try:
                            status = client.get_status()
                            if status.phase != last_phase:
                                console.print(f"  [dim]Phase: {status.phase}[/dim]")
                                last_phase = status.phase

                            if status.phase == "building":
                                record("Planning complete", True, "Moved to building phase")
                                break
                            elif status.phase in ("complete", "failed"):
                                if status.phase == "failed":
                                    record("Planning complete", False, status.error or "Failed")
                                else:
                                    record("Planning complete", True)
                                break
                            elif status.error:
                                record("Planning complete", False, status.error)
                                break
                        except TimeoutError as e:
                            record("Status during planning", False, f"Timeout: {e}")
                            break

                        time.sleep(2)
                    else:
                        record("Planning complete", False, f"Timeout after {timeout}s")

            except Exception as e:
                record("Planning test", False, str(e))

        # Summary
        console.print("\n" + "=" * 50)
        passed = sum(1 for _, p, _ in results if p)
        total = len(results)
        if passed == total:
            console.print(f"[bold green]All {total} tests passed![/bold green]")
        else:
            console.print(f"[bold red]{total - passed}/{total} tests failed[/bold red]")
            sys.exit(1)

    finally:
        # Cleanup: stop daemon if we started it
        if daemon_process:
            console.print("\n[dim]Stopping daemon...[/dim]")
            daemon_process.send_signal(signal.SIGINT)
            daemon_process.wait(timeout=5)


# ============================================================================
# Entry point
# ============================================================================

if __name__ == "__main__":
    main()
