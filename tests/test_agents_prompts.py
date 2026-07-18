"""Tests for version-controlled role prompts."""

from quacking.agents.prompts import load_role_prompt


def test_load_role_prompt_reads_authoritative_file() -> None:
    assert "Planning Agent" in load_role_prompt("planning")
