"""
Base Agent class for Feud VDD Framework.

Provides common functionality for all agents including:
- API communication with Claude
- Token tracking
- Error handling
- Message formatting
"""

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import anthropic

from feud.core.config import get_model_pricing, calculate_cost, CLAUDE_OPUS_4_5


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
    duration_seconds: float = 0.0
    cost: float = 0.0
    success: bool = True
    error: Optional[str] = None


@dataclass
class Message:
    """A message in the conversation."""
    role: str  # "user" or "assistant"
    content: str


class Agent(ABC):
    """
    Base class for all Feud agents.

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
        api_key: Optional[str] = None,
        system_prompt: Optional[str] = None,
        max_tokens: int = 4096,
        temperature: float = 0.7,
        batch_client: Optional[Any] = None,
        use_batch_api: bool = False,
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
        """
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.system_prompt = system_prompt or self._default_system_prompt()
        self.api_key = api_key

        # Batch API support (50% cost savings)
        self.batch_client = batch_client
        self.use_batch_api = use_batch_api and batch_client is not None

        # Initialize async client (required for non-blocking event loop)
        self.client = anthropic.AsyncAnthropic(api_key=api_key)

        # Conversation history (for persistent agents)
        self.messages: list[Message] = []

        # Metrics tracking
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.invocation_count = 0

        # Pending batch requests (custom_id -> callback data)
        self._pending_batch_requests: dict[str, dict] = {}

    @abstractmethod
    def _default_system_prompt(self) -> str:
        """Return the default system prompt for this agent type."""
        pass

    @property
    @abstractmethod
    def agent_type(self) -> str:
        """Return the agent type identifier."""
        pass

    def _format_messages(self) -> list[dict]:
        """Format messages for the API call."""
        return [
            {"role": m.role, "content": m.content}
            for m in self.messages
        ]

    def _calculate_cost(self, input_tokens: int, output_tokens: int) -> float:
        """Calculate the cost of an API call."""
        return calculate_cost(self.model, input_tokens, output_tokens)

    async def _call_api(
        self,
        messages: list[dict],
        max_retries: int = 3,
    ) -> tuple[str, int, int]:
        """
        Make an API call with retries using streaming.

        Uses streaming to support long-running requests with high max_tokens.

        Args:
            messages: Messages to send
            max_retries: Number of retries on transient failures

        Returns:
            Tuple of (response_text, input_tokens, output_tokens)
        """
        import asyncio

        last_error = None

        for attempt in range(max_retries):
            try:
                # Use streaming to support long-running requests
                text_content = ""
                input_tokens = 0
                output_tokens = 0

                async with self.client.messages.stream(
                    model=self.model,
                    max_tokens=self.max_tokens,
                    temperature=self.temperature,
                    system=self.system_prompt,
                    messages=messages,
                ) as stream:
                    async for text in stream.text_stream:
                        text_content += text

                    # Get final message for usage stats
                    response = await stream.get_final_message()
                    input_tokens = response.usage.input_tokens
                    output_tokens = response.usage.output_tokens

                # Update totals
                self.total_input_tokens += input_tokens
                self.total_output_tokens += output_tokens
                self.invocation_count += 1

                return text_content, input_tokens, output_tokens

            except anthropic.RateLimitError as e:
                last_error = e
                # Exponential backoff
                wait_time = (2 ** attempt) * 1
                await asyncio.sleep(wait_time)

            except anthropic.APIConnectionError as e:
                last_error = e
                wait_time = (2 ** attempt) * 1
                await asyncio.sleep(wait_time)

            except Exception as e:
                raise AgentError(f"API call failed: {e}")

        raise AgentError(f"API call failed after {max_retries} retries: {last_error}")

    def queue_for_batch(
        self,
        custom_id: str,
        user_message: str,
        metadata: Optional[dict] = None,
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

        # Track pending request
        self._pending_batch_requests[custom_id] = {
            "user_message": user_message,
            "queued_at": datetime.now().isoformat(),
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

    async def invoke(self, user_message: str) -> tuple[str, AgentMetrics]:
        """
        Invoke the agent with a user message.

        For persistent agents (Builder), this maintains conversation history.
        For ephemeral agents (Adversaries), this is a single turn.

        If batch mode is enabled, uses the Batch API for 50% cost savings.

        Args:
            user_message: The user's message

        Returns:
            Tuple of (response_text, metrics)
        """
        # Use batch mode if enabled
        if self.use_batch_api:
            return await self._invoke_via_batch(user_message)

        return await self._invoke_streaming(user_message)

    async def _invoke_streaming(self, user_message: str) -> tuple[str, AgentMetrics]:
        """Invoke using the streaming API (real-time)."""
        start_time = datetime.now()

        # Add user message to history
        self.messages.append(Message(role="user", content=user_message))

        # Make API call
        try:
            response, input_tokens, output_tokens = await self._call_api(
                self._format_messages()
            )

            # Add assistant response to history
            self.messages.append(Message(role="assistant", content=response))

            duration = (datetime.now() - start_time).total_seconds()

            metrics = AgentMetrics(
                agent_type=self.agent_type,
                model=self.model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                duration_seconds=duration,
                cost=self._calculate_cost(input_tokens, output_tokens),
                success=True,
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

    async def _invoke_via_batch(self, user_message: str) -> tuple[str, AgentMetrics]:
        """
        Invoke using the Batch API for 50% cost savings.

        Submits a single-request batch and polls for completion.
        """
        import uuid

        if not self.batch_client:
            raise AgentError("Batch client not configured but batch mode is enabled")

        start_time = datetime.now()
        custom_id = f"{self.agent_type}-{uuid.uuid4().hex[:8]}"

        # Note: Don't add user message here - queue_for_batch adds it to the
        # messages for the API call, and process_batch_result will add both
        # user and assistant messages to history after we get the result.

        # Queue the request (this builds messages including history)
        self.queue_for_batch(custom_id, user_message)

        try:
            # Submit the batch
            batch_id = await self.batch_client.submit_batch()

            # Wait for results (single request should complete quickly)
            results = await self.batch_client.wait_for_results(
                batch_id,
                poll_interval=5.0,  # Poll every 5 seconds
                timeout=600.0,  # 10 minute timeout
            )

            # Get our result
            result = results.get(custom_id)
            if not result:
                raise AgentError(f"No result for request {custom_id}")

            # Process the result
            response, metrics = self.process_batch_result(custom_id, result)

            # Batch API has 50% discount
            metrics.cost = metrics.cost * 0.5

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

    def reset_conversation(self) -> None:
        """Reset the conversation history (for persistent agents)."""
        self.messages = []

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

    def get_metrics_summary(self) -> dict:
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

    def _parse_json_response(self, response: str) -> dict:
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
            return json.loads(text)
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

    Used by: Spec Adversary, Code Adversary
    """

    async def evaluate(self, context: Any) -> Any:
        """
        Perform a single evaluation.

        This method should be overridden by subclasses.
        """
        raise NotImplementedError("Subclasses must implement evaluate()")

    async def invoke(self, user_message: str) -> tuple[str, AgentMetrics]:
        """Override to ensure fresh state for each invocation."""
        # Clear history for ephemeral agents
        self.messages = []
        # Use batch or streaming based on configuration
        if self.use_batch_api:
            return await self._invoke_via_batch(user_message)
        return await self._invoke_streaming(user_message)


class PersistentAgent(Agent):
    """
    Base class for persistent agents (maintain state across steps).

    Used by: Builder Agent, Spec Manager
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.step_count = 0

    async def execute_step(self, context: Any) -> Any:
        """
        Execute a build step.

        This method should be overridden by subclasses.
        """
        raise NotImplementedError("Subclasses must implement execute_step()")

    def checkpoint_state(self) -> dict:
        """Create a checkpoint of the agent's state."""
        return {
            "messages": [
                {"role": m.role, "content": m.content}
                for m in self.messages
            ],
            "step_count": self.step_count,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
        }

    def restore_state(self, checkpoint: dict) -> None:
        """Restore the agent's state from a checkpoint."""
        self.messages = [
            Message(role=m["role"], content=m["content"])
            for m in checkpoint.get("messages", [])
        ]
        self.step_count = checkpoint.get("step_count", 0)
        self.total_input_tokens = checkpoint.get("total_input_tokens", 0)
        self.total_output_tokens = checkpoint.get("total_output_tokens", 0)
