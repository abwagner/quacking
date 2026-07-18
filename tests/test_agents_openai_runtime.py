"""Tests for OpenAI and OpenAI-compatible runtimes."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from quacking.agents.openai_runtime import OpenAIAgentsRuntime, OpenAICompatibleRuntime
from quacking.agents.runtime import AgentDefinition, AgentRequest, RuntimeMessage


def make_request(schema: dict | None = None) -> AgentRequest:
    return AgentRequest(
        definition=AgentDefinition(role="planner", prompt_id="planner", output_schema=schema),
        model="test-model",
        system_prompt="system prompt",
        messages=(RuntimeMessage(role="user", content="plan this"),),
        max_tokens=100,
        temperature=0.0,
    )


@pytest.mark.asyncio
async def test_openai_agents_runtime_uses_configured_provider() -> None:
    result = SimpleNamespace(final_output="{\"ok\": true}", trace_id="trace-1")

    with patch("agents.Runner.run", new=AsyncMock(return_value=result)) as run:
        response = await OpenAIAgentsRuntime(api_key="key").invoke(
            make_request({"type": "object"})
        )

    assert response.content == '{"ok": true}'
    assert response.trace_id == "trace-1"
    assert run.await_count == 1


@pytest.mark.asyncio
async def test_openai_compatible_runtime_validates_json() -> None:
    completion = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="{\"ok\": true}"))],
        usage=SimpleNamespace(prompt_tokens=4, completion_tokens=3),
        id="completion-1",
    )
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock(return_value=completion)))
    )

    with patch("openai.AsyncOpenAI", return_value=client):
        response = await OpenAICompatibleRuntime(
            api_key="key", base_url="https://example.test/v1"
        ).invoke(make_request({"type": "object"}))

    assert response.content == '{"ok": true}'
    assert response.input_tokens == 4
    assert response.output_tokens == 3
