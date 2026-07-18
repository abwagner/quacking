"""
Base Agent class for Quacking VDD Framework.

Provides common functionality for all agents including:
- API communication with Claude
- Token tracking
- Error handling
- Message formatting
- Transcript logging for debugging
"""

import json
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import anthropic

from quacking.agents.runtime import (
    AgentDefinition,
    AgentRequest,
    AgentResult,
    AgentRuntime,
    RuntimeMessage,
)
from quacking.core.approval import get_approval_manager
from quacking.core.config import calculate_cost
from quacking.core.logging import get_logger

logger = get_logger(__name__)

# Global transcript directory - set by orchestrator
_transcript_dir: Path | None = None
_transcript_seq: int = 0
_transcript_lock = threading.Lock()

# Per-directory invocation counters: maps subdir path -> next seq number
_dir_counters: dict[str, int] = {}


def set_transcript_dir(path: Path) -> None:
    """Set the transcript directory for per-invocation file logging."""
    global _transcript_dir, _transcript_seq, _dir_counters
    _transcript_dir = path
    _transcript_seq = 0
    _dir_counters = {}
    path.mkdir(parents=True, exist_ok=True)


def get_transcript_dir() -> Path | None:
    """Get the current transcript directory path."""
    return _transcript_dir


def _next_seq_for_dir(subdir: str) -> int:
    """Get next sequence number for a subdirectory, thread-safe."""
    with _transcript_lock:
        current = _dir_counters.get(subdir, 0) + 1
        _dir_counters[subdir] = current
        return current


def _next_global_seq() -> int:
    """Get next global sequence number, thread-safe."""
    global _transcript_seq
    with _transcript_lock:
        _transcript_seq += 1
        return _transcript_seq


def _compute_transcript_subdir(
    step_id: str | None,
    phase: str | None,
    subtask_id: str | None,
) -> str:
    """Compute the subdirectory path for an invocation file."""
    if not step_id:
        return phase or "other"
    parts = [step_id]
    if phase:
        parts.append(phase)
    if subtask_id:
        parts.append(subtask_id)
    return "/".join(parts)


def write_invocation_file(
    agent_type: str,
    prompt_content: str,
    response_content: str,
    step_id: str | None = None,
    phase: str | None = None,
    subtask_id: str | None = None,
    system_prompt: str | None = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
    service_tier: str | None = None,
) -> None:
    """
    Write a single prompt+response invocation to its own file.

    Creates a markdown file at:
        <transcript_dir>/<step_id>/<phase>[/<subtask_id>]/<NNN>_<agent_type>.md

    Also appends a line to manifest.jsonl for fast lookups.
    """
    if _transcript_dir is None:
        return

    try:
        subdir = _compute_transcript_subdir(step_id, phase, subtask_id)
        seq = _next_seq_for_dir(subdir)
        global_seq = _next_global_seq()

        # Build file path
        rel_dir = Path(subdir)
        filename = f"{seq:03d}_{agent_type}.md"
        rel_path = rel_dir / filename
        full_path = _transcript_dir / rel_path

        # Create directory
        full_path.parent.mkdir(parents=True, exist_ok=True)

        # Build header
        location_parts = [agent_type]
        if step_id:
            location_parts.insert(0, step_id)
        if phase:
            location_parts.append(phase)
        if subtask_id:
            location_parts.append(subtask_id)
        header = " / ".join(location_parts)
        ts = datetime.now().isoformat()

        # Write the invocation file
        with open(full_path, "w") as f:
            f.write(f"# {header}  [#{seq:03d}]\n\n")
            f.write(f"- **Timestamp**: {ts}\n")
            f.write(f"- **Input Tokens**: {input_tokens}\n")
            f.write(f"- **Output Tokens**: {output_tokens}\n")
            if service_tier:
                f.write(f"- **Service Tier**: {service_tier}\n")
            f.write("\n")

            if system_prompt:
                f.write("## System Prompt\n\n")
                f.write(system_prompt)
                f.write("\n\n")

            f.write("## Prompt\n\n")
            f.write(prompt_content)
            f.write("\n\n")

            f.write("## Response\n\n")
            f.write(response_content)
            f.write("\n")

        # Append to manifest
        manifest_path = _transcript_dir / "manifest.jsonl"
        entry = {
            "seq": global_seq,
            "file": str(rel_path),
            "agent": agent_type,
            "step_id": step_id,
            "phase": phase,
            "subtask_id": subtask_id,
            "ts": ts,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "service_tier": service_tier,
        }
        with open(manifest_path, "a") as f:
            f.write(json.dumps(entry) + "\n")

    except Exception as e:
        logger.warning("transcript_write_failed", error=str(e))


# Backward-compatible aliases (deprecated)
_transcript_file: Path | None = None


def set_transcript_file(path: Path) -> None:
    """Deprecated: Use set_transcript_dir() instead."""
    set_transcript_dir(path.parent)


def get_transcript_file() -> Path | None:
    """Deprecated: Use get_transcript_dir() instead."""
    return _transcript_dir


def log_transcript(
    agent_type: str,
    direction: str,
    content: str,
    step_id: str | None = None,
    phase: str | None = None,
    tokens: int | None = None,
    system_prompt: str | None = None,
) -> None:
    """Deprecated: Use write_invocation_file() instead. Kept for backward compatibility."""
    pass  # No-op; per-invocation files handle this now


class AgentError(Exception):
    """Raised when an agent operation fails."""

    pass


@dataclass
class AgentMetrics:
    """Metrics from a single agent invocation."""

    agent_type: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_tokens: int = 0  # Tokens written to cache (1.25x cost)
    cache_read_tokens: int = 0  # Tokens read from cache (0.1x cost)
    duration_seconds: float = 0.0
    cost: float = 0.0
    success: bool = True
    error: str | None = None
    runtime: str | None = None
    trace_id: str | None = None


@dataclass
class Message:
    """A message in the conversation."""

    role: str  # "user" or "assistant"
    content: str


class Agent(ABC):
    """
    Base class for all Quacking agents.

    Provides:
    - Anthropic API client management
    - System prompt loading
    - Message formatting
    - Token tracking
    - Error handling with retries
    """

    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        system_prompt: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.7,
        batch_client: Any | None = None,
        use_batch_api: bool = False,
        use_cc_sdk_transport: bool = False,
        runtime: AgentRuntime | None = None,
        definition: AgentDefinition | None = None,
    ):
        """
        Initialize the agent.

        Args:
            model: Model to use (e.g., CLAUDE_OPUS_4_5)
            api_key: Anthropic API key (or from environment)
            system_prompt: System prompt to use
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            batch_client: Optional BatchAPIClient for batch mode (50% cost savings)
            use_batch_api: If True, queue requests for batch processing instead of real-time
            use_cc_sdk_transport: If True, route API calls through Claude Code SDK
        """
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.system_prompt = system_prompt or self._default_system_prompt()
        self.api_key = api_key
        self.runtime = runtime
        self.definition = definition or AgentDefinition(
            role=self.agent_type,
            prompt_id=self.agent_type,
        )
        if self.runtime is not None:
            self.runtime.validate(self.definition)

        # CC SDK transport (routes through Claude Code SDK instead of direct API)
        self._use_cc_sdk_transport = use_cc_sdk_transport

        # Batch API support (50% cost savings)
        self.batch_client = batch_client
        self.use_batch_api = use_batch_api and batch_client is not None and runtime is None

        # Initialize async client (required for non-blocking event loop)
        self.client = anthropic.AsyncAnthropic(api_key=api_key)

        # Conversation history (for persistent agents)
        self.messages: list[Message] = []

        # Metrics tracking
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.total_cache_creation_tokens = 0
        self.total_cache_read_tokens = 0
        self.invocation_count = 0
        self._last_runtime_result: AgentResult | None = None

        # Prompt caching - enabled by default for cost savings
        self.use_prompt_caching = True

        # Rate limit event callback (set by orchestrator for GUI notifications)
        self._on_rate_limit: Callable[[dict[str, Any]], None] | None = None

        # Pending batch requests (custom_id -> callback data)
        self._pending_batch_requests: dict[str, dict[str, Any]] = {}

        # Current step context for batch recovery tracking and transcript routing
        self._current_step_id: str | None = None
        self._current_phase: str | None = None
        self._current_project_id: str | None = None
        self._current_subtask_id: str | None = None

    def set_step_context(
        self,
        step_id: str | None,
        phase: str | None = None,
        project_id: str | None = None,
        subtask_id: str | None = None,
    ) -> None:
        """
        Set the current step context for batch recovery tracking and transcript routing.

        Call this before invoking the agent so transcripts are written to the
        correct directory (step/phase/subtask).

        Args:
            step_id: The step ID being processed
            phase: The phase name ('analyze', 'execute', 'review', etc.)
            project_id: The project ID for approval filtering
            subtask_id: The subtask ID within a step (for per-subtask transcripts)
        """
        self._current_step_id = step_id
        self._current_phase = phase
        self._current_subtask_id = subtask_id
        if project_id is not None:
            self._current_project_id = project_id

    def clear_step_context(self) -> None:
        """Clear the step context after processing is complete."""
        self._current_step_id = None
        self._current_phase = None
        self._current_subtask_id = None
        # Note: Don't clear project_id - it stays for the session

    @abstractmethod
    def _default_system_prompt(self) -> str:
        """Return the default system prompt for this agent type."""
        pass

    @property
    @abstractmethod
    def agent_type(self) -> str:
        """Return the agent type identifier."""
        pass

    def _format_messages(self) -> list[dict[str, Any]]:
        """Format messages for the API call."""
        return [{"role": m.role, "content": m.content} for m in self.messages]

    def get_conversation_history(self) -> list[dict[str, Any]]:
        """
        Get the conversation history for persistence/recovery.

        Returns:
            List of message dicts with role and content
        """
        return self._format_messages()

    def restore_conversation_history(self, history: list[dict[str, Any]]) -> None:
        """
        Restore conversation history from persistence.

        Args:
            history: List of message dicts with role and content
        """
        self.messages = [Message(role=m["role"], content=m["content"]) for m in history]

    def _calculate_cost(
        self,
        input_tokens: int,
        output_tokens: int,
        cache_creation_tokens: int = 0,
        cache_read_tokens: int = 0,
    ) -> float:
        """Calculate the cost of an API call with prompt caching."""
        return calculate_cost(
            self.model, input_tokens, output_tokens, cache_creation_tokens, cache_read_tokens
        )

    def _format_system_with_caching(self) -> list[dict[str, Any]] | str:
        """
        Format the system prompt with cache_control for prompt caching.

        Returns system prompt in cacheable format if caching enabled,
        otherwise returns plain string.
        """
        if not self.use_prompt_caching:
            return self.system_prompt

        # Format system prompt with cache_control
        # This caches the entire system prompt (typically 1000+ tokens)
        return [
            {"type": "text", "text": self.system_prompt, "cache_control": {"type": "ephemeral"}}
        ]

    def _format_messages_with_caching(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """
        Format messages with cache_control for the first substantial user message.

        This caches the context/spec that's repeated across multiple file generations
        within the same step.
        """
        if not self.use_prompt_caching or not messages:
            return messages

        # Find the first user message with substantial content (>500 chars)
        # This is typically the builder context/spec that should be cached
        formatted = []
        cached_first_user = False

        for msg in messages:
            if msg.get("role") == "user" and not cached_first_user:
                content = msg.get("content", "")
                # Cache substantial context messages (builder spec, etc.)
                if len(content) > 500:
                    formatted.append(
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "text",
                                    "text": content,
                                    "cache_control": {"type": "ephemeral"},
                                }
                            ],
                        }
                    )
                    cached_first_user = True
                else:
                    formatted.append(msg)
            else:
                formatted.append(msg)

        return formatted

    async def _call_api_via_cc_sdk(
        self,
        messages: list[dict[str, Any]],
    ) -> tuple[str, int, int, int, int]:
        """
        Route API call through Claude Code SDK (CC subscription billing).

        Creates a single-turn SDK session with no tools and max_turns=1,
        producing a clean text response equivalent to a direct API call.
        Conversation history (for persistent agents) is serialized into
        the system prompt.

        Args:
            messages: Messages to send (same format as direct API)

        Returns:
            Tuple of (response_text, input_tokens, output_tokens, cache_creation_tokens, cache_read_tokens)
        """
        import os

        from claude_code_sdk import ClaudeCodeOptions, ResultMessage, query

        # Build system prompt with conversation history for persistent agents
        full_system = self.system_prompt
        if len(messages) > 1:
            # Serialize earlier messages as conversation history in system prompt
            history_parts = ["\n\n## Conversation History\n"]
            for msg in messages[:-1]:
                role = msg.get("role", "unknown")
                content = msg.get("content", "")
                if isinstance(content, list):
                    content = content[0].get("text", "") if content else ""
                label = "User" if role == "user" else "Assistant"
                history_parts.append(f"[{label}]: {content}\n")
            full_system += "\n".join(history_parts)

        # Extract the last user message as the prompt
        last_msg = messages[-1] if messages else {"content": ""}
        user_prompt = last_msg.get("content", "")
        if isinstance(user_prompt, list):
            user_prompt = user_prompt[0].get("text", "") if user_prompt else ""

        # Prepare transcript content
        prompt_for_transcript = user_prompt
        if len(messages) > 1:
            context = "\n--- CONVERSATION HISTORY ---\n"
            for m in messages[:-1]:
                role = m.get("role", "unknown").upper()
                content = m.get("content", "")
                if isinstance(content, list):
                    content = content[0].get("text", "") if content else ""
                if len(content) > 2000:
                    content = content[:2000] + "\n... [truncated]"
                context += f"[{role}]: {content}\n\n"
            context += "--- END HISTORY ---\n\n"
            prompt_for_transcript = context + prompt_for_transcript

        # Build SDK environment (strip API key for subscription auth, allow nested sessions)
        sdk_env: dict[str, str] = {}
        if os.environ.get("ANTHROPIC_API_KEY"):
            sdk_env["ANTHROPIC_API_KEY"] = ""
        if os.environ.get("CLAUDECODE"):
            sdk_env["CLAUDECODE"] = ""

        options = ClaudeCodeOptions(
            max_turns=1,
            system_prompt=full_system,
            model=self.model,
            permission_mode="bypassPermissions",
            allowed_tools=[],
            env=sdk_env,
        )

        result_msg = None
        async for message in query(prompt=user_prompt, options=options):
            if isinstance(message, ResultMessage):
                result_msg = message

        if result_msg is None:
            raise AgentError("CC SDK session ended without a ResultMessage")

        # Extract response text and metrics
        text_content = result_msg.result if result_msg.result else ""
        input_tokens = 0
        output_tokens = 0

        if hasattr(result_msg, "usage") and result_msg.usage:
            usage = result_msg.usage
            if isinstance(usage, dict):
                input_tokens = usage.get("input_tokens", 0)
                output_tokens = usage.get("output_tokens", 0)
            elif hasattr(usage, "input_tokens"):
                input_tokens = usage.input_tokens
                output_tokens = usage.output_tokens

        # Update totals
        self.total_input_tokens += input_tokens
        self.total_output_tokens += output_tokens
        self.invocation_count += 1

        # Log metrics
        logger.info(
            "cc_sdk_transport_response",
            agent_type=self.agent_type,
            model=self.model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            step_id=self._current_step_id,
            cost_usd=getattr(result_msg, "total_cost_usd", None),
            duration_ms=getattr(result_msg, "duration_ms", None),
        )

        # Write per-invocation transcript file
        write_invocation_file(
            agent_type=self.agent_type,
            prompt_content=prompt_for_transcript,
            response_content=text_content,
            step_id=self._current_step_id,
            phase=self._current_phase,
            subtask_id=self._current_subtask_id,
            system_prompt=self.system_prompt if self.invocation_count == 1 else None,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            service_tier="cc_sdk",
        )

        # No cache tokens with SDK transport (per-session only)
        return (text_content, input_tokens, output_tokens, 0, 0)

    async def _call_api(
        self,
        messages: list[dict[str, Any]],
        max_retries: int = 6,
    ) -> tuple[str, int, int, int, int]:
        """
        Make an API call with retries using streaming and prompt caching.

        Uses streaming to support long-running requests with high max_tokens.
        Enables prompt caching for significant cost savings on repeated calls.
        When CC SDK transport is enabled, routes through the SDK instead.

        Args:
            messages: Messages to send
            max_retries: Number of retries on transient failures

        Returns:
            Tuple of (response_text, input_tokens, output_tokens, cache_creation_tokens, cache_read_tokens)
        """
        if self.runtime is not None:
            return await self._call_runtime(messages)

        if self._use_cc_sdk_transport:
            return await self._call_api_via_cc_sdk(messages)

        import asyncio

        last_error: Exception | None = None

        # Prepare prompt content for transcript (built once, written after response)
        prompt_for_transcript = ""
        if messages:
            user_messages = [m for m in messages if m.get("role") == "user"]
            if user_messages:
                last_msg = user_messages[-1]
                if isinstance(last_msg.get("content"), list):
                    prompt_for_transcript = (
                        last_msg["content"][0].get("text", "") if last_msg["content"] else ""
                    )
                else:
                    prompt_for_transcript = last_msg.get("content", "")
                if len(messages) > 1:
                    context = "\n--- CONVERSATION HISTORY ---\n"
                    for m in messages[:-1]:
                        role = m.get("role", "unknown").upper()
                        content = m.get("content", "")
                        if isinstance(content, list):
                            content = content[0].get("text", "") if content else ""
                        if len(content) > 2000:
                            content = content[:2000] + "\n... [truncated]"
                        context += f"[{role}]: {content}\n\n"
                    context += "--- END HISTORY ---\n\n"
                    prompt_for_transcript = context + prompt_for_transcript

        # Format system and messages with caching
        system_param = self._format_system_with_caching()
        cached_messages = self._format_messages_with_caching(messages)

        # Check if approval is required
        approval_manager = get_approval_manager()
        approval_id = None
        if approval_manager:
            estimate = approval_manager.estimate_tokens(
                self.system_prompt,
                messages,
                self.model,
                self.max_tokens,
            )

            if approval_manager.requires_approval(estimate):
                approved, rejection_reason = await approval_manager.request_approval(
                    agent_type=self.agent_type,
                    model=self.model,
                    system_prompt=self.system_prompt,
                    messages=messages,
                    token_estimate=estimate,
                    step_id=self._current_step_id,
                    phase=self._current_phase,
                    project_id=self._current_project_id,
                )

                if not approved:
                    raise AgentError(f"Request rejected: {rejection_reason}")

                # Track approval ID for history
                approval_id = None  # Will be set from the pending request

        for attempt in range(max_retries):
            try:
                # Use streaming to support long-running requests
                text_content = ""
                input_tokens = 0
                output_tokens = 0
                cache_creation_tokens = 0
                cache_read_tokens = 0

                async with self.client.messages.stream(
                    model=self.model,
                    max_tokens=self.max_tokens,
                    temperature=self.temperature,
                    system=system_param,  # type: ignore[arg-type]
                    messages=cached_messages,  # type: ignore[arg-type]
                    service_tier="auto",
                ) as stream:
                    async for text in stream.text_stream:
                        text_content += text

                    # Get final message for usage stats
                    response = await stream.get_final_message()
                    input_tokens = response.usage.input_tokens
                    output_tokens = response.usage.output_tokens

                    # Extract cache metrics if available
                    if hasattr(response.usage, "cache_creation_input_tokens"):
                        cache_creation_tokens = response.usage.cache_creation_input_tokens or 0
                    if hasattr(response.usage, "cache_read_input_tokens"):
                        cache_read_tokens = response.usage.cache_read_input_tokens or 0

                    # Extract service tier
                    service_tier = getattr(response.usage, "service_tier", None)

                    # Check for output truncation
                    if response.stop_reason == "max_tokens":
                        logger.warning(
                            "response_truncated",
                            agent_type=self.agent_type,
                            max_tokens=self.max_tokens,
                            output_tokens=output_tokens,
                            step_id=self._current_step_id,
                        )

                # Update totals
                self.total_input_tokens += input_tokens
                self.total_output_tokens += output_tokens
                self.total_cache_creation_tokens += cache_creation_tokens
                self.total_cache_read_tokens += cache_read_tokens
                self.invocation_count += 1

                # Log cache stats
                if cache_creation_tokens > 0 or cache_read_tokens > 0:
                    logger.info(
                        "prompt_cache_stats",
                        agent_type=self.agent_type,
                        cache_write=cache_creation_tokens,
                        cache_read=cache_read_tokens,
                        input_tokens=input_tokens,
                        step_id=self._current_step_id,
                    )
                elif self.use_prompt_caching and self.invocation_count > 1:
                    # Warn on second+ invocation if no cache activity at all
                    sys_tokens = len(self.system_prompt.split()) * 1.3  # rough estimate
                    logger.warning(
                        "prompt_cache_miss",
                        agent_type=self.agent_type,
                        invocation=self.invocation_count,
                        system_prompt_est_tokens=int(sys_tokens),
                        hint="system prompt may be below 2048-token minimum"
                        if sys_tokens < 2048
                        else "check if prefix changed between calls",
                        step_id=self._current_step_id,
                    )

                # Log service tier and token usage
                effective_input = input_tokens + cache_creation_tokens + cache_read_tokens
                logger.info(
                    "api_response_meta",
                    agent_type=self.agent_type,
                    service_tier=service_tier,
                    input_tokens=effective_input,
                    output_tokens=output_tokens,
                    cache_write=cache_creation_tokens,
                    cache_read=cache_read_tokens,
                    step_id=self._current_step_id,
                )

                # Try to extract priority tier capacity from response headers
                try:
                    raw_response = stream.response  # httpx.Response
                    priority_remaining_in = raw_response.headers.get(
                        "anthropic-priority-input-tokens-remaining"
                    )
                    if priority_remaining_in is not None:
                        logger.info(
                            "priority_tier_capacity",
                            input_remaining=priority_remaining_in,
                            output_remaining=raw_response.headers.get(
                                "anthropic-priority-output-tokens-remaining"
                            ),
                            input_limit=raw_response.headers.get(
                                "anthropic-priority-input-tokens-limit"
                            ),
                            output_limit=raw_response.headers.get(
                                "anthropic-priority-output-tokens-limit"
                            ),
                        )
                except (AttributeError, Exception):
                    pass  # Headers not available in this SDK version

                # Write per-invocation transcript file (prompt + response together)
                write_invocation_file(
                    agent_type=self.agent_type,
                    prompt_content=prompt_for_transcript,
                    response_content=text_content,
                    step_id=self._current_step_id,
                    phase=self._current_phase,
                    subtask_id=self._current_subtask_id,
                    system_prompt=self.system_prompt if self.invocation_count == 1 else None,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    service_tier=service_tier,
                )

                # Record to history if approval manager exists
                if approval_manager:
                    approval_manager.record_completed_request(
                        agent_type=self.agent_type,
                        model=self.model,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        cache_read_tokens=cache_read_tokens,
                        cache_write_tokens=cache_creation_tokens,
                        cost=self._calculate_cost(
                            input_tokens, output_tokens, cache_creation_tokens, cache_read_tokens
                        ),
                        duration_seconds=0,  # Could track this if needed
                        success=True,
                        step_id=self._current_step_id,
                        phase=self._current_phase,
                        approval_id=approval_id,
                    )

                return (
                    text_content,
                    input_tokens,
                    output_tokens,
                    cache_creation_tokens,
                    cache_read_tokens,
                )

            except anthropic.RateLimitError as e:
                last_error = e
                # Rate limits are per-minute, so wait longer
                wait_time = 30 * (attempt + 1)  # 30s, 60s, 90s
                logger.warning(
                    "rate_limit_hit",
                    agent_type=self.agent_type,
                    model=self.model,
                    attempt=attempt + 1,
                    wait_seconds=wait_time,
                    step_id=self._current_step_id,
                    phase=self._current_phase,
                )
                if self._on_rate_limit:
                    self._on_rate_limit(
                        {
                            "agent_type": self.agent_type,
                            "model": self.model,
                            "attempt": attempt + 1,
                            "wait_seconds": wait_time,
                            "step_id": self._current_step_id,
                        }
                    )
                await asyncio.sleep(wait_time)

            except anthropic.APIConnectionError as e:
                last_error = e
                wait_time = (2**attempt) * 1
                await asyncio.sleep(wait_time)

            except anthropic.APIStatusError as e:
                if getattr(e, "status_code", 0) in (529, 503, 500):
                    # Overloaded or server error — retry with longer waits
                    last_error = e
                    wait_time = 30 * (attempt + 1)  # 30s, 60s, 90s, ...
                    logger.warning(
                        "api_server_error",
                        agent_type=self.agent_type,
                        model=self.model,
                        attempt=attempt + 1,
                        max_retries=max_retries,
                        wait_seconds=wait_time,
                        status_code=getattr(e, "status_code", None),
                        step_id=self._current_step_id,
                    )
                    await asyncio.sleep(wait_time)
                else:
                    raise AgentError(f"API call failed: {e}")

            except Exception as e:
                error_str = str(e)
                if "overloaded" in error_str.lower() or "529" in error_str:
                    # Catch overloaded errors that bypass SDK exception hierarchy
                    last_error = e
                    wait_time = 30 * (attempt + 1)  # 30s, 60s, 90s, ...
                    logger.warning(
                        "api_overloaded_fallback",
                        agent_type=self.agent_type,
                        model=self.model,
                        attempt=attempt + 1,
                        max_retries=max_retries,
                        wait_seconds=wait_time,
                        step_id=self._current_step_id,
                    )
                    await asyncio.sleep(wait_time)
                else:
                    raise AgentError(f"API call failed: {e}")

            raise AgentError(f"API call failed after {max_retries} retries: {last_error}")

    async def _call_runtime(
        self,
        messages: list[dict[str, Any]],
    ) -> tuple[str, int, int, int, int]:
        """Invoke the configured provider-neutral runtime."""
        if self.runtime is None:
            raise AgentError("No runtime configured")

        request = AgentRequest(
            definition=self.definition,
            model=self.model,
            system_prompt=self.system_prompt,
            messages=tuple(
                RuntimeMessage(role=message["role"], content=self._message_content(message))
                for message in messages
            ),
            max_tokens=self.max_tokens,
            temperature=self.temperature,
        )
        result = await self.runtime.invoke(request)
        self._record_runtime_result(result)
        write_invocation_file(
            agent_type=self.agent_type,
            prompt_content=request.messages[-1].content if request.messages else "",
            response_content=result.content,
            step_id=self._current_step_id,
            phase=self._current_phase,
            subtask_id=self._current_subtask_id,
            system_prompt=self.system_prompt if self.invocation_count == 1 else None,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            service_tier=self.runtime.name,
        )
        return (
            result.content,
            result.input_tokens,
            result.output_tokens,
            result.cache_creation_tokens,
            result.cache_read_tokens,
        )

    @staticmethod
    def _message_content(message: dict[str, Any]) -> str:
        """Normalize an Anthropic-style message payload to plain text."""
        content = message.get("content", "")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(
                block.get("text", "") for block in content if isinstance(block, dict)
            )
        return str(content)

    def _record_runtime_result(self, result: AgentResult) -> None:
        """Update aggregate counters from a normalized runtime result."""
        self.total_input_tokens += result.input_tokens
        self.total_output_tokens += result.output_tokens
        self.total_cache_creation_tokens += result.cache_creation_tokens
        self.total_cache_read_tokens += result.cache_read_tokens
        self.invocation_count += 1
        self._last_runtime_result = result

    def queue_for_batch(
        self,
        custom_id: str,
        user_message: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """
        Queue a request for batch processing (50% cost savings).

        Instead of making an immediate API call, this adds the request
        to the batch queue. Call submit_batch() to send all queued requests.

        Args:
            custom_id: Unique identifier for matching results
            user_message: The user's message
            metadata: Optional metadata to store with request
        """
        if not self.batch_client:
            raise AgentError("Batch client not configured")

        # Build messages including history
        messages = self._format_messages() + [{"role": "user", "content": user_message}]

        self.batch_client.add_request(
            custom_id=custom_id,
            model=self.model,
            system=self.system_prompt,
            messages=messages,
            max_tokens=self.max_tokens,
            temperature=self.temperature,
            metadata={
                "agent_type": self.agent_type,
                **(metadata or {}),
            },
        )

        # Track pending request (prompt stored for transcript when response arrives)
        self._pending_batch_requests[custom_id] = {
            "user_message": user_message,
            "queued_at": datetime.now().isoformat(),
            "step_id": self._current_step_id,
            "phase": self._current_phase,
            "subtask_id": self._current_subtask_id,
            "system_prompt": self.system_prompt if self.invocation_count == 0 else None,
        }

    def process_batch_result(
        self,
        custom_id: str,
        result: Any,  # BatchResult from batch_api
    ) -> tuple[str, AgentMetrics]:
        """
        Process a result from a completed batch.

        Args:
            custom_id: The request identifier
            result: BatchResult from the batch API

        Returns:
            Tuple of (response_text, metrics)
        """
        pending = self._pending_batch_requests.pop(custom_id, None)

        if result.success:
            # Update metrics
            self.total_input_tokens += result.input_tokens
            self.total_output_tokens += result.output_tokens
            self.invocation_count += 1

            # Add to conversation history if persistent
            if pending:
                self.messages.append(Message(role="user", content=pending["user_message"]))
            self.messages.append(Message(role="assistant", content=result.content))

            # Write per-invocation transcript file (prompt + response)
            write_invocation_file(
                agent_type=self.agent_type,
                prompt_content=pending.get("user_message", "") if pending else "",
                response_content=result.content,
                step_id=pending.get("step_id") if pending else self._current_step_id,
                phase=pending.get("phase") if pending else self._current_phase,
                subtask_id=pending.get("subtask_id") if pending else self._current_subtask_id,
                system_prompt=pending.get("system_prompt") if pending else None,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
            )

            metrics = AgentMetrics(
                agent_type=self.agent_type,
                model=self.model,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                duration_seconds=0,  # Batch doesn't track per-request duration
                cost=self._calculate_cost(result.input_tokens, result.output_tokens),
                success=True,
            )

            return result.content, metrics
        else:
            metrics = AgentMetrics(
                agent_type=self.agent_type,
                model=self.model,
                success=False,
                error=result.error,
            )
            raise AgentError(f"Batch request failed: {result.error}")

    async def invoke(
        self,
        user_message: str,
        step_id: str | None = None,
        phase: str | None = None,
    ) -> tuple[str, AgentMetrics]:
        """
        Invoke the agent with a user message.

        For persistent agents (Builder), this maintains conversation history.
        For ephemeral agents (Reviewers), this is a single turn.

        If batch mode is enabled, uses the Batch API for 50% cost savings.

        Args:
            user_message: The user's message
            step_id: Optional step ID for batch recovery tracking (uses set_step_context if not provided)
            phase: Optional phase name for batch recovery (uses set_step_context if not provided)

        Returns:
            Tuple of (response_text, metrics)
        """
        # Use step context from instance if not provided
        effective_step_id = step_id or self._current_step_id
        effective_phase = phase or self._current_phase

        # Use batch mode if enabled
        if self.use_batch_api:
            return await self._invoke_via_batch(
                user_message, step_id=effective_step_id, phase=effective_phase
            )

        return await self._invoke_streaming(user_message)

    async def _invoke_streaming(self, user_message: str) -> tuple[str, AgentMetrics]:
        """Invoke using the streaming API (real-time) with prompt caching."""
        start_time = datetime.now()

        # Add user message to history
        self.messages.append(Message(role="user", content=user_message))

        # Make API call with caching
        try:
            (
                response,
                input_tokens,
                output_tokens,
                cache_creation,
                cache_read,
            ) = await self._call_api(self._format_messages())

            # Add assistant response to history
            self.messages.append(Message(role="assistant", content=response))

            duration = (datetime.now() - start_time).total_seconds()

            metrics = AgentMetrics(
                agent_type=self.agent_type,
                model=self.model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cache_creation_tokens=cache_creation,
                cache_read_tokens=cache_read,
                duration_seconds=duration,
                cost=self._calculate_cost(input_tokens, output_tokens, cache_creation, cache_read),
                success=True,
                runtime=self.runtime.name if self.runtime is not None else "anthropic",
                trace_id=(
                    self._last_runtime_result.trace_id
                    if self._last_runtime_result is not None
                    else None
                ),
            )

            return response, metrics

        except Exception as e:
            duration = (datetime.now() - start_time).total_seconds()

            metrics = AgentMetrics(
                agent_type=self.agent_type,
                model=self.model,
                duration_seconds=duration,
                success=False,
                error=str(e),
            )

            raise AgentError(str(e))

    async def _invoke_via_batch(
        self,
        user_message: str,
        step_id: str | None = None,
        phase: str | None = None,
    ) -> tuple[str, AgentMetrics]:
        """
        Invoke using the Batch API for 50% cost savings.

        Submits a single-request batch and polls for completion.

        Args:
            user_message: The user's message
            step_id: Optional step ID for batch recovery tracking
            phase: Optional phase name for batch recovery
        """
        import uuid

        if not self.batch_client:
            raise AgentError("Batch client not configured but batch mode is enabled")

        start_time = datetime.now()

        # Check if we have a cached recovered result for this step/phase
        cached_result = self.batch_client.get_recovered_result(step_id, phase)
        if cached_result:
            logger.info(
                "batch_using_cached_result",
                step_id=step_id,
                phase=phase,
                agent_type=self.agent_type,
            )

            # Clear the cache since we're using it
            self.batch_client.clear_recovered_result(step_id, phase)

            # Process the cached result (need a custom_id for process_batch_result)
            custom_id = f"{self.agent_type}-recovered"

            # Add user message to history before processing result
            self.messages.append(Message(role="user", content=user_message))

            # Process the result
            response, metrics = self.process_batch_result(custom_id, cached_result)

            # Batch API has 50% discount
            metrics.cost = metrics.cost * 0.5

            return response, metrics

        custom_id = f"{self.agent_type}-{uuid.uuid4().hex[:8]}"

        # Note: Don't add user message here - queue_for_batch adds it to the
        # messages for the API call, and process_batch_result will add both
        # user and assistant messages to history after we get the result.

        # Queue the request (this builds messages including history)
        self.queue_for_batch(custom_id, user_message)

        try:
            # Submit the batch with step context for recovery
            logger.info(
                "batch_submitting", agent_type=self.agent_type, step_id=step_id, phase=phase
            )
            batch_id = await self.batch_client.submit_batch(
                step_id=step_id,
                phase=phase,
                agent_type=self.agent_type,
            )
            logger.info("batch_submitted", batch_id=batch_id, agent_type=self.agent_type)

            # Wait for results
            def on_progress(batch: Any) -> None:
                logger.info("batch_status", batch_id=batch_id, status=batch.status.value)

            results = await self.batch_client.wait_for_results(
                batch_id,
                poll_interval=30.0,  # Poll every 30 seconds
                timeout=86400.0,  # 24 hour timeout (batches can take up to 24h)
                on_progress=on_progress,
            )
            logger.info("batch_results_received", batch_id=batch_id, agent_type=self.agent_type)

            # Get our result
            result = results.get(custom_id)
            if not result:
                raise AgentError(f"No result for request {custom_id}")

            # Process the result
            response, metrics = self.process_batch_result(custom_id, result)

            # Batch API has 50% discount
            metrics.cost = metrics.cost * 0.5

            # Clear pending batch tracking since we completed successfully
            batch_obj = self.batch_client._batches.get(batch_id)
            if batch_obj and batch_obj.api_batch_id:
                self.batch_client.clear_pending_batch(batch_obj.api_batch_id)

            return response, metrics

        except Exception as e:
            duration = (datetime.now() - start_time).total_seconds()

            metrics = AgentMetrics(
                agent_type=self.agent_type,
                model=self.model,
                duration_seconds=duration,
                success=False,
                error=str(e),
            )

            raise AgentError(f"Batch invocation failed: {e}")

    async def invoke_batch_parallel(
        self,
        requests: list[tuple[str, str]],  # List of (identifier, prompt)
        step_id: str | None = None,
        phase: str | None = None,
    ) -> dict[str, tuple[str, AgentMetrics]]:
        """
        Invoke multiple requests in parallel using the Batch API.

        This is more cost-efficient than sequential invokes when generating
        multiple independent outputs (e.g., multiple files in a sub-task).

        Args:
            requests: List of (identifier, prompt) tuples
            step_id: Optional step ID for batch recovery tracking
            phase: Optional phase name for batch recovery

        Returns:
            Dict mapping identifier to (response_text, metrics)

        Raises:
            AgentError: If batch mode is not enabled or batch fails
        """
        import uuid

        if not self.batch_client:
            raise AgentError("Batch client not configured - cannot use parallel batching")

        if not requests:
            return {}

        # If only one request, use regular invoke
        if len(requests) == 1:
            identifier, prompt = requests[0]
            response, metrics = await self.invoke(prompt, step_id=step_id, phase=phase)
            return {identifier: (response, metrics)}

        start_time = datetime.now()

        # Generate custom IDs and queue all requests
        custom_id_map = {}  # custom_id -> identifier
        for identifier, prompt in requests:
            custom_id = f"{self.agent_type}-{identifier}-{uuid.uuid4().hex[:6]}"
            custom_id_map[custom_id] = identifier

            # Build messages for this request (without modifying conversation history)
            messages = self._format_messages() + [{"role": "user", "content": prompt}]

            self.batch_client.add_request(
                custom_id=custom_id,
                model=self.model,
                system=self.system_prompt,
                messages=messages,
                max_tokens=self.max_tokens,
                temperature=self.temperature,
                metadata={
                    "agent_type": self.agent_type,
                    "identifier": identifier,
                },
            )

        try:
            # Submit the batch
            logger.info(
                "batch_parallel_submitting",
                agent_type=self.agent_type,
                request_count=len(requests),
                step_id=step_id,
                phase=phase,
            )
            batch_id = await self.batch_client.submit_batch(
                step_id=step_id,
                phase=f"{phase}_parallel" if phase else "parallel",
                agent_type=self.agent_type,
            )
            logger.info("batch_parallel_submitted", batch_id=batch_id, request_count=len(requests))

            # Wait for results
            def on_progress(batch: Any) -> None:
                logger.debug("batch_parallel_status", batch_id=batch_id, status=batch.status.value)

            results = await self.batch_client.wait_for_results(
                batch_id,
                poll_interval=30.0,
                timeout=86400.0,  # 24 hour timeout
                on_progress=on_progress,
            )
            logger.info(
                "batch_parallel_results_received", batch_id=batch_id, result_count=len(results)
            )

            # Process results and map back to identifiers
            output: dict[str, tuple[str, AgentMetrics]] = {}
            total_input_tokens = 0
            total_output_tokens = 0

            for custom_id, result in results.items():
                id_lookup = custom_id_map.get(custom_id)
                if not id_lookup:
                    continue
                identifier = id_lookup

                if result.success:
                    total_input_tokens += result.input_tokens
                    total_output_tokens += result.output_tokens

                    # Create per-request metrics (with 50% batch discount)
                    metrics = AgentMetrics(
                        agent_type=self.agent_type,
                        model=self.model,
                        input_tokens=result.input_tokens,
                        output_tokens=result.output_tokens,
                        duration_seconds=0,
                        cost=self._calculate_cost(result.input_tokens, result.output_tokens) * 0.5,
                        success=True,
                    )
                    output[identifier] = (result.content, metrics)
                else:
                    # Include failed results with error
                    metrics = AgentMetrics(
                        agent_type=self.agent_type,
                        model=self.model,
                        success=False,
                        error=result.error,
                    )
                    output[identifier] = ("", metrics)
                    logger.warning(
                        "batch_parallel_request_failed", identifier=identifier, error=result.error
                    )

            # Update agent totals
            self.total_input_tokens += total_input_tokens
            self.total_output_tokens += total_output_tokens
            self.invocation_count += len(requests)

            # Clear pending batch tracking
            batch_obj = self.batch_client._batches.get(batch_id)
            if batch_obj and batch_obj.api_batch_id:
                self.batch_client.clear_pending_batch(batch_obj.api_batch_id)

            return output

        except Exception as e:
            duration = (datetime.now() - start_time).total_seconds()
            logger.error("batch_parallel_failed", error=str(e), request_count=len(requests))
            raise AgentError(f"Batch parallel invocation failed: {e}")

    def reset_conversation(self) -> None:
        """Reset the conversation history (for persistent agents)."""
        self.messages = []

    def condense_last_exchange(
        self,
        user_summary: str | None = None,
        assistant_summary: str | None = None,
    ) -> None:
        """Replace the last user/assistant exchange with compact summaries.

        After an invoke() call, the full user prompt and assistant response
        are stored in self.messages. For long prompts (CI output, full file
        contents, spec text), the original content is no longer needed — only
        a compact summary needs to persist for conversation continuity.

        Args:
            user_summary: If provided, replaces the last user message content.
                         If None, user message is left unchanged.
            assistant_summary: If provided, replaces the last assistant message
                              content. If None, assistant message is left unchanged.
        """
        if not self.messages:
            return

        if user_summary is not None:
            # Find the last user message
            for i in range(len(self.messages) - 1, -1, -1):
                if self.messages[i].role == "user":
                    self.messages[i] = Message(role="user", content=user_summary)
                    break

        if assistant_summary is not None:
            # Find the last assistant message
            for i in range(len(self.messages) - 1, -1, -1):
                if self.messages[i].role == "assistant":
                    self.messages[i] = Message(role="assistant", content=assistant_summary)
                    break

    def get_conversation_summary(self) -> str:
        """Get a summary of the conversation history."""
        lines = []
        for msg in self.messages:
            prefix = "User: " if msg.role == "user" else "Assistant: "
            # Truncate long messages
            content = msg.content[:200] + "..." if len(msg.content) > 200 else msg.content
            lines.append(f"{prefix}{content}")
        return "\n".join(lines)

    def get_total_cost(self) -> float:
        """Get the total cost of all invocations."""
        return self._calculate_cost(self.total_input_tokens, self.total_output_tokens)

    def get_metrics_summary(self) -> dict[str, Any]:
        """Get a summary of agent metrics."""
        return {
            "agent_type": self.agent_type,
            "model": self.model,
            "invocations": self.invocation_count,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "total_cost": self.get_total_cost(),
            "messages": len(self.messages),
        }

    @classmethod
    def load_prompt_from_file(cls, prompt_path: Path) -> str:
        """Load a system prompt from a file."""
        if not prompt_path.exists():
            raise AgentError(f"Prompt file not found: {prompt_path}")
        return prompt_path.read_text()

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """
        Parse a JSON response from the agent.

        Handles cases where the JSON is wrapped in markdown code blocks.
        """
        text = response.strip()

        # Remove markdown code blocks if present
        if text.startswith("```json"):
            text = text[7:]
        elif text.startswith("```"):
            text = text[3:]

        if text.endswith("```"):
            text = text[:-3]

        text = text.strip()

        try:
            result: dict[str, Any] = json.loads(text)
            return result
        except json.JSONDecodeError as e:
            raise AgentError(f"Failed to parse JSON response: {e}\nResponse: {text[:500]}")

    def _extract_code_blocks(self, response: str) -> list[tuple[str, str]]:
        """
        Extract code blocks from a response.

        Returns:
            List of (language, code) tuples
        """
        import re

        blocks = []
        pattern = r"```(\w*)\n(.*?)```"

        for match in re.finditer(pattern, response, re.DOTALL):
            language = match.group(1) or "text"
            code = match.group(2).strip()
            blocks.append((language, code))

        return blocks


class EphemeralAgent(Agent):
    """
    Base class for ephemeral agents (fresh instance per evaluation).

    Used by: Spec Reviewer, Code Reviewer
    """

    async def evaluate(self, context: Any) -> Any:
        """
        Perform a single evaluation.

        This method should be overridden by subclasses.
        """
        raise NotImplementedError("Subclasses must implement evaluate()")

    async def invoke(
        self,
        user_message: str,
        step_id: str | None = None,
        phase: str | None = None,
    ) -> tuple[str, AgentMetrics]:
        """Override to ensure fresh state for each invocation."""
        # Clear history for ephemeral agents
        self.messages = []
        # Use batch or streaming based on configuration
        if self.use_batch_api:
            return await self._invoke_via_batch(user_message, step_id=step_id, phase=phase)
        return await self._invoke_streaming(user_message)


class PersistentAgent(Agent):
    """
    Base class for persistent agents (maintain state across steps).

    Used by: Builder Agent, Spec Manager
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.step_count = 0

    async def execute_step(self, context: Any) -> Any:
        """
        Execute a build step.

        This method should be overridden by subclasses.
        """
        raise NotImplementedError("Subclasses must implement execute_step()")

    def checkpoint_state(self) -> dict[str, Any]:
        """Create a checkpoint of the agent's state."""
        return {
            "messages": [{"role": m.role, "content": m.content} for m in self.messages],
            "step_count": self.step_count,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
        }

    def restore_state(self, checkpoint: dict[str, Any]) -> None:
        """Restore the agent's state from a checkpoint."""
        self.messages = [
            Message(role=m["role"], content=m["content"]) for m in checkpoint.get("messages", [])
        ]
        self.step_count = checkpoint.get("step_count", 0)
        self.total_input_tokens = checkpoint.get("total_input_tokens", 0)
        self.total_output_tokens = checkpoint.get("total_output_tokens", 0)
