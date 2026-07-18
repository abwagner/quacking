"""Provider-neutral runtime contracts for Quacking agents."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class RuntimeCapability(StrEnum):
    """Features a runtime can provide to an agent role."""

    STRUCTURED_OUTPUT = "structured_output"
    TOOL_USE = "tool_use"
    PERSISTENT_SESSION = "persistent_session"
    TOKEN_USAGE = "token_usage"
    TRACE_ID = "trace_id"


@dataclass(frozen=True)
class ToolPolicy:
    """Runtime-independent tool and filesystem policy for one invocation."""

    allowed_tools: tuple[str, ...] = ()
    denied_tools: tuple[str, ...] = ()
    working_directory: str | None = None
    permission_mode: str | None = None


@dataclass(frozen=True)
class AgentDefinition:
    """Static contract for a Quacking role."""

    role: str
    prompt_id: str
    output_schema: dict[str, Any] | None = None
    required_capabilities: frozenset[RuntimeCapability] = frozenset()
    tool_policy: ToolPolicy = field(default_factory=ToolPolicy)
    persistent: bool = False


@dataclass(frozen=True)
class RuntimeMessage:
    """A provider-neutral conversation message."""

    role: str
    content: str


@dataclass(frozen=True)
class AgentRequest:
    """A single provider-neutral agent invocation."""

    definition: AgentDefinition
    model: str
    system_prompt: str
    messages: tuple[RuntimeMessage, ...]
    max_tokens: int
    temperature: float
    timeout_seconds: float | None = None


@dataclass(frozen=True)
class AgentResult:
    """Normalized response returned by any agent runtime."""

    content: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_tokens: int = 0
    cache_read_tokens: int = 0
    cost: float | None = None
    trace_id: str | None = None
    artifacts: tuple[str, ...] = ()
    provider_metadata: dict[str, Any] = field(default_factory=dict)


class AgentRuntimeError(RuntimeError):
    """Raised when a runtime cannot complete an agent request."""


class AgentRuntime(ABC):
    """Runs an agent request using a provider-specific transport."""

    name: str
    capabilities: frozenset[RuntimeCapability]

    def supports(self, definition: AgentDefinition) -> bool:
        """Return whether this runtime fulfills a role's required capabilities."""
        return definition.required_capabilities.issubset(self.capabilities)

    def validate(self, definition: AgentDefinition) -> None:
        """Raise a clear error when a role requires unsupported capabilities."""
        missing = definition.required_capabilities - self.capabilities
        if missing:
            names = ", ".join(sorted(capability.value for capability in missing))
            raise AgentRuntimeError(
                f"Runtime '{self.name}' cannot run role '{definition.role}': missing {names}"
            )

    @abstractmethod
    async def invoke(self, request: AgentRequest) -> AgentResult:
        """Execute a request and return its normalized result."""


class FakeRuntime(AgentRuntime):
    """Deterministic runtime for focused orchestration and agent tests."""

    name = "fake"
    capabilities = frozenset(RuntimeCapability)

    def __init__(self, results: list[AgentResult] | None = None) -> None:
        self.results = list(results or [])
        self.requests: list[AgentRequest] = []

    async def invoke(self, request: AgentRequest) -> AgentResult:
        self.validate(request.definition)
        self.requests.append(request)
        if not self.results:
            raise AgentRuntimeError("FakeRuntime has no configured result")
        return self.results.pop(0)
