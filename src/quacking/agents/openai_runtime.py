"""OpenAI Agents SDK and OpenAI-compatible agent runtimes."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from quacking.agents.runtime import (
    AgentRequest,
    AgentResult,
    AgentRuntime,
    AgentRuntimeError,
    RuntimeCapability,
)


def _prompt_from_request(request: AgentRequest) -> str:
    """Serialize a role's conversation for a stateless provider call."""
    return "\n\n".join(
        f"[{message.role.upper()}]\n{message.content}" for message in request.messages
    )


def _validate_structured_output(content: str, schema: dict[str, Any] | None) -> None:
    """Perform minimal local validation for providers without schema guarantees."""
    if schema is None:
        return
    try:
        decoded = json.loads(content)
    except json.JSONDecodeError as error:
        raise AgentRuntimeError(f"Provider returned invalid JSON: {error}") from error
    expected_type = schema.get("type")
    if expected_type == "object" and not isinstance(decoded, dict):
        raise AgentRuntimeError("Provider returned JSON that is not an object")
    if expected_type == "array" and not isinstance(decoded, list):
        raise AgentRuntimeError("Provider returned JSON that is not an array")


class OpenAIAgentsRuntime(AgentRuntime):
    """Run tool-free Quacking roles through the OpenAI Agents SDK."""

    name = "openai_agents"
    capabilities = frozenset(
        {
            RuntimeCapability.STRUCTURED_OUTPUT,
            RuntimeCapability.TOOL_USE,
            RuntimeCapability.TOKEN_USAGE,
            RuntimeCapability.TRACE_ID,
        }
    )

    def __init__(
        self,
        api_key: str,
        base_url: str | None = None,
        timeout_seconds: float = 900.0,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds

    async def invoke(self, request: AgentRequest) -> AgentResult:
        """Invoke the SDK without provider-directed handoffs or tools."""
        self.validate(request.definition)
        try:
            from agents import Agent as OpenAIAgent
            from agents import RunConfig, Runner
            from agents.models.openai_provider import OpenAIProvider
        except ImportError as error:
            raise AgentRuntimeError(
                "OpenAI Agents SDK is not installed. Install the 'openai-agents' dependency."
            ) from error

        agent = OpenAIAgent(
            name=request.definition.role,
            instructions=request.system_prompt,
            model=request.model,
        )
        run_config = RunConfig(
            model_provider=OpenAIProvider(api_key=self.api_key, base_url=self.base_url),
        )
        try:
            run = await asyncio.wait_for(
                Runner.run(agent, _prompt_from_request(request), run_config=run_config),
                timeout=request.timeout_seconds or self.timeout_seconds,
            )
        except TimeoutError as error:
            raise AgentRuntimeError("OpenAI agent run timed out") from error
        except Exception as error:
            raise AgentRuntimeError(f"OpenAI agent run failed: {error}") from error

        content = str(run.final_output)
        _validate_structured_output(content, request.definition.output_schema)
        return AgentResult(
            content=content,
            trace_id=getattr(run, "trace_id", None),
            provider_metadata={"runtime": self.name},
        )


class OpenAICompatibleRuntime(AgentRuntime):
    """Run a role against an OpenAI-compatible chat-completions endpoint."""

    name = "openai_compatible"
    capabilities = frozenset(
        {
            RuntimeCapability.STRUCTURED_OUTPUT,
            RuntimeCapability.TOKEN_USAGE,
        }
    )

    def __init__(
        self,
        api_key: str,
        base_url: str,
        timeout_seconds: float = 900.0,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds

    async def invoke(self, request: AgentRequest) -> AgentResult:
        """Invoke a compatible endpoint and validate structured output locally."""
        self.validate(request.definition)
        try:
            from openai import AsyncOpenAI
        except ImportError as error:
            raise AgentRuntimeError(
                "OpenAI SDK is not installed. Install the 'openai' dependency."
            ) from error

        client = AsyncOpenAI(api_key=self.api_key, base_url=self.base_url)
        messages = [{"role": "system", "content": request.system_prompt}]
        messages.extend(
            {"role": message.role, "content": message.content} for message in request.messages
        )
        try:
            response = await asyncio.wait_for(
                client.chat.completions.create(
                    model=request.model,
                    messages=messages,
                    max_completion_tokens=request.max_tokens,
                    temperature=request.temperature,
                ),
                timeout=request.timeout_seconds or self.timeout_seconds,
            )
        except TimeoutError as error:
            raise AgentRuntimeError("Compatible provider request timed out") from error
        except Exception as error:
            raise AgentRuntimeError(f"Compatible provider request failed: {error}") from error

        content = response.choices[0].message.content
        if not content:
            raise AgentRuntimeError("Compatible provider returned no content")
        _validate_structured_output(content, request.definition.output_schema)
        usage = response.usage
        return AgentResult(
            content=content,
            input_tokens=getattr(usage, "prompt_tokens", 0) if usage else 0,
            output_tokens=getattr(usage, "completion_tokens", 0) if usage else 0,
            trace_id=getattr(response, "id", None),
            provider_metadata={"base_url": self.base_url},
        )
