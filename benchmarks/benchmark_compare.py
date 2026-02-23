#!/usr/bin/env python3
"""
Comparison report generator for benchmark runs.

Reads all completed benchmark runs and generates a markdown comparison
table showing metrics side by side.

Usage:
    python benchmarks/benchmark_compare.py
    python benchmarks/benchmark_compare.py --output benchmarks/reports/comparison.md
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

BENCHMARKS_DIR = Path(__file__).parent
RUNS_DIR = BENCHMARKS_DIR / "runs"
REPORTS_DIR = BENCHMARKS_DIR / "reports"


def load_run(run_dir: Path) -> dict | None:
    """Load all data for a single run."""
    meta_path = run_dir / "metadata.json"
    if not meta_path.exists():
        return None

    run = {"dir": str(run_dir), "dir_name": run_dir.name}

    try:
        run["metadata"] = json.loads(meta_path.read_text())
    except (json.JSONDecodeError, OSError):
        return None

    for name in ["result", "metrics", "findings", "escalations", "validation"]:
        path = run_dir / f"{name}.json"
        if path.exists():
            try:
                run[name] = json.loads(path.read_text())
            except (json.JSONDecodeError, OSError):
                run[name] = None
        else:
            run[name] = None

    return run


def load_all_runs() -> list[dict]:
    """Load all benchmark runs, sorted by start time."""
    runs = []
    if not RUNS_DIR.exists():
        return runs

    for run_dir in sorted(RUNS_DIR.iterdir()):
        if not run_dir.is_dir():
            continue
        run = load_run(run_dir)
        if run:
            runs.append(run)

    return runs


def fmt_duration(seconds: float) -> str:
    """Format seconds as mm:ss."""
    m, s = divmod(int(seconds), 60)
    return f"{m}:{s:02d}"


def fmt_tokens(n: int) -> str:
    """Format token count with commas."""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


def fmt_cost(c: float) -> str:
    """Format cost in dollars."""
    return f"${c:.2f}"


def fmt_pct(p: float) -> str:
    """Format percentage."""
    return f"{p:.0f}%"


def generate_comparison(runs: list[dict]) -> str:
    """Generate markdown comparison report."""
    lines = []
    lines.append("# Benchmark Comparison Report")
    lines.append("")
    lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"Runs compared: {len(runs)}")
    lines.append("")

    if not runs:
        lines.append("No benchmark runs found.")
        return "\n".join(lines)

    # Model configuration table
    lines.append("## Model Configurations")
    lines.append("")
    headers = ["Agent"] + [r["metadata"]["config_name"] for r in runs]
    lines.append("| " + " | ".join(headers) + " |")
    lines.append("| " + " | ".join(["---"] * len(headers)) + " |")

    for agent in ["planning", "builder", "reviewer", "spec_manager"]:
        row = [agent]
        for r in runs:
            model = r["metadata"].get("models", {}).get(agent, "?")
            # Shorten model names for readability
            model = model.replace("claude-", "").replace("-20250929", "").replace("-20251001", "")
            row.append(model)
        lines.append("| " + " | ".join(row) + " |")

    lines.append("")

    # Main metrics table
    lines.append("## Results")
    lines.append("")
    headers = ["Metric"] + [r["metadata"]["config_name"] for r in runs]
    lines.append("| " + " | ".join(headers) + " |")
    lines.append("| " + " | ".join(["---"] * len(headers)) + " |")

    # Define rows
    def row(label: str, getter, formatter=str):
        values = [label]
        for r in runs:
            try:
                val = getter(r)
                values.append(formatter(val) if val is not None else "—")
            except (KeyError, TypeError):
                values.append("—")
        return "| " + " | ".join(values) + " |"

    lines.append(row("Status", lambda r: r["metadata"]["status"]))
    lines.append(row("Duration", lambda r: r["metadata"]["duration_seconds"], fmt_duration))
    lines.append(row("Steps Completed", lambda r: f"{r['result']['completed_steps']}/{r['result']['total_steps']}"))
    lines.append(row("Total Tokens", lambda r: r["result"]["total_tokens"], fmt_tokens))
    lines.append(row("Total Cost", lambda r: r["result"]["total_cost"], fmt_cost))
    lines.append(row("First Pass Rate", lambda r: r["result"]["first_pass_rate"], fmt_pct))
    lines.append(row("Tokens/LOC", lambda r: r["result"]["tokens_per_loc"], lambda v: f"{v:.0f}"))
    lines.append(row("Cost/Step", lambda r: r["result"]["cost_per_step"], fmt_cost))
    lines.append(row("Total LOC", lambda r: r["result"]["total_loc"]))
    lines.append(row("Findings", lambda r: r["result"]["total_findings"]))
    lines.append(row("Escalations", lambda r: r["result"]["escalations"]))

    lines.append("")

    # Validation results (if available)
    has_validation = any(r.get("validation") for r in runs)
    if has_validation:
        lines.append("## Validation")
        lines.append("")
        headers = ["Check"] + [r["metadata"]["config_name"] for r in runs]
        lines.append("| " + " | ".join(headers) + " |")
        lines.append("| " + " | ".join(["---"] * len(headers)) + " |")

        lines.append(row(
            "Files Present",
            lambda r: f"{sum(r['validation']['files_present'].values())}/{len(r['validation']['files_present'])}" if r.get("validation") else None,
        ))
        lines.append(row(
            "Installable",
            lambda r: "yes" if r.get("validation", {}).get("installable") else "no",
        ))
        lines.append(row(
            "Importable",
            lambda r: "yes" if r.get("validation", {}).get("importable") else "no",
        ))
        lines.append(row(
            "Tests Passing",
            lambda r: f"{r['validation']['tests_passed']}/{r['validation']['tests_total']}" if r.get("validation") else None,
        ))
        lines.append(row(
            "Coverage",
            lambda r: r["validation"]["coverage_percent"] if r.get("validation") else None,
            fmt_pct,
        ))

        lines.append("")

    # Per-agent token breakdown
    has_metrics = any(r.get("metrics") and "by_agent" in (r.get("metrics") or {}) for r in runs)
    if has_metrics:
        lines.append("## Per-Agent Token Usage")
        lines.append("")
        headers = ["Agent"] + [r["metadata"]["config_name"] for r in runs]
        lines.append("| " + " | ".join(headers) + " |")
        lines.append("| " + " | ".join(["---"] * len(headers)) + " |")

        agents = set()
        for r in runs:
            if r.get("metrics") and "by_agent" in r["metrics"]:
                agents.update(r["metrics"]["by_agent"].keys())

        for agent in sorted(agents):
            values = [agent]
            for r in runs:
                agent_data = (r.get("metrics") or {}).get("by_agent", {}).get(agent)
                if agent_data:
                    tokens = agent_data.get("total_tokens", 0)
                    cost = agent_data.get("cost", 0)
                    values.append(f"{fmt_tokens(tokens)} ({fmt_cost(cost)})")
                else:
                    values.append("—")
            lines.append("| " + " | ".join(values) + " |")

        lines.append("")

    # Escalation summary
    has_escalations = any(r.get("escalations") for r in runs)
    if has_escalations:
        lines.append("## Escalations")
        lines.append("")
        for r in runs:
            esc_list = r.get("escalations") or []
            if not esc_list:
                continue
            lines.append(f"### {r['metadata']['config_name']} ({len(esc_list)} escalations)")
            lines.append("")
            for esc in esc_list:
                step = esc.get("step_id", "?")
                decision = esc.get("decision", "pending")
                context = esc.get("context", "")[:100]
                lines.append(f"- **{step}**: {context} → `{decision}`")
            lines.append("")

    # Warnings
    has_warnings = any(r["metadata"].get("warnings") for r in runs)
    if has_warnings:
        lines.append("## Warnings")
        lines.append("")
        for r in runs:
            warnings = r["metadata"].get("warnings", [])
            if warnings:
                lines.append(f"### {r['metadata']['config_name']}")
                for w in warnings:
                    lines.append(f"- {w}")
                lines.append("")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Compare benchmark runs")
    parser.add_argument(
        "--output", "-o", type=Path,
        default=REPORTS_DIR / "comparison.md",
        help="Output path for the comparison report",
    )
    args = parser.parse_args()

    runs = load_all_runs()
    if not runs:
        print("No benchmark runs found in benchmarks/runs/")
        sys.exit(1)

    print(f"Found {len(runs)} benchmark runs:")
    for r in runs:
        print(f"  - {r['metadata']['config_name']} ({r['metadata']['status']})")

    report = generate_comparison(runs)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report)
    print(f"\nReport written to {args.output}")

    # Also print to stdout
    print()
    print(report)


if __name__ == "__main__":
    main()
