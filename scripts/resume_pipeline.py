#!/usr/bin/env python3
"""Resume the VDD pipeline from a saved build plan.

Runs with ApprovalMode.NEVER for fully automated execution.
Logs all output to .quacking/pipeline.log (and optionally stdout).

Usage:
    python scripts/resume_pipeline.py              # log to file only
    python scripts/resume_pipeline.py --verbose     # log to file + stdout
"""

import asyncio
import sys
from datetime import datetime
from pathlib import Path
from typing import IO

# Ensure we can import from src/
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from quacking.core.approval import ApprovalManager, ApprovalMode, set_approval_manager
from quacking.core.config import load_config
from quacking.core.orchestrator import VDDOrchestrator


def main() -> None:
    verbose = "--verbose" in sys.argv or "-v" in sys.argv

    config = load_config()

    if not config.anthropic_api_key:
        print("ERROR: ANTHROPIC_API_KEY not set (check .env)")
        sys.exit(1)

    # Set up log file in project's .quacking directory
    log_dir = Path(".quacking")
    log_dir.mkdir(exist_ok=True)
    log_path = log_dir / "pipeline.log"

    with open(log_path, "a") as log_file:
        _run_pipeline(config, log_file, log_path, verbose)


def _run_pipeline(
    config: object,
    log_file: IO[str],
    log_path: Path,
    verbose: bool,
) -> None:
    """Run the pipeline with an open log file handle."""

    def log(msg: str) -> None:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{timestamp}] {msg}"
        log_file.write(line + "\n")
        log_file.flush()
        if verbose:
            print(line)

    log("=" * 60)
    log("Pipeline resume started")
    log(f"Config: project_id={config.project_id}")

    # Set up approval manager in auto-approve mode
    approval_mgr = ApprovalManager(mode=ApprovalMode.NEVER)
    set_approval_manager(approval_mgr)

    # Create orchestrator
    orch = VDDOrchestrator(
        config=config,
        on_escalation=lambda esc: log(f"ESCALATION: {esc.id} - {esc.question}"),
        on_step_complete=lambda sid, v: log(f"STEP COMPLETE: {sid} -> {v}"),
    )

    if not orch.can_recover():
        log("No build plan found to resume from.")
        print("No build plan found to resume from.")
        sys.exit(1)

    plan = orch.load_build_plan()
    assert plan is not None
    log(f"Resuming project with {len(plan.steps)} steps:")
    for step in plan.steps:
        deps = f" (deps: {', '.join(step.dependencies)})" if step.dependencies else ""
        log(f"  {step.step_id}: {step.description[:60]}{deps}")

    try:
        result = asyncio.run(orch.resume_from_plan(on_progress=log))
        log(f"Pipeline completed: status={result.status}")
        if result.findings:
            log(f"Total findings: {len(result.findings)}")
        log("=" * 60)
        print(f"Pipeline completed: {result.status} (see {log_path})")
    except Exception as e:
        log(f"Pipeline FAILED: {e}")
        log("=" * 60)
        print(f"Pipeline failed: {e} (see {log_path})")
        sys.exit(1)


if __name__ == "__main__":
    main()
