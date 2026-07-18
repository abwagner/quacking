"""Tests for the Claude print-mode runtime."""

from unittest.mock import AsyncMock, patch

import pytest

from quacking.agents.claude_print import ClaudePrintRuntime
from quacking.agents.runtime import AgentDefinition, AgentRequest, RuntimeMessage, ToolPolicy


def make_request() -> AgentRequest:
    return AgentRequest(
        definition=AgentDefinition(
            role="reviewer",
            prompt_id="reviewer",
            output_schema={"type": "object"},
            tool_policy=ToolPolicy(working_directory="/tmp/project"),
        ),
        model="claude-test",
        system_prompt="system prompt",
        messages=(RuntimeMessage(role="user", content="review this"),),
        max_tokens=100,
        temperature=0.0,
    )


@pytest.mark.asyncio
async def test_claude_print_invokes_cli_with_structured_output() -> None:
    process = AsyncMock()
    process.communicate.return_value = (
        b'{"result":"done","usage":{"input_tokens":3,"output_tokens":2}}',
        b"",
    )
    process.returncode = 0

    with patch("asyncio.create_subprocess_exec", return_value=process) as create_process:
        result = await ClaudePrintRuntime().invoke(make_request())

    assert result.content == "done"
    assert result.input_tokens == 3
    command = create_process.call_args.args
    assert command[:4] == ("claude", "-p", "--output-format", "json")
    assert "--json-schema" in command
    assert create_process.call_args.kwargs["cwd"] == "/tmp/project"


@pytest.mark.asyncio
async def test_claude_print_reports_cli_failures() -> None:
    process = AsyncMock()
    process.communicate.return_value = (b"", b"authentication failed")
    process.returncode = 1

    with patch("asyncio.create_subprocess_exec", return_value=process):
        with pytest.raises(RuntimeError, match="authentication failed"):
            await ClaudePrintRuntime().invoke(make_request())
