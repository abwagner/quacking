"""Authoritative role-prompt loading."""

from pathlib import Path

PROMPT_DIR = Path(__file__).resolve().parents[3] / "prompts"


def load_role_prompt(role: str) -> str:
    """Load a version-controlled prompt for a known agent role."""
    path = PROMPT_DIR / f"{role}_agent.md"
    if not path.exists():
        raise FileNotFoundError(f"Prompt file not found for role '{role}': {path}")
    return path.read_text()
