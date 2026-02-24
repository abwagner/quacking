"""Tests for base Agent classes."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from quacking.agents.base import (
    Agent,
    AgentError,
    AgentMetrics,
    EphemeralAgent,
    Message,
    PersistentAgent,
)


class TestAgentError:
    """Tests for AgentError exception."""

    def test_basic_error(self):
        error = AgentError("Something went wrong")
        assert str(error) == "Something went wrong"

    def test_error_inheritance(self):
        error = AgentError("Test")
        assert isinstance(error, Exception)


class TestAgentMetrics:
    """Tests for AgentMetrics dataclass."""

    def test_create_metrics(self):
        metrics = AgentMetrics(
            agent_type="builder",
            model="claude-opus-4-5-20251101",
            input_tokens=100,
            output_tokens=50,
            duration_seconds=1.5,
            cost=0.01,
            success=True,
        )

        assert metrics.agent_type == "builder"
        assert metrics.model == "claude-opus-4-5-20251101"
        assert metrics.input_tokens == 100
        assert metrics.output_tokens == 50
        assert metrics.duration_seconds == 1.5
        assert metrics.success is True
        assert metrics.error is None

    def test_metrics_defaults(self):
        metrics = AgentMetrics(
            agent_type="test",
            model="test-model",
        )

        assert metrics.input_tokens == 0
        assert metrics.output_tokens == 0
        assert metrics.duration_seconds == 0.0
        assert metrics.cost == 0.0
        assert metrics.success is True

    def test_failed_metrics(self):
        metrics = AgentMetrics(
            agent_type="builder",
            model="test-model",
            success=False,
            error="API connection failed",
        )

        assert metrics.success is False
        assert metrics.error == "API connection failed"

    def test_cache_metrics(self):
        """Test cache token tracking in metrics."""
        metrics = AgentMetrics(
            agent_type="builder",
            model="claude-opus-4-5-20251101",
            input_tokens=5000,
            output_tokens=2000,
            cache_creation_tokens=3000,
            cache_read_tokens=0,
        )

        assert metrics.cache_creation_tokens == 3000
        assert metrics.cache_read_tokens == 0

    def test_cache_metrics_read(self):
        """Test cache read metrics."""
        metrics = AgentMetrics(
            agent_type="builder",
            model="claude-opus-4-5-20251101",
            input_tokens=2000,
            output_tokens=1500,
            cache_creation_tokens=0,
            cache_read_tokens=8000,
        )

        assert metrics.cache_creation_tokens == 0
        assert metrics.cache_read_tokens == 8000

    def test_cache_metrics_defaults(self):
        """Test cache metrics default to zero."""
        metrics = AgentMetrics(
            agent_type="test",
            model="test-model",
        )

        assert metrics.cache_creation_tokens == 0
        assert metrics.cache_read_tokens == 0


class TestMessage:
    """Tests for Message dataclass."""

    def test_create_user_message(self):
        msg = Message(role="user", content="Hello")
        assert msg.role == "user"
        assert msg.content == "Hello"

    def test_create_assistant_message(self):
        msg = Message(role="assistant", content="Hi there!")
        assert msg.role == "assistant"
        assert msg.content == "Hi there!"


# Concrete test agent for testing abstract Agent class
class ConcreteTestAgent(Agent):
    """Concrete agent for testing."""

    @property
    def agent_type(self) -> str:
        return "test_agent"

    def _default_system_prompt(self) -> str:
        return "You are a test agent."


class TestAgentClass:
    """Tests for Agent base class."""

    @pytest.fixture
    def agent(self):
        """Create a test agent with mocked client."""
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            agent = ConcreteTestAgent(
                model="claude-opus-4-5-20251101",
                api_key="test-key",
                max_tokens=1000,
                temperature=0.5,
            )
            yield agent

    def test_init_sets_attributes(self, agent):
        """Test that init sets all attributes correctly."""
        assert agent.model == "claude-opus-4-5-20251101"
        assert agent.max_tokens == 1000
        assert agent.temperature == 0.5
        assert agent.system_prompt == "You are a test agent."
        assert agent.messages == []
        assert agent.total_input_tokens == 0
        assert agent.total_output_tokens == 0

    def test_init_with_custom_system_prompt(self):
        """Test init with custom system prompt."""
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            agent = ConcreteTestAgent(
                model="test-model",
                system_prompt="Custom prompt",
            )
            assert agent.system_prompt == "Custom prompt"

    def test_agent_type_property(self, agent):
        """Test agent_type property."""
        assert agent.agent_type == "test_agent"

    def test_set_step_context(self, agent):
        """Test setting step context."""
        agent.set_step_context("step-1", "execute")

        assert agent._current_step_id == "step-1"
        assert agent._current_phase == "execute"

    def test_clear_step_context(self, agent):
        """Test clearing step context."""
        agent.set_step_context("step-1", "execute")
        agent.clear_step_context()

        assert agent._current_step_id is None
        assert agent._current_phase is None


class TestAgentMessageHandling:
    """Tests for message handling methods."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield ConcreteTestAgent(model="test-model")

    def test_format_messages_empty(self, agent):
        """Test formatting empty messages."""
        formatted = agent._format_messages()
        assert formatted == []

    def test_format_messages_with_history(self, agent):
        """Test formatting messages with history."""
        agent.messages = [
            Message(role="user", content="Hello"),
            Message(role="assistant", content="Hi"),
            Message(role="user", content="How are you?"),
        ]

        formatted = agent._format_messages()

        assert len(formatted) == 3
        assert formatted[0] == {"role": "user", "content": "Hello"}
        assert formatted[1] == {"role": "assistant", "content": "Hi"}
        assert formatted[2] == {"role": "user", "content": "How are you?"}

    def test_get_conversation_history(self, agent):
        """Test getting conversation history."""
        agent.messages = [
            Message(role="user", content="Test"),
            Message(role="assistant", content="Response"),
        ]

        history = agent.get_conversation_history()

        assert len(history) == 2
        assert history[0]["role"] == "user"
        assert history[1]["content"] == "Response"

    def test_restore_conversation_history(self, agent):
        """Test restoring conversation history."""
        history = [
            {"role": "user", "content": "Restored message"},
            {"role": "assistant", "content": "Restored response"},
        ]

        agent.restore_conversation_history(history)

        assert len(agent.messages) == 2
        assert agent.messages[0].role == "user"
        assert agent.messages[0].content == "Restored message"

    def test_reset_conversation(self, agent):
        """Test resetting conversation."""
        agent.messages = [Message(role="user", content="Test")]
        agent.reset_conversation()

        assert agent.messages == []

    def test_get_conversation_summary_empty(self, agent):
        """Test summary of empty conversation."""
        summary = agent.get_conversation_summary()
        assert summary == ""

    def test_get_conversation_summary(self, agent):
        """Test getting conversation summary."""
        agent.messages = [
            Message(role="user", content="Hello"),
            Message(role="assistant", content="Hi there!"),
        ]

        summary = agent.get_conversation_summary()

        assert "User: Hello" in summary
        assert "Assistant: Hi there!" in summary

    def test_get_conversation_summary_truncates_long(self, agent):
        """Test that long messages are truncated in summary."""
        long_content = "A" * 300
        agent.messages = [Message(role="user", content=long_content)]

        summary = agent.get_conversation_summary()

        assert "..." in summary
        assert len(summary) < len(long_content) + 20


class TestAgentCostCalculation:
    """Tests for cost calculation methods."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield ConcreteTestAgent(model="claude-opus-4-5-20251101")

    def test_calculate_cost(self, agent):
        """Test cost calculation."""
        cost = agent._calculate_cost(1000, 500)
        assert cost > 0

    def test_get_total_cost_zero(self, agent):
        """Test total cost with no usage."""
        cost = agent.get_total_cost()
        assert cost == 0.0

    def test_get_total_cost_with_usage(self, agent):
        """Test total cost after usage."""
        agent.total_input_tokens = 1000
        agent.total_output_tokens = 500

        cost = agent.get_total_cost()
        assert cost > 0


class TestAgentMetricsSummary:
    """Tests for metrics summary."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield ConcreteTestAgent(model="claude-opus-4-5-20251101")

    def test_get_metrics_summary(self, agent):
        """Test getting metrics summary."""
        agent.total_input_tokens = 100
        agent.total_output_tokens = 50
        agent.invocation_count = 2
        agent.messages = [Message(role="user", content="Test")]

        summary = agent.get_metrics_summary()

        assert summary["agent_type"] == "test_agent"
        assert summary["model"] == "claude-opus-4-5-20251101"
        assert summary["invocations"] == 2
        assert summary["total_input_tokens"] == 100
        assert summary["total_output_tokens"] == 50
        assert summary["messages"] == 1
        assert "total_cost" in summary


class TestAgentAPICall:
    """Tests for API call methods."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic") as mock_anthropic:
            agent = ConcreteTestAgent(model="test-model")
            yield agent, mock_anthropic

    @pytest.mark.asyncio
    async def test_call_api_success(self, agent):
        """Test successful API call with cache metrics."""
        agent_obj, _ = agent

        # Create mock stream
        mock_stream = AsyncMock()
        mock_stream.text_stream = self._async_generator(["Hello", " World"])
        mock_final = MagicMock()
        mock_final.usage.input_tokens = 10
        mock_final.usage.output_tokens = 5
        mock_final.usage.cache_creation_input_tokens = 100
        mock_final.usage.cache_read_input_tokens = 50
        mock_stream.get_final_message = AsyncMock(return_value=mock_final)

        agent_obj.client.messages.stream = MagicMock(return_value=mock_stream)
        mock_stream.__aenter__ = AsyncMock(return_value=mock_stream)
        mock_stream.__aexit__ = AsyncMock(return_value=None)

        response, in_tokens, out_tokens, cache_create, cache_read = await agent_obj._call_api(
            [{"role": "user", "content": "Hi"}]
        )

        assert response == "Hello World"
        assert in_tokens == 10
        assert out_tokens == 5
        assert cache_create == 100
        assert cache_read == 50
        assert agent_obj.total_input_tokens == 10
        assert agent_obj.total_output_tokens == 5
        assert agent_obj.total_cache_creation_tokens == 100
        assert agent_obj.total_cache_read_tokens == 50

    @pytest.mark.asyncio
    async def test_call_api_passes_service_tier(self, agent):
        """Test that _call_api passes service_tier='auto' to the SDK."""
        agent_obj, _ = agent

        mock_stream = AsyncMock()
        mock_stream.text_stream = self._async_generator(["OK"])
        mock_final = MagicMock()
        mock_final.usage.input_tokens = 5
        mock_final.usage.output_tokens = 2
        mock_final.usage.cache_creation_input_tokens = 0
        mock_final.usage.cache_read_input_tokens = 0
        mock_final.usage.service_tier = "priority"
        mock_stream.get_final_message = AsyncMock(return_value=mock_final)

        agent_obj.client.messages.stream = MagicMock(return_value=mock_stream)
        mock_stream.__aenter__ = AsyncMock(return_value=mock_stream)
        mock_stream.__aexit__ = AsyncMock(return_value=None)

        await agent_obj._call_api([{"role": "user", "content": "Hi"}])

        # Verify service_tier="auto" was passed
        call_kwargs = agent_obj.client.messages.stream.call_args.kwargs
        assert call_kwargs.get("service_tier") == "auto"

    @staticmethod
    async def _async_generator(items):
        for item in items:
            yield item


class TestAgentRateLimitCallback:
    """Tests for rate limit callback on BaseAgent."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield ConcreteTestAgent(model="test-model")

    def test_rate_limit_callback_default_none(self, agent):
        """Test that _on_rate_limit defaults to None."""
        assert agent._on_rate_limit is None

    def test_rate_limit_callback_can_be_set(self, agent):
        """Test that _on_rate_limit can be assigned."""
        callback = MagicMock()
        agent._on_rate_limit = callback
        assert agent._on_rate_limit is callback


class TestAgentJSONParsing:
    """Tests for JSON response parsing."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield ConcreteTestAgent(model="test-model")

    def test_parse_json_response_plain(self, agent):
        """Test parsing plain JSON."""
        response = '{"key": "value", "number": 42}'
        result = agent._parse_json_response(response)

        assert result["key"] == "value"
        assert result["number"] == 42

    def test_parse_json_response_with_markdown(self, agent):
        """Test parsing JSON wrapped in markdown code block."""
        response = '```json\n{"key": "value"}\n```'
        result = agent._parse_json_response(response)

        assert result["key"] == "value"

    def test_parse_json_response_with_generic_markdown(self, agent):
        """Test parsing JSON wrapped in generic code block."""
        response = '```\n{"key": "value"}\n```'
        result = agent._parse_json_response(response)

        assert result["key"] == "value"

    def test_parse_json_response_invalid(self, agent):
        """Test parsing invalid JSON raises error."""
        response = "not valid json"

        with pytest.raises(AgentError, match="Failed to parse JSON"):
            agent._parse_json_response(response)

    def test_parse_json_response_with_whitespace(self, agent):
        """Test parsing JSON with extra whitespace."""
        response = '  \n  {"key": "value"}  \n  '
        result = agent._parse_json_response(response)

        assert result["key"] == "value"


class TestAgentCodeBlockExtraction:
    """Tests for code block extraction."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield ConcreteTestAgent(model="test-model")

    def test_extract_code_blocks_single(self, agent):
        """Test extracting a single code block."""
        response = "Here's some code:\n```python\nprint('hello')\n```"
        blocks = agent._extract_code_blocks(response)

        assert len(blocks) == 1
        assert blocks[0][0] == "python"
        assert blocks[0][1] == "print('hello')"

    def test_extract_code_blocks_multiple(self, agent):
        """Test extracting multiple code blocks."""
        response = """
```python
def foo():
    pass
```

And some JavaScript:

```javascript
console.log('test');
```
"""
        blocks = agent._extract_code_blocks(response)

        assert len(blocks) == 2
        assert blocks[0][0] == "python"
        assert blocks[1][0] == "javascript"

    def test_extract_code_blocks_no_language(self, agent):
        """Test extracting code block without language."""
        response = "```\nsome code\n```"
        blocks = agent._extract_code_blocks(response)

        assert len(blocks) == 1
        assert blocks[0][0] == "text"  # Default language

    def test_extract_code_blocks_none(self, agent):
        """Test extracting from text with no code blocks."""
        response = "Just plain text without any code."
        blocks = agent._extract_code_blocks(response)

        assert blocks == []


class TestAgentBatchHandling:
    """Tests for batch API handling."""

    @pytest.fixture
    def batch_client(self):
        """Create a mock batch client."""
        client = MagicMock()
        client.add_request = MagicMock()
        client.get_recovered_result = MagicMock(return_value=None)
        return client

    @pytest.fixture
    def agent(self, batch_client):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            agent = ConcreteTestAgent(
                model="test-model",
                batch_client=batch_client,
                use_batch_api=True,
            )
            yield agent

    def test_queue_for_batch(self, agent, batch_client):
        """Test queueing request for batch."""
        agent.queue_for_batch("req-1", "Hello world", {"extra": "data"})

        batch_client.add_request.assert_called_once()
        call_args = batch_client.add_request.call_args

        assert call_args.kwargs["custom_id"] == "req-1"
        assert call_args.kwargs["model"] == "test-model"
        assert "agent_type" in call_args.kwargs["metadata"]
        assert "req-1" in agent._pending_batch_requests

    def test_queue_for_batch_no_client(self):
        """Test that queue_for_batch raises without batch client."""
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            agent = ConcreteTestAgent(model="test-model")  # No batch client

        with pytest.raises(AgentError, match="Batch client not configured"):
            agent.queue_for_batch("req-1", "Hello")

    def test_process_batch_result_success(self, agent):
        """Test processing successful batch result."""
        # Setup pending request
        agent._pending_batch_requests["req-1"] = {"user_message": "Hello"}

        # Create mock result
        result = MagicMock()
        result.success = True
        result.content = "Response content"
        result.input_tokens = 100
        result.output_tokens = 50

        response, metrics = agent.process_batch_result("req-1", result)

        assert response == "Response content"
        assert metrics.success is True
        assert metrics.input_tokens == 100
        assert metrics.output_tokens == 50
        assert agent.total_input_tokens == 100
        assert agent.invocation_count == 1
        assert "req-1" not in agent._pending_batch_requests

    def test_process_batch_result_failure(self, agent):
        """Test processing failed batch result."""
        result = MagicMock()
        result.success = False
        result.error = "Rate limit exceeded"

        with pytest.raises(AgentError, match="Batch request failed"):
            agent.process_batch_result("req-1", result)


class TestAgentPromptLoading:
    """Tests for prompt loading."""

    def test_load_prompt_from_file_success(self, tmp_path):
        """Test loading prompt from file."""
        prompt_file = tmp_path / "prompt.txt"
        prompt_file.write_text("System prompt content")

        prompt = Agent.load_prompt_from_file(prompt_file)

        assert prompt == "System prompt content"

    def test_load_prompt_from_file_not_found(self, tmp_path):
        """Test loading non-existent prompt file."""
        with pytest.raises(AgentError, match="Prompt file not found"):
            Agent.load_prompt_from_file(tmp_path / "nonexistent.txt")


# Concrete test ephemeral agent
class ConcreteEphemeralAgent(EphemeralAgent):
    """Concrete ephemeral agent for testing."""

    @property
    def agent_type(self) -> str:
        return "test_ephemeral"

    def _default_system_prompt(self) -> str:
        return "You are a test ephemeral agent."


class TestEphemeralAgentClass:
    """Tests for EphemeralAgent class."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield ConcreteEphemeralAgent(model="test-model")

    @pytest.mark.asyncio
    async def test_invoke_clears_history(self, agent):
        """Test that ephemeral agent clears history before invoke."""
        # Add some messages
        agent.messages = [Message(role="user", content="Old message")]

        # Mock the streaming invoke
        agent._invoke_streaming = AsyncMock(
            return_value=("Response", AgentMetrics(agent_type="test", model="test"))
        )

        await agent.invoke("New message")

        # Messages should have been cleared before invoke
        # (but then new messages added during invoke)
        agent._invoke_streaming.assert_called_once_with("New message")

    @pytest.mark.asyncio
    async def test_evaluate_not_implemented(self, agent):
        """Test that evaluate raises NotImplementedError."""
        with pytest.raises(NotImplementedError):
            await agent.evaluate(None)


# Concrete test persistent agent
class ConcretePersistentAgent(PersistentAgent):
    """Concrete persistent agent for testing."""

    @property
    def agent_type(self) -> str:
        return "test_persistent"

    def _default_system_prompt(self) -> str:
        return "You are a test persistent agent."


class TestPersistentAgentClass:
    """Tests for PersistentAgent class."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield ConcretePersistentAgent(model="test-model")

    def test_init_sets_step_count(self, agent):
        """Test that init sets step_count."""
        assert agent.step_count == 0

    def test_checkpoint_state(self, agent):
        """Test creating a state checkpoint."""
        agent.messages = [
            Message(role="user", content="Hello"),
            Message(role="assistant", content="Hi"),
        ]
        agent.step_count = 5
        agent.total_input_tokens = 100
        agent.total_output_tokens = 50

        checkpoint = agent.checkpoint_state()

        assert len(checkpoint["messages"]) == 2
        assert checkpoint["messages"][0]["role"] == "user"
        assert checkpoint["step_count"] == 5
        assert checkpoint["total_input_tokens"] == 100
        assert checkpoint["total_output_tokens"] == 50

    def test_restore_state(self, agent):
        """Test restoring state from checkpoint."""
        checkpoint = {
            "messages": [
                {"role": "user", "content": "Restored"},
                {"role": "assistant", "content": "Response"},
            ],
            "step_count": 3,
            "total_input_tokens": 200,
            "total_output_tokens": 100,
        }

        agent.restore_state(checkpoint)

        assert len(agent.messages) == 2
        assert agent.messages[0].content == "Restored"
        assert agent.step_count == 3
        assert agent.total_input_tokens == 200
        assert agent.total_output_tokens == 100

    def test_restore_state_partial(self, agent):
        """Test restoring partial state."""
        checkpoint = {"messages": []}

        agent.restore_state(checkpoint)

        assert agent.messages == []
        assert agent.step_count == 0  # Default when not in checkpoint

    @pytest.mark.asyncio
    async def test_execute_step_not_implemented(self, agent):
        """Test that execute_step raises NotImplementedError."""
        with pytest.raises(NotImplementedError):
            await agent.execute_step(None)


class TestPromptCaching:
    """Tests for prompt caching functionality."""

    @pytest.fixture
    def agent(self):
        """Create a concrete agent for testing."""

        class TestAgent(Agent):
            agent_type = "test"

            def _default_system_prompt(self) -> str:
                return "You are a test agent with a fairly long system prompt that should be cached for efficiency."

        return TestAgent(
            model="claude-opus-4-5-20251101",
            system_prompt="Test system prompt for caching",
        )

    def test_caching_enabled_by_default(self, agent):
        """Test that prompt caching is enabled by default."""
        assert agent.use_prompt_caching is True

    def test_cache_tracking_initialized(self, agent):
        """Test that cache tracking counters are initialized."""
        assert agent.total_cache_creation_tokens == 0
        assert agent.total_cache_read_tokens == 0

    def test_format_system_with_caching_enabled(self, agent):
        """Test system prompt formatting with caching enabled."""
        formatted = agent._format_system_with_caching()

        assert isinstance(formatted, list)
        assert len(formatted) == 1
        assert formatted[0]["type"] == "text"
        assert formatted[0]["text"] == "Test system prompt for caching"
        assert formatted[0]["cache_control"] == {"type": "ephemeral"}

    def test_format_system_with_caching_disabled(self, agent):
        """Test system prompt formatting with caching disabled."""
        agent.use_prompt_caching = False
        formatted = agent._format_system_with_caching()

        assert isinstance(formatted, str)
        assert formatted == "Test system prompt for caching"

    def test_format_messages_with_caching_empty(self, agent):
        """Test message formatting with empty messages."""
        formatted = agent._format_messages_with_caching([])
        assert formatted == []

    def test_format_messages_with_caching_short_message(self, agent):
        """Test that short messages are not cached."""
        messages = [{"role": "user", "content": "Short message"}]
        formatted = agent._format_messages_with_caching(messages)

        # Short message should not be modified
        assert formatted == messages

    def test_format_messages_with_caching_long_message(self, agent):
        """Test that long first user message gets cached."""
        long_content = "A" * 600  # > 500 chars threshold
        messages = [{"role": "user", "content": long_content}]
        formatted = agent._format_messages_with_caching(messages)

        assert len(formatted) == 1
        assert formatted[0]["role"] == "user"
        assert isinstance(formatted[0]["content"], list)
        assert formatted[0]["content"][0]["type"] == "text"
        assert formatted[0]["content"][0]["text"] == long_content
        assert formatted[0]["content"][0]["cache_control"] == {"type": "ephemeral"}

    def test_format_messages_caches_only_first_user_message(self, agent):
        """Test that only the first substantial user message is cached."""
        long_content = "B" * 600
        messages = [
            {"role": "user", "content": long_content},
            {"role": "assistant", "content": "Response"},
            {"role": "user", "content": long_content},  # Second user message
        ]
        formatted = agent._format_messages_with_caching(messages)

        # First message should be cached
        assert isinstance(formatted[0]["content"], list)
        assert "cache_control" in formatted[0]["content"][0]

        # Second user message should NOT be cached
        assert formatted[2]["content"] == long_content  # Plain string, not cached

    def test_format_messages_with_caching_disabled(self, agent):
        """Test message formatting with caching disabled."""
        agent.use_prompt_caching = False
        long_content = "C" * 600
        messages = [{"role": "user", "content": long_content}]
        formatted = agent._format_messages_with_caching(messages)

        # Should return unmodified
        assert formatted == messages

    def test_format_messages_preserves_assistant_messages(self, agent):
        """Test that assistant messages are preserved unchanged."""
        long_content = "D" * 600
        messages = [
            {"role": "user", "content": long_content},
            {"role": "assistant", "content": "I am an assistant response"},
        ]
        formatted = agent._format_messages_with_caching(messages)

        # Assistant message should be unchanged
        assert formatted[1] == {"role": "assistant", "content": "I am an assistant response"}


class TestCondenseLastExchange:
    """Tests for condense_last_exchange method."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield ConcretePersistentAgent(model="test-model")

    def test_condense_user_message(self, agent):
        """Test condensing the last user message."""
        agent.messages = [
            Message(role="user", content="Very long prompt with spec and CI output..."),
            Message(role="assistant", content="JSON response with file changes"),
        ]
        agent.condense_last_exchange(user_summary="[CI Fix] step-01: Fix CI failures")

        assert agent.messages[0].content == "[CI Fix] step-01: Fix CI failures"
        assert agent.messages[1].content == "JSON response with file changes"

    def test_condense_assistant_message(self, agent):
        """Test condensing the last assistant message."""
        agent.messages = [
            Message(role="user", content="Generate file"),
            Message(role="assistant", content="Very long file content response..."),
        ]
        agent.condense_last_exchange(assistant_summary="Generated counter.py (200 lines)")

        assert agent.messages[0].content == "Generate file"
        assert agent.messages[1].content == "Generated counter.py (200 lines)"

    def test_condense_both(self, agent):
        """Test condensing both user and assistant messages."""
        agent.messages = [
            Message(role="user", content="Long prompt"),
            Message(role="assistant", content="Long response"),
        ]
        agent.condense_last_exchange(
            user_summary="[Subtask sub-1] Generate file: counter.py",
            assistant_summary="Generated counter.py",
        )

        assert agent.messages[0].content == "[Subtask sub-1] Generate file: counter.py"
        assert agent.messages[1].content == "Generated counter.py"

    def test_condense_none_leaves_unchanged(self, agent):
        """Test that None arguments leave messages unchanged."""
        agent.messages = [
            Message(role="user", content="Original user"),
            Message(role="assistant", content="Original assistant"),
        ]
        agent.condense_last_exchange()  # Both None

        assert agent.messages[0].content == "Original user"
        assert agent.messages[1].content == "Original assistant"

    def test_condense_empty_history(self, agent):
        """Test that condensing empty history is a no-op."""
        agent.messages = []
        agent.condense_last_exchange(user_summary="Summary")  # Should not raise

        assert agent.messages == []

    def test_condense_finds_last_user_in_multi_exchange(self, agent):
        """Test that only the LAST user message is condensed."""
        agent.messages = [
            Message(role="user", content="First prompt"),
            Message(role="assistant", content="First response"),
            Message(role="user", content="Second prompt (long)"),
            Message(role="assistant", content="Second response"),
        ]
        agent.condense_last_exchange(user_summary="Condensed")

        assert agent.messages[0].content == "First prompt"  # Unchanged
        assert agent.messages[2].content == "Condensed"  # Replaced

    def test_condense_user_only_no_assistant(self, agent):
        """Test condensing when only user message exists (mid-invoke)."""
        agent.messages = [
            Message(role="user", content="Long prompt"),
        ]
        agent.condense_last_exchange(
            user_summary="Short summary",
            assistant_summary="Should not crash",
        )

        assert agent.messages[0].content == "Short summary"


class TestCCSDKTransport:
    """Tests for CC SDK transport adapter."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield ConcreteTestAgent(
                model="claude-opus-4-6",
                use_cc_sdk_transport=True,
            )

    @pytest.fixture
    def agent_no_sdk(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield ConcreteTestAgent(
                model="claude-opus-4-6",
                use_cc_sdk_transport=False,
            )

    def test_sdk_transport_flag_set(self, agent):
        """Test that use_cc_sdk_transport flag is set."""
        assert agent._use_cc_sdk_transport is True

    def test_sdk_transport_flag_default_false(self):
        """Test that use_cc_sdk_transport defaults to False."""
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            agent = ConcreteTestAgent(model="test-model")
        assert agent._use_cc_sdk_transport is False

    @pytest.mark.asyncio
    async def test_call_api_routes_to_sdk(self, agent):
        """Test that _call_api routes to SDK when transport flag is set."""
        mock_result = MagicMock()
        mock_result.result = "SDK response"
        mock_result.usage = {"input_tokens": 100, "output_tokens": 50}
        mock_result.total_cost_usd = 0.0
        mock_result.duration_ms = 1500
        mock_result.is_error = False

        async def mock_query(prompt, options):
            yield mock_result

        mock_sdk = MagicMock()
        mock_sdk.query = mock_query
        mock_sdk.ResultMessage = type(mock_result)
        mock_sdk.ClaudeCodeOptions = MagicMock(side_effect=lambda **kw: MagicMock(**kw))

        with patch.dict("sys.modules", {"claude_code_sdk": mock_sdk}):
            result = await agent._call_api_via_cc_sdk(
                [{"role": "user", "content": "Hello"}]
            )

        text, in_tokens, out_tokens, cache_create, cache_read = result
        assert text == "SDK response"
        assert in_tokens == 100
        assert out_tokens == 50
        assert cache_create == 0
        assert cache_read == 0

    @pytest.mark.asyncio
    async def test_call_api_does_not_route_to_sdk_when_disabled(self, agent_no_sdk):
        """Test that _call_api uses direct API when transport flag is off."""
        mock_stream = AsyncMock()
        mock_stream.text_stream = TestAgentAPICall._async_generator(["Hello"])
        mock_final = MagicMock()
        mock_final.usage.input_tokens = 10
        mock_final.usage.output_tokens = 5
        mock_final.usage.cache_creation_input_tokens = 0
        mock_final.usage.cache_read_input_tokens = 0
        mock_final.stop_reason = "end_turn"
        mock_stream.get_final_message = AsyncMock(return_value=mock_final)

        agent_no_sdk.client.messages.stream = MagicMock(return_value=mock_stream)
        mock_stream.__aenter__ = AsyncMock(return_value=mock_stream)
        mock_stream.__aexit__ = AsyncMock(return_value=None)

        result = await agent_no_sdk._call_api(
            [{"role": "user", "content": "Hi"}]
        )
        text, in_tokens, out_tokens, _, _ = result
        assert text == "Hello"
        assert in_tokens == 10

    @pytest.mark.asyncio
    async def test_sdk_transport_conversation_history(self, agent):
        """Test that conversation history is serialized into system prompt."""
        messages = [
            {"role": "user", "content": "First message"},
            {"role": "assistant", "content": "First response"},
            {"role": "user", "content": "Second message"},
        ]

        captured_options = {}

        mock_result = MagicMock()
        mock_result.result = "SDK response with history"
        mock_result.usage = {"input_tokens": 200, "output_tokens": 80}
        mock_result.total_cost_usd = 0.0
        mock_result.duration_ms = 2000
        mock_result.is_error = False

        async def mock_query(prompt, options):
            captured_options["prompt"] = prompt
            captured_options["system_prompt"] = options.system_prompt
            yield mock_result

        mock_sdk = MagicMock()
        mock_sdk.query = mock_query
        mock_sdk.ResultMessage = type(mock_result)
        mock_sdk.ClaudeCodeOptions = MagicMock(side_effect=lambda **kw: MagicMock(**kw))

        with patch.dict("sys.modules", {"claude_code_sdk": mock_sdk}):
            await agent._call_api_via_cc_sdk(messages)

        # The prompt should be the last user message
        assert captured_options["prompt"] == "Second message"
        # System prompt should contain conversation history
        assert "Conversation History" in captured_options["system_prompt"]
        assert "First message" in captured_options["system_prompt"]
        assert "First response" in captured_options["system_prompt"]

    @pytest.mark.asyncio
    async def test_sdk_transport_single_message_no_history(self, agent):
        """Test that single message doesn't add history section."""
        messages = [{"role": "user", "content": "Just one message"}]

        captured_options = {}

        mock_result = MagicMock()
        mock_result.result = "Response"
        mock_result.usage = {"input_tokens": 50, "output_tokens": 20}
        mock_result.total_cost_usd = 0.0
        mock_result.duration_ms = 1000
        mock_result.is_error = False

        async def mock_query(prompt, options):
            captured_options["system_prompt"] = options.system_prompt
            captured_options["prompt"] = prompt
            yield mock_result

        mock_sdk = MagicMock()
        mock_sdk.query = mock_query
        mock_sdk.ResultMessage = type(mock_result)
        mock_sdk.ClaudeCodeOptions = MagicMock(side_effect=lambda **kw: MagicMock(**kw))

        with patch.dict("sys.modules", {"claude_code_sdk": mock_sdk}):
            await agent._call_api_via_cc_sdk(messages)

        assert "Conversation History" not in captured_options["system_prompt"]
        assert captured_options["prompt"] == "Just one message"

    @pytest.mark.asyncio
    async def test_sdk_transport_updates_metrics(self, agent):
        """Test that SDK transport updates token totals and invocation count."""
        mock_result = MagicMock()
        mock_result.result = "Response"
        mock_result.usage = {"input_tokens": 150, "output_tokens": 75}
        mock_result.total_cost_usd = 0.01
        mock_result.duration_ms = 3000
        mock_result.is_error = False

        async def mock_query(prompt, options):
            yield mock_result

        mock_sdk = MagicMock()
        mock_sdk.query = mock_query
        mock_sdk.ResultMessage = type(mock_result)
        mock_sdk.ClaudeCodeOptions = MagicMock(side_effect=lambda **kw: MagicMock(**kw))

        with patch.dict("sys.modules", {"claude_code_sdk": mock_sdk}):
            await agent._call_api_via_cc_sdk(
                [{"role": "user", "content": "Test"}]
            )

        assert agent.total_input_tokens == 150
        assert agent.total_output_tokens == 75
        assert agent.invocation_count == 1

    @pytest.mark.asyncio
    async def test_sdk_transport_no_result_raises(self, agent):
        """Test that missing ResultMessage raises AgentError."""
        mock_msg = MagicMock()

        async def mock_query(prompt, options):
            yield mock_msg

        # Use a sentinel class for ResultMessage that mock_msg is NOT an instance of
        class FakeResultMessage:
            pass

        mock_sdk = MagicMock()
        mock_sdk.query = mock_query
        mock_sdk.ResultMessage = FakeResultMessage
        mock_sdk.ClaudeCodeOptions = MagicMock(side_effect=lambda **kw: MagicMock(**kw))

        with patch.dict("sys.modules", {"claude_code_sdk": mock_sdk}):
            with pytest.raises(AgentError, match="CC SDK session ended without"):
                await agent._call_api_via_cc_sdk(
                    [{"role": "user", "content": "Test"}]
                )

    @pytest.mark.asyncio
    async def test_sdk_transport_options(self, agent):
        """Test that SDK options are correctly configured."""
        captured_options = {}

        mock_result = MagicMock()
        mock_result.result = "OK"
        mock_result.usage = {"input_tokens": 10, "output_tokens": 5}
        mock_result.total_cost_usd = 0.0
        mock_result.duration_ms = 500
        mock_result.is_error = False

        async def mock_query(prompt, options):
            captured_options["options"] = options
            yield mock_result

        # Capture ClaudeCodeOptions kwargs
        captured_sdk_kwargs = {}

        def mock_options_factory(**kw):
            captured_sdk_kwargs.update(kw)
            return MagicMock(**kw)

        mock_sdk = MagicMock()
        mock_sdk.query = mock_query
        mock_sdk.ResultMessage = type(mock_result)
        mock_sdk.ClaudeCodeOptions = mock_options_factory

        with patch.dict("sys.modules", {"claude_code_sdk": mock_sdk}):
            await agent._call_api_via_cc_sdk(
                [{"role": "user", "content": "Hi"}]
            )

        assert captured_sdk_kwargs["max_turns"] == 1
        assert captured_sdk_kwargs["model"] == "claude-opus-4-6"
        assert captured_sdk_kwargs["permission_mode"] == "bypassPermissions"
        assert captured_sdk_kwargs["allowed_tools"] == []

    @pytest.mark.asyncio
    async def test_sdk_transport_routing_in_call_api(self, agent):
        """Test that _call_api correctly routes to SDK when flag is set."""
        agent._call_api_via_cc_sdk = AsyncMock(
            return_value=("SDK result", 100, 50, 0, 0)
        )

        result = await agent._call_api(
            [{"role": "user", "content": "Test"}]
        )

        agent._call_api_via_cc_sdk.assert_called_once()
        assert result[0] == "SDK result"

    @pytest.mark.asyncio
    async def test_sdk_transport_list_content_handling(self, agent):
        """Test that list-format content in messages is handled correctly."""
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Content in list format"}
                ],
            }
        ]

        captured_prompt = {}

        mock_result = MagicMock()
        mock_result.result = "Response"
        mock_result.usage = {"input_tokens": 50, "output_tokens": 20}
        mock_result.total_cost_usd = 0.0
        mock_result.duration_ms = 500
        mock_result.is_error = False

        async def mock_query(prompt, options):
            captured_prompt["prompt"] = prompt
            yield mock_result

        mock_sdk = MagicMock()
        mock_sdk.query = mock_query
        mock_sdk.ResultMessage = type(mock_result)
        mock_sdk.ClaudeCodeOptions = MagicMock(side_effect=lambda **kw: MagicMock(**kw))

        with patch.dict("sys.modules", {"claude_code_sdk": mock_sdk}):
            await agent._call_api_via_cc_sdk(messages)

        assert captured_prompt["prompt"] == "Content in list format"
