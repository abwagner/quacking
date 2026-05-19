#!/usr/bin/env python3
"""
Benchmark runner for Quacking VDD pipeline.

Runs the pipeline against the TextStats project with a specific model
configuration, preserves the resulting project on a git branch, and
collects all metrics/artifacts into a benchmark run directory.

Usage:
    python benchmarks/benchmark_runner.py --config benchmarks/configs/all_opus.toml
    python benchmarks/benchmark_runner.py --config benchmarks/configs/all_opus.toml --dry-run
"""

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

# Ensure we can import from src/
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from quacking.core.approval import ApprovalManager, ApprovalMode, set_approval_manager
from quacking.core.config import load_config
from quacking.core.models import Finding
from quacking.core.orchestrator import VDDOrchestrator

QUACKING_REPO = Path(__file__).parent.parent
SPEC_PATH = QUACKING_REPO / "docs" / "Quacking_Test_Specification.md"
BENCHMARKS_DIR = QUACKING_REPO / "benchmarks"
RUNS_DIR = BENCHMARKS_DIR / "runs"


def _load_env_file(repo_root: Path) -> None:
    """Load <repo>/.env into os.environ (does not override existing values)."""
    env_path = repo_root / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


_load_env_file(QUACKING_REPO)

_bench_target = os.environ.get("QUACKING_BENCH_TARGET")
TEXTSTATS_REPO: Path = Path(_bench_target) if _bench_target else Path("")
BASELINE_COMMIT: str = os.environ.get("QUACKING_BENCH_BASELINE", "")


def _require_bench_env() -> None:
    """Fail fast if benchmark target/baseline are not configured."""
    missing = []
    if not _bench_target:
        missing.append("QUACKING_BENCH_TARGET")
    if not BASELINE_COMMIT:
        missing.append("QUACKING_BENCH_BASELINE")
    if missing:
        print(f"ERROR: missing benchmark env var(s): {', '.join(missing)}")
        print("Set them in your .env or environment, e.g.:")
        print("  QUACKING_BENCH_TARGET=/path/to/textstats")
        print("  QUACKING_BENCH_BASELINE=d01ea3d")
        sys.exit(1)


def load_api_key() -> str:
    """Load ANTHROPIC_API_KEY from environment or .env file."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        return key

    print("ERROR: ANTHROPIC_API_KEY not set (check .env or environment)")
    sys.exit(1)


def reset_textstats(branch_name: str) -> None:
    """Reset textstats repo to baseline commit on a new branch."""
    print(f"Resetting textstats to {BASELINE_COMMIT} on branch {branch_name}...")

    # Clean quacking artifacts
    for dirname in [".quacking", ".logs", "htmlcov"]:
        path = TEXTSTATS_REPO / dirname
        if path.exists():
            shutil.rmtree(path)

    for fname in [".coverage", "coverage.xml"]:
        path = TEXTSTATS_REPO / fname
        if path.exists():
            path.unlink()

    # Reset git state
    subprocess.run(
        ["git", "checkout", "--force", BASELINE_COMMIT],
        cwd=TEXTSTATS_REPO,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "clean", "-fd"],
        cwd=TEXTSTATS_REPO,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "checkout", "-B", branch_name],
        cwd=TEXTSTATS_REPO,
        check=True,
        capture_output=True,
    )


def init_project(config_path: Path) -> None:
    """Set up .quacking directory with config and spec."""
    quacking_dir = TEXTSTATS_REPO / ".quacking"
    specs_dir = quacking_dir / "specs"
    escalations_dir = quacking_dir / "escalations"

    for d in [quacking_dir, specs_dir, escalations_dir]:
        d.mkdir(parents=True, exist_ok=True)

    # Copy config
    shutil.copy2(config_path, quacking_dir / "config.toml")

    # Copy canonical spec
    shutil.copy2(SPEC_PATH, specs_dir / "canonical.md")


def serialize_finding(f: Finding) -> dict:
    """Serialize a Finding to a JSON-safe dict."""
    return {
        "id": f.id,
        "step_id": f.step_id,
        "commit_hash": f.commit_hash,
        "category": f.category.value if hasattr(f.category, "value") else str(f.category),
        "severity": f.severity.value if hasattr(f.severity, "value") else str(f.severity),
        "description": f.description,
        "blocking": f.blocking,
        "status": f.status,
        "confidence": f.confidence,
    }


def collect_escalations(escalation_dir: Path) -> list[dict]:
    """Read all escalation JSON files."""
    escalations = []
    if not escalation_dir.exists():
        return escalations

    for f in sorted(escalation_dir.glob("ESC-*.json")):
        if f.name.endswith(".response.json"):
            continue
        try:
            data = json.loads(f.read_text())
            escalations.append(data)
        except (json.JSONDecodeError, OSError):
            pass

    return escalations


def save_artifacts(
    run_dir: Path,
    run_id: str,
    config_name: str,
    branch_name: str,
    config_path: Path,
    result,
    start_time: datetime,
    end_time: datetime,
    orch: VDDOrchestrator,
) -> None:
    """Collect all artifacts from a completed run."""
    quacking_dir = TEXTSTATS_REPO / ".quacking"

    # Get final commit
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=TEXTSTATS_REPO,
        capture_output=True,
        text=True,
    )
    final_commit = head.stdout.strip()

    # metadata.json
    metadata = {
        "run_id": run_id,
        "config_name": config_name,
        "branch": branch_name,
        "baseline_commit": BASELINE_COMMIT,
        "final_commit": final_commit,
        "started_at": start_time.isoformat(),
        "completed_at": end_time.isoformat(),
        "duration_seconds": (end_time - start_time).total_seconds(),
        "status": result.status,
        "models": {
            "planning": orch.config.models.planning,
            "builder": orch.config.models.builder,
            "reviewer": orch.config.models.reviewer,
            "spec_manager": orch.config.models.spec_manager,
        },
        "warnings": result.warnings,
    }

    # metrics.json — per-agent breakdown (fetch first so result.json can use it)
    try:
        persisted = orch.get_persisted_metrics()
    except Exception:
        persisted = {"error": "Could not retrieve persisted metrics"}

    # result.json — merge ProjectResult.metrics with persisted metrics for accuracy
    m = result.metrics
    # Persisted metrics from tracking DB are more accurate than ProjectResult.metrics
    p_total_tokens = persisted.get("total_tokens", m.total_tokens) if isinstance(persisted, dict) else m.total_tokens
    p_total_cost = persisted.get("total_cost", m.total_cost) if isinstance(persisted, dict) else m.total_cost
    by_agent = persisted.get("by_agent", {}) if isinstance(persisted, dict) else {}
    result_data = {
        "status": result.status,
        "total_steps": m.total_steps,
        "completed_steps": m.completed_steps,
        "total_tokens": p_total_tokens,
        "builder_tokens": by_agent.get("builder", {}).get("total_tokens", m.builder_tokens),
        "reviewer_tokens": by_agent.get("code_reviewer", {}).get("total_tokens", m.reviewer_tokens),
        "total_cost": p_total_cost,
        "total_loc": m.total_loc,
        "total_findings": m.total_findings,
        "resolved_findings": m.resolved_findings,
        "escalations": m.escalations,
        "first_pass_rate": m.first_pass_rate,
        "tokens_per_loc": m.tokens_per_loc,
        "cost_per_step": round(p_total_cost / max(m.completed_steps, 1), 4),
        "batching_efficiency": m.batching_efficiency,
    }

    # findings.json
    findings_data = [serialize_finding(f) for f in result.findings]

    # escalations.json
    escalations_data = collect_escalations(quacking_dir / "escalations")

    # Write JSON files
    for name, data in [
        ("metadata.json", metadata),
        ("result.json", result_data),
        ("metrics.json", persisted),
        ("findings.json", findings_data),
        ("escalations.json", escalations_data),
    ]:
        (run_dir / name).write_text(json.dumps(data, indent=2, default=str))

    # Copy config
    shutil.copy2(config_path, run_dir / "config.toml")

    # Copy binary artifacts
    for src_name, dst_name in [
        ("quacking.db", "quacking.db"),
        ("wal.jsonl", "wal.jsonl"),
        ("build_plan.json", "build_plan.json"),
    ]:
        src = quacking_dir / src_name
        if src.exists():
            shutil.copy2(src, run_dir / dst_name)

    # Copy logs
    logs_src = TEXTSTATS_REPO / ".logs"
    if logs_src.exists():
        shutil.copytree(logs_src, run_dir / "logs", dirs_exist_ok=True)


def handle_escalation(escalation) -> None:
    """Print escalation details to console for human resolution."""
    print()
    print("=" * 70)
    print(f"  ESCALATION: {escalation.id}")
    print(f"  Type: {escalation.type.value}  |  Urgency: {escalation.urgency.value}")
    print(f"  Step: {escalation.step_id}")
    print(f"  Context: {escalation.context}")
    print(f"  Question: {escalation.question}")
    print()
    for opt in escalation.options:
        print(f"    [{opt.id}] {opt.label} — {opt.description}")
    print()
    print("  Resolve with:")
    print(f"    cd {TEXTSTATS_REPO} && quacking escalations resolve {escalation.id} <decision>")
    print("=" * 70)
    print()


def handle_step_complete(step_id: str, verdict: str) -> None:
    """Log step completion."""
    symbol = "+" if verdict == "pass" else "x"
    print(f"  [{symbol}] Step {step_id}: {verdict}")


def run_benchmark(config_path: Path, dry_run: bool = False) -> dict:
    """Run a single benchmark."""
    _require_bench_env()
    config_path = config_path.resolve()
    config_name = config_path.stem
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_id = f"{timestamp}_{config_name}"
    branch_name = f"benchmark/{config_name}"
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n{'='*70}")
    print(f"  Benchmark: {config_name}")
    print(f"  Run ID:    {run_id}")
    print(f"  Branch:    {branch_name}")
    print(f"  Run Dir:   {run_dir}")
    print(f"{'='*70}\n")

    # Load API key
    api_key = load_api_key()

    # Reset textstats
    reset_textstats(branch_name)

    # Init project with config and spec
    init_project(config_path)

    if dry_run:
        print("DRY RUN: Setup complete. Would run pipeline here.")
        print(f"  Branch: {branch_name}")
        print(f"  Config: {TEXTSTATS_REPO / '.quacking' / 'config.toml'}")
        print(f"  Spec: {TEXTSTATS_REPO / '.quacking' / 'specs' / 'canonical.md'}")
        return {"run_id": run_id, "status": "dry_run"}

    # Load config from the project directory
    config = load_config(TEXTSTATS_REPO / ".quacking" / "config.toml")
    config.anthropic_api_key = api_key
    config.project_repo = TEXTSTATS_REPO
    config.orchestrator_repo = TEXTSTATS_REPO / ".quacking"

    print(f"Models: planning={config.models.planning}, builder={config.models.builder}")
    print(f"        reviewer={config.models.reviewer}, spec_manager={config.models.spec_manager}")
    print()

    # Set up approval manager — no approval required (but escalations still pause)
    approval_mgr = ApprovalManager(mode=ApprovalMode.NEVER)
    set_approval_manager(approval_mgr)

    # Read canonical spec
    spec_text = SPEC_PATH.read_text()

    # Create orchestrator
    orch = VDDOrchestrator(
        config=config,
        project_name=f"bench-{config_name}",
        on_escalation=handle_escalation,
        on_step_complete=handle_step_complete,
    )

    # Run pipeline
    start_time = datetime.now()
    print(f"Pipeline started at {start_time.strftime('%H:%M:%S')}")
    print("Escalations will be printed here. Resolve in another terminal.\n")

    try:
        result = asyncio.run(
            orch.run_project(spec_text, on_progress=lambda msg: print(f"  {msg}"))
        )
    except Exception as e:
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()
        print(f"\nPipeline FAILED after {duration:.0f}s: {e}")

        # Save what we can
        error_data = {
            "run_id": run_id,
            "config_name": config_name,
            "status": "failed",
            "error": str(e),
            "duration_seconds": duration,
            "started_at": start_time.isoformat(),
            "completed_at": end_time.isoformat(),
        }
        (run_dir / "metadata.json").write_text(json.dumps(error_data, indent=2))
        return {"run_id": run_id, "status": "failed", "error": str(e)}

    end_time = datetime.now()
    duration = (end_time - start_time).total_seconds()

    # Get accurate metrics from tracking DB
    try:
        final_metrics = orch.get_persisted_metrics()
        display_tokens = final_metrics.get("total_tokens", result.metrics.total_tokens)
        display_cost = final_metrics.get("total_cost", result.metrics.total_cost)
    except Exception:
        display_tokens = result.metrics.total_tokens
        display_cost = result.metrics.total_cost

    print(f"\nPipeline completed: {result.status} in {duration:.0f}s")
    print(f"  Steps: {result.metrics.completed_steps}/{result.metrics.total_steps}")
    print(f"  Tokens: {display_tokens:,}")
    print(f"  Cost: ${display_cost:.2f}")
    print(f"  Findings: {result.metrics.total_findings}")

    # Save artifacts
    print(f"\nSaving artifacts to {run_dir}...")
    save_artifacts(
        run_dir, run_id, config_name, branch_name,
        config_path, result, start_time, end_time, orch,
    )

    print(f"Done. Run 'python benchmarks/benchmark_validate.py {run_dir}' to validate.\n")

    return {"run_id": run_id, "status": result.status}


def main():
    parser = argparse.ArgumentParser(description="Run a Quacking benchmark")
    parser.add_argument(
        "--config", required=True, type=Path,
        help="Path to benchmark config TOML",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Set up the run without invoking the pipeline",
    )
    args = parser.parse_args()

    if not args.config.exists():
        print(f"Config file not found: {args.config}")
        sys.exit(1)

    result = run_benchmark(args.config, dry_run=args.dry_run)
    print(f"Result: {json.dumps(result, indent=2)}")


if __name__ == "__main__":
    main()
