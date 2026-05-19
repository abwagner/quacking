#!/usr/bin/env python3
"""
Post-run validation for a benchmark run.

Checks out the run's git branch in the textstats repo and validates:
- Expected files exist
- Package installs
- Tests pass
- Coverage measured
- Public API importable

Writes validation.json to the run directory.

Usage:
    python benchmarks/benchmark_validate.py benchmarks/runs/<run_id>
    python benchmarks/benchmark_validate.py benchmarks/runs/<run_id> --verbose
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

QUACKING_REPO = Path(__file__).parent.parent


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
if not _bench_target:
    print("ERROR: QUACKING_BENCH_TARGET not set (check .env or environment)")
    print("  e.g. QUACKING_BENCH_TARGET=/path/to/textstats")
    sys.exit(1)

TEXTSTATS_REPO = Path(_bench_target)

EXPECTED_FILES = [
    "textstats/__init__.py",
    "textstats/tokenizer.py",
    "textstats/counter.py",
    "textstats/syllables.py",
    "textstats/readability.py",
    "tests/test_tokenizer.py",
    "tests/test_counter.py",
    "tests/test_syllables.py",
    "tests/test_readability.py",
]

PUBLIC_API = [
    "count_words",
    "count_sentences",
    "count_paragraphs",
    "count_syllables",
    "flesch_kincaid_grade",
    "flesch_reading_ease",
]


def get_current_branch() -> str:
    """Get current git branch in textstats repo."""
    result = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=TEXTSTATS_REPO,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def validate_run(run_dir: Path, verbose: bool = False) -> dict:
    """Validate a benchmark run's textstats output."""
    run_dir = run_dir.resolve()

    meta_path = run_dir / "metadata.json"
    if not meta_path.exists():
        print(f"ERROR: No metadata.json in {run_dir}")
        sys.exit(1)

    meta = json.loads(meta_path.read_text())
    branch = meta["branch"]
    config_name = meta["config_name"]

    print(f"Validating run: {meta['run_id']}")
    print(f"  Config: {config_name}")
    print(f"  Branch: {branch}")
    print()

    # Save current branch to restore later
    original_branch = get_current_branch()

    try:
        # Checkout the benchmark branch
        checkout = subprocess.run(
            ["git", "checkout", branch],
            cwd=TEXTSTATS_REPO,
            capture_output=True,
            text=True,
        )
        if checkout.returncode != 0:
            print(f"ERROR: Could not checkout branch {branch}")
            print(f"  {checkout.stderr}")
            return {"error": f"checkout failed: {checkout.stderr}"}

        results = _run_checks(verbose)

    finally:
        # Restore original branch
        subprocess.run(
            ["git", "checkout", original_branch],
            cwd=TEXTSTATS_REPO,
            capture_output=True,
        )

    # Write validation.json
    (run_dir / "validation.json").write_text(json.dumps(results, indent=2))
    print(f"\nValidation saved to {run_dir / 'validation.json'}")

    # Summary
    print(f"\n{'='*50}")
    print(f"  Files present:  {sum(results['files_present'].values())}/{len(EXPECTED_FILES)}")
    print(f"  Installable:    {'yes' if results['installable'] else 'NO'}")
    print(f"  Importable:     {'yes' if results['importable'] else 'NO'}")
    print(f"  Tests:          {results['tests_passed']}/{results['tests_total']} passed")
    print(f"  Coverage:       {results['coverage_percent']}%")
    print(f"{'='*50}")

    return results


def _run_checks(verbose: bool) -> dict:
    """Run all validation checks on the current textstats checkout."""
    results = {}

    # 1. File existence
    files_present = {}
    for f in EXPECTED_FILES:
        files_present[f] = (TEXTSTATS_REPO / f).exists()
    results["files_present"] = files_present

    missing = [f for f, exists in files_present.items() if not exists]
    if missing:
        print(f"  Missing files: {', '.join(missing)}")
    else:
        print(f"  All {len(EXPECTED_FILES)} expected files present")

    # 2. Install
    install = subprocess.run(
        [sys.executable, "-m", "pip", "install", "-e", ".[dev]"],
        cwd=TEXTSTATS_REPO,
        capture_output=True,
        text=True,
        timeout=120,
    )
    results["installable"] = install.returncode == 0
    if not results["installable"]:
        # Try without [dev]
        install2 = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-e", "."],
            cwd=TEXTSTATS_REPO,
            capture_output=True,
            text=True,
            timeout=120,
        )
        results["installable"] = install2.returncode == 0
    print(f"  Install: {'ok' if results['installable'] else 'FAILED'}")

    # 3. Import check
    import_code = "; ".join(
        f"from textstats import {name}" for name in PUBLIC_API
    )
    import_result = subprocess.run(
        [sys.executable, "-c", import_code],
        cwd=TEXTSTATS_REPO,
        capture_output=True,
        text=True,
        timeout=30,
    )
    results["importable"] = import_result.returncode == 0
    results["import_errors"] = import_result.stderr if import_result.returncode != 0 else ""
    print(f"  Import:  {'ok' if results['importable'] else 'FAILED'}")
    if verbose and results["import_errors"]:
        print(f"    {results['import_errors'][:200]}")

    # 4. Run tests
    test_result = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/", "-v", "--tb=short"],
        cwd=TEXTSTATS_REPO,
        capture_output=True,
        text=True,
        timeout=120,
    )
    results["tests_exit_code"] = test_result.returncode
    results["test_output"] = test_result.stdout

    # Parse test counts from pytest output
    passed = failed = skipped = 0
    summary_match = re.search(
        r"(\d+) passed(?:.*?(\d+) failed)?(?:.*?(\d+) skipped)?",
        test_result.stdout,
    )
    if summary_match:
        passed = int(summary_match.group(1) or 0)
        failed = int(summary_match.group(2) or 0)
        skipped = int(summary_match.group(3) or 0)
    else:
        # Try alternate patterns
        passed = len(re.findall(r"PASSED", test_result.stdout))
        failed = len(re.findall(r"FAILED", test_result.stdout))

    results["tests_passed"] = passed
    results["tests_failed"] = failed
    results["tests_skipped"] = skipped
    results["tests_total"] = passed + failed + skipped
    print(f"  Tests:   {passed} passed, {failed} failed, {skipped} skipped")

    if verbose and failed > 0:
        # Show failed test names
        for line in test_result.stdout.splitlines():
            if "FAILED" in line:
                print(f"    {line.strip()}")

    # 5. Coverage
    cov_result = subprocess.run(
        [
            sys.executable, "-m", "pytest", "tests/",
            "--cov=textstats", "--cov-report=term-missing",
            "-q", "--tb=no",
        ],
        cwd=TEXTSTATS_REPO,
        capture_output=True,
        text=True,
        timeout=120,
    )
    results["coverage_output"] = cov_result.stdout

    # Parse overall coverage
    cov_match = re.search(r"TOTAL\s+\d+\s+\d+\s+(\d+)%", cov_result.stdout)
    results["coverage_percent"] = float(cov_match.group(1)) if cov_match else 0.0
    print(f"  Coverage: {results['coverage_percent']}%")

    # Parse per-file coverage
    per_file = {}
    for match in re.finditer(
        r"^(\S+\.py)\s+\d+\s+\d+\s+(\d+)%", cov_result.stdout, re.MULTILINE
    ):
        per_file[match.group(1)] = float(match.group(2))
    results["coverage_per_file"] = per_file

    return results


def main():
    parser = argparse.ArgumentParser(description="Validate a benchmark run")
    parser.add_argument("run_dir", type=Path, help="Path to the benchmark run directory")
    parser.add_argument("--verbose", "-v", action="store_true", help="Show detailed output")
    args = parser.parse_args()

    if not args.run_dir.exists():
        print(f"Run directory not found: {args.run_dir}")
        sys.exit(1)

    validate_run(args.run_dir, verbose=args.verbose)


if __name__ == "__main__":
    main()
