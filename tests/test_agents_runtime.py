"""Tests for provider-neutral agent runtime contracts."""

from unittest.mock import patch

import pytest

from quacking.agents.base import Agent
from quacking.agents.runtime import (
    AgentDefinition,
    AgentResult,
    FakeRuntime,
    RuntimeCapability,
)


class RuntimeTestAgent(Agent):
    """Minimal concrete agent for runtime tests."""

    @property
    def agent_type(self) -> str:
        return "runtime_test"

    def _default_system_prompt(self) -> str:
        return "Runtime test system prompt"


@pytest.mark.asyncio
async def test_agent_invokes_configured_runtime() -> None:
    runtime = FakeRuntime(
        [
            AgentResult(
                content="runtime response",
                input_tokens=12,
                output_tokens=8,
                trace_id="trace-123",
            )
        ]
    )
    definition = AgentDefinition(
        role="runtime_test",
        prompt_id="runtime_test",
        required_capabilities=frozenset({RuntimeCapability.STRUCTURED_OUTPUT}),
    )

    with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
        agent = RuntimeTestAgent(
            model="test-model",
            runtime=runtime,
            definition=definition,
            use_batch_api=True,
            batch_client=object(),
        )

    response, metrics = await agent.invoke("hello")

    assert response == "runtime response"
    assert metrics.input_tokens == 12
    assert metrics.output_tokens == 8
    assert agent.use_batch_api is False
    assert len(runtime.requests) == 1
    assert runtime.requests[0].messages[-1].content == "hello"


def test_agent_rejects_unsupported_runtime_capabilities() -> None:
    runtime = FakeRuntime()
    runtime.capabilities = frozenset()
    definition = AgentDefinition(
        role="runtime_test",
        prompt_id="runtime_test",
        required_capabilities=frozenset({RuntimeCapability.TOOL_USE}),
    )

    with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
        with pytest.raises(RuntimeError, match="missing tool_use"):
            RuntimeTestAgent(model="test-model", runtime=runtime, definition=definition)
