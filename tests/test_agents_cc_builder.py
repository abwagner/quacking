"""Tests for CC Builder Agent (Claude Agent SDK builder)."""

import json
import os
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from quacking.agents.base import AgentMetrics
from quacking.agents.builder import (
    BuilderStepResult,
    FileChange,
    SubtaskResult,
)
from quacking.agents.cc_builder import (
    BUILDER_OUTPUT_SCHEMA,
    CCBuilderAgent,
)
from quacking.core.config import CCBuilderConfig, QuackingConfig
from quacking.core.models import (
    BuilderContext,
    BuilderOutput,
    BuildStep,
)


# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
def cc_config():
    return CCBuilderConfig()


@pytest.fixture
def quacking_config(tmp_path):
    config = QuackingConfig()
    config.project_repo = tmp_path
    config.anthropic_api_key = "test-key"
    return config


@pytest.fixture
def agent(quacking_config, cc_config):
    return CCBuilderAgent(config=quacking_config, cc_config=cc_config)


@pytest.fixture
def build_step():
    return BuildStep(
        step_id="step-01",
        component="counter",
        description="Implement the Counter class",
        requirements=["REQ-001", "REQ-002"],
        dependencies=[],
    )


@pytest.fixture
def build_context(build_step, tmp_path):
    return BuilderContext(
        specification="# Spec\n## REQ-001\nBuild a counter.\n## REQ-002\nAdd increment.",
        feedback="",
        codebase_path=tmp_path,
        current_step=build_step,
    )


@pytest.fixture
def mock_result_message():
    result = MagicMock()
    result.structured_output = {
        "commit_message": "Implement step-01",
        "spec_changes": [],
        "notes": "done",
    }
    result.is_error = False
    result.duration_ms = 15000
    result.duration_api_ms = 12000
    result.num_turns = 8
    result.total_cost_usd = 0.50
    result.usage = {"input_tokens": 5000, "output_tokens": 3000}
    result.result = None
    return result


# ============================================================================
# TestCCBuilderAgent - basic init and interface
# ============================================================================


class TestCCBuilderAgent:
    """Tests for CCBuilderAgent basic interface."""

    def test_init(self, agent):
        assert agent.agent_type == "cc_builder"
        assert agent._spec == ""
        assert agent._step_id is None

    def test_agent_type(self, agent):
        assert agent.agent_type == "cc_builder"

    def test_set_spec_in_system_prompt(self, agent):
        agent.set_spec_in_system_prompt("# My Spec\nBuild stuff.")
        assert agent._spec == "# My Spec\nBuild stuff."

    def test_set_step_context(self, agent):
        agent.set_step_context("step-01", phase="execute", project_id="proj", subtask_id="sub-1")
        assert agent._step_id == "step-01"
        assert agent._phase == "execute"
        assert agent._project_id == "proj"
        assert agent._subtask_id == "sub-1"

    def test_clear_step_context(self, agent):
        agent.set_step_context("step-01", phase="execute")
        agent.clear_step_context()
        assert agent._step_id is None
        assert agent._phase is None
        assert agent._subtask_id is None

    def test_get_conversation_history_returns_empty(self, agent):
        assert agent.get_conversation_history() == []

    def test_reset_conversation_is_noop(self, agent):
        # Should not raise
        agent.reset_conversation()

    def test_condense_last_exchange_is_noop(self, agent):
        # Should not raise
        agent.condense_last_exchange(user_summary="test", assistant_summary="test")


# ============================================================================
# TestCCBuilderSandbox - sandbox callback
# ============================================================================


class TestCCBuilderSandbox:
    """Tests for _sandbox_callback."""

    def test_allows_normal_write(self, agent):
        assert agent._sandbox_callback("Write", {"file_path": "src/main.py"}) is True

    def test_denies_write_to_quacking_dir(self, agent):
        assert agent._sandbox_callback("Write", {"file_path": ".quacking/config.toml"}) is False

    def test_denies_edit_to_quacking_dir(self, agent):
        assert agent._sandbox_callback("Edit", {"file_path": ".quacking/state.json"}) is False

    def test_denies_write_to_canonical_spec(self, agent):
        assert agent._sandbox_callback("Write", {"file_path": "canonical_spec.md"}) is False
        assert agent._sandbox_callback("Write", {"file_path": "canonical-spec.md"}) is False

    def test_allows_normal_bash(self, agent):
        assert agent._sandbox_callback("Bash", {"command": "python -m pytest"}) is True

    def test_denies_destructive_bash_to_quacking(self, agent):
        assert agent._sandbox_callback("Bash", {"command": "rm .quacking/config.toml"}) is False
        assert agent._sandbox_callback("Bash", {"command": "rm -rf .quacking/"}) is False

    def test_allows_read_of_quacking(self, agent):
        """Read tools should always be allowed."""
        assert agent._sandbox_callback("Read", {"file_path": ".quacking/config.toml"}) is True

    def test_allows_glob_and_grep(self, agent):
        assert agent._sandbox_callback("Glob", {"pattern": "**/*.py"}) is True
        assert agent._sandbox_callback("Grep", {"pattern": "import", "path": "src/"}) is True

    def test_blocks_pytest_when_testing_disabled(self, quacking_config):
        cc_config = CCBuilderConfig(allow_builder_testing=False)
        agent = CCBuilderAgent(config=quacking_config, cc_config=cc_config)
        assert agent._sandbox_callback("Bash", {"command": "pytest tests/"}) is False
        assert agent._sandbox_callback("Bash", {"command": "python -m pytest"}) is False

    def test_allows_pytest_when_testing_enabled(self, agent):
        assert agent._sandbox_callback("Bash", {"command": "pytest tests/"}) is True

    def test_custom_deny_paths(self, quacking_config):
        cc_config = CCBuilderConfig(sandbox_deny_paths=["secret/", "private.key"])
        agent = CCBuilderAgent(config=quacking_config, cc_config=cc_config)
        assert agent._sandbox_callback("Write", {"file_path": "secret/data.json"}) is False
        assert agent._sandbox_callback("Write", {"file_path": "private.key"}) is False
        assert agent._sandbox_callback("Write", {"file_path": "src/main.py"}) is True


# ============================================================================
# TestCCBuilderExecution - execute_step
# ============================================================================


class TestCCBuilderExecution:
    """Tests for execute_step with mocked SDK."""

    @pytest.mark.asyncio
    async def test_execute_step_success(self, agent, build_context, mock_result_message):
        with patch.object(agent, "_run_sdk_session", new_callable=AsyncMock) as mock_sdk, \
             patch.object(agent, "_get_all_changed_files", return_value=["src/counter.py", "tests/test_counter.py"]), \
             patch.object(agent, "_get_created_files", return_value=["src/counter.py"]), \
             patch.object(agent, "_get_modified_files", return_value=["tests/test_counter.py"]):
            mock_sdk.return_value = (mock_result_message, [])

            result = await agent.execute_step(build_context)

            assert isinstance(result, BuilderStepResult)
            assert result.step_id == "step-01"
            assert result.success is True
            assert len(result.file_changes) == 2
            assert result.commit_message == "Implement step-01"
            assert result.metrics.agent_type == "cc_builder"
            mock_sdk.assert_called_once()

    @pytest.mark.asyncio
    async def test_execute_step_no_changes(self, agent, build_context, mock_result_message):
        with patch.object(agent, "_run_sdk_session", new_callable=AsyncMock) as mock_sdk, \
             patch.object(agent, "_get_all_changed_files", return_value=[]), \
             patch.object(agent, "_get_created_files", return_value=[]), \
             patch.object(agent, "_get_modified_files", return_value=[]):
            mock_sdk.return_value = (mock_result_message, [])

            result = await agent.execute_step(build_context)

            assert result.success is False
            assert result.error == "No files changed"
            assert len(result.file_changes) == 0

    @pytest.mark.asyncio
    async def test_execute_step_sdk_error(self, agent, build_context):
        with patch.object(agent, "_run_sdk_session", new_callable=AsyncMock) as mock_sdk:
            mock_sdk.side_effect = RuntimeError("SDK connection failed")

            result = await agent.execute_step(build_context)

            assert result.success is False
            assert "SDK connection failed" in result.error

    @pytest.mark.asyncio
    async def test_execute_step_with_ci_feedback(self, agent, build_step, tmp_path, mock_result_message):
        context = BuilderContext(
            specification="# Spec\n## REQ-001\nBuild counter.",
            feedback="",
            codebase_path=tmp_path,
            current_step=build_step,
            ci_feedback="FAILED tests/test_counter.py::test_increment",
            existing_file_contents={"src/counter.py": "class Counter: pass"},
        )

        with patch.object(agent, "_run_sdk_session", new_callable=AsyncMock) as mock_sdk, \
             patch.object(agent, "_get_all_changed_files", return_value=["src/counter.py"]), \
             patch.object(agent, "_get_created_files", return_value=[]), \
             patch.object(agent, "_get_modified_files", return_value=["src/counter.py"]):
            mock_sdk.return_value = (mock_result_message, [])

            result = await agent.execute_step(context)

            assert result.success is True
            # Verify CI fix prompt was used (the call args should contain CI failure text)
            call_args = mock_sdk.call_args
            assert "Fix CI Failures" in call_args[0][1]


# ============================================================================
# TestCCBuilderSubtask
# ============================================================================


class TestCCBuilderSubtask:
    """Tests for execute_subtask."""

    @pytest.mark.asyncio
    async def test_execute_subtask_success(self, agent, build_context, mock_result_message):
        sub_task = {
            "id": "sub-1",
            "files": ["src/counter.py"],
            "description": "Implement Counter class",
        }

        with patch.object(agent, "_run_sdk_session", new_callable=AsyncMock) as mock_sdk, \
             patch.object(agent, "_get_all_changed_files", return_value=["src/counter.py"]):
            mock_sdk.return_value = (mock_result_message, [])

            result = await agent.execute_subtask(build_context, sub_task, 0, 2)

            assert isinstance(result, SubtaskResult)
            assert result.subtask_id == "sub-1"
            assert result.success is True
            assert len(result.file_changes) == 1

    @pytest.mark.asyncio
    async def test_execute_subtask_default_id(self, agent, build_context, mock_result_message):
        sub_task = {"files": ["src/main.py"], "description": "main module"}

        with patch.object(agent, "_run_sdk_session", new_callable=AsyncMock) as mock_sdk, \
             patch.object(agent, "_get_all_changed_files", return_value=["src/main.py"]):
            mock_sdk.return_value = (mock_result_message, [])

            result = await agent.execute_subtask(build_context, sub_task, 2, 5)

            assert result.subtask_id == "sub-3"

    @pytest.mark.asyncio
    async def test_execute_subtask_error(self, agent, build_context):
        sub_task = {"id": "sub-1", "files": ["src/counter.py"], "description": "Implement"}

        with patch.object(agent, "_run_sdk_session", new_callable=AsyncMock) as mock_sdk:
            mock_sdk.side_effect = RuntimeError("connection failed")

            result = await agent.execute_subtask(build_context, sub_task, 0, 1)

            assert result.success is False
            assert result.subtask_id == "sub-1"
            assert "connection failed" in result.error


# ============================================================================
# TestCCBuilderFindings
# ============================================================================


class TestCCBuilderFindings:
    """Tests for address_findings."""

    @pytest.mark.asyncio
    async def test_address_findings_success(self, agent, build_context, mock_result_message):
        findings = [
            {
                "severity": "high",
                "category": "correctness",
                "description": "Missing return value",
                "blocking": True,
                "file_path": "src/counter.py",
                "suggestion": "Add return self.count",
            }
        ]

        with patch.object(agent, "_run_sdk_session", new_callable=AsyncMock) as mock_sdk, \
             patch.object(agent, "_get_all_changed_files", return_value=["src/counter.py"]), \
             patch.object(agent, "_get_created_files", return_value=[]), \
             patch.object(agent, "_get_modified_files", return_value=["src/counter.py"]):
            mock_sdk.return_value = (mock_result_message, [])

            result = await agent.address_findings(build_context, findings, 1)

            assert isinstance(result, BuilderStepResult)
            assert result.success is True
            # Verify findings prompt was built
            call_args = mock_sdk.call_args
            assert "Address Review Findings" in call_args[0][1]
            assert "Missing return value" in call_args[0][1]

    @pytest.mark.asyncio
    async def test_address_findings_error(self, agent, build_context):
        findings = [{"severity": "high", "category": "bug", "description": "NPE", "blocking": True}]

        with patch.object(agent, "_run_sdk_session", new_callable=AsyncMock) as mock_sdk:
            mock_sdk.side_effect = RuntimeError("timeout")

            result = await agent.address_findings(build_context, findings, 2)

            assert result.success is False
            assert "timeout" in result.error


# ============================================================================
# TestCCBuilderAnalysis
# ============================================================================


class TestCCBuilderAnalysis:
    """Tests for analyze_step (uses direct API, not SDK)."""

    @pytest.mark.asyncio
    async def test_analyze_step_success(self, agent, build_context):
        mock_response = MagicMock()
        mock_response.content = [
            MagicMock(
                text=json.dumps(
                    {
                        "understanding": "Build a counter class.",
                        "proposed_files": [
                            {"path": "src/counter.py", "action": "create", "description": "Counter"},
                        ],
                        "components": ["Counter"],
                        "complexity": "low",
                        "needs_decomposition": False,
                    }
                )
            )
        ]
        mock_response.usage = MagicMock(input_tokens=500, output_tokens=200)

        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)

        with patch("anthropic.AsyncAnthropic", return_value=mock_client):
            analysis = await agent.analyze_step(build_context)

            assert analysis["understanding"] == "Build a counter class."
            assert len(analysis["proposed_files"]) == 1
            assert analysis["complexity"] == "low"
            assert analysis["metrics"]["input_tokens"] == 500
            assert analysis["metrics"]["output_tokens"] == 200

    @pytest.mark.asyncio
    async def test_analyze_step_json_in_code_block(self, agent, build_context):
        mock_response = MagicMock()
        mock_response.content = [
            MagicMock(
                text='```json\n{"understanding": "counter", "proposed_files": [], '
                '"components": [], "complexity": "medium"}\n```'
            )
        ]
        mock_response.usage = MagicMock(input_tokens=100, output_tokens=50)

        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)

        with patch("anthropic.AsyncAnthropic", return_value=mock_client):
            analysis = await agent.analyze_step(build_context)

            assert analysis["understanding"] == "counter"
            assert analysis["complexity"] == "medium"

    @pytest.mark.asyncio
    async def test_analyze_step_api_error(self, agent, build_context):
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(side_effect=RuntimeError("API error"))

        with patch("anthropic.AsyncAnthropic", return_value=mock_client):
            analysis = await agent.analyze_step(build_context)

            assert "Analysis failed" in analysis["understanding"]
            assert analysis["complexity"] == "medium"
            assert analysis["metrics"]["input_tokens"] == 0


# ============================================================================
# TestCCBuilderMetrics
# ============================================================================


class TestCCBuilderMetrics:
    """Tests for _extract_metrics."""

    def test_extract_metrics_full(self, agent, mock_result_message):
        metrics = agent._extract_metrics(mock_result_message)

        assert isinstance(metrics, AgentMetrics)
        assert metrics.agent_type == "cc_builder"
        assert metrics.success is True
        assert metrics.duration_seconds == 15.0
        assert metrics.cost == 0.50
        assert metrics.input_tokens == 5000
        assert metrics.output_tokens == 3000

    def test_extract_metrics_error(self, agent):
        result = MagicMock()
        result.is_error = True
        result.duration_ms = 1000
        result.total_cost_usd = 0.01
        result.usage = {"input_tokens": 100, "output_tokens": 50}

        metrics = agent._extract_metrics(result)

        assert metrics.success is False
        assert metrics.duration_seconds == 1.0

    def test_extract_metrics_none(self, agent):
        metrics = agent._extract_metrics(None)

        assert metrics.success is True
        assert metrics.input_tokens == 0
        assert metrics.output_tokens == 0

    def test_extract_metrics_object_usage(self, agent):
        """Test with usage as an object with attributes instead of dict."""
        result = MagicMock()
        result.is_error = False
        result.duration_ms = 5000
        result.total_cost_usd = 0.25
        # Usage as object (not dict)
        result.usage = MagicMock()
        result.usage.input_tokens = 2000
        result.usage.output_tokens = 1000
        # Make isinstance check work correctly
        type(result.usage).__contains__ = lambda self, key: False

        metrics = agent._extract_metrics(result)
        # Should fall through to hasattr branch
        assert metrics.input_tokens == 2000
        assert metrics.output_tokens == 1000


# ============================================================================
# TestCCBuilderApplyFileChanges
# ============================================================================


class TestCCBuilderApplyFileChanges:
    """Tests for apply_file_changes (returns git diff, ignores changes arg)."""

    def test_apply_file_changes_returns_git_diff(self, agent):
        with patch.object(agent, "_get_all_changed_files", return_value=["src/main.py", "tests/test_main.py"]):
            result = agent.apply_file_changes([], Path("/tmp/project"))

            assert result == ["src/main.py", "tests/test_main.py"]

    def test_apply_file_changes_ignores_changes_arg(self, agent):
        """The changes parameter should be ignored — CC builder writes files directly."""
        changes = [FileChange(path="src/foo.py", action="create", content="code")]

        with patch.object(agent, "_get_all_changed_files", return_value=["src/bar.py"]):
            result = agent.apply_file_changes(changes, Path("/tmp/project"))

            # Returns git diff, not the passed changes
            assert result == ["src/bar.py"]

    def test_apply_file_changes_empty(self, agent):
        with patch.object(agent, "_get_all_changed_files", return_value=[]):
            result = agent.apply_file_changes([], Path("/tmp/project"))
            assert result == []


# ============================================================================
# TestCCBuilderConfig
# ============================================================================


class TestCCBuilderConfig:
    """Tests for CCBuilderConfig and its integration with QuackingConfig."""

    def test_default_enabled(self):
        config = CCBuilderConfig()
        assert config.enabled is True

    def test_default_values(self):
        config = CCBuilderConfig()
        assert config.max_turns_per_step == 50
        assert config.max_budget_per_step_usd == 5.0
        assert config.allow_builder_testing is True
        assert config.fallback_to_standard is True
        assert "Read" in config.allowed_tools
        assert "Write" in config.allowed_tools
        assert ".quacking/" in config.sandbox_deny_paths

    def test_quacking_config_has_cc_builder(self):
        config = QuackingConfig()
        assert hasattr(config, "cc_builder")
        assert isinstance(config.cc_builder, CCBuilderConfig)
        assert config.cc_builder.enabled is True

    def test_env_var_enables(self):
        with patch.dict(os.environ, {"QUACKING_CC_BUILDER": "1"}):
            config = QuackingConfig()
            config = QuackingConfig._apply_env_overrides(config)
            assert config.cc_builder.enabled is True

    def test_env_var_disables(self):
        config = QuackingConfig()
        config.cc_builder.enabled = True
        with patch.dict(os.environ, {"QUACKING_CC_BUILDER": "0"}):
            config = QuackingConfig._apply_env_overrides(config)
            assert config.cc_builder.enabled is False

    def test_env_var_true_string(self):
        with patch.dict(os.environ, {"QUACKING_CC_BUILDER": "true"}):
            config = QuackingConfig()
            config = QuackingConfig._apply_env_overrides(config)
            assert config.cc_builder.enabled is True

    def test_default_use_api_key_auth(self):
        config = CCBuilderConfig()
        assert config.use_api_key_auth is False

    def test_env_var_enables_api_key_auth(self):
        with patch.dict(os.environ, {"QUACKING_CC_BUILDER_API_KEY_AUTH": "1"}):
            config = QuackingConfig()
            config = QuackingConfig._apply_env_overrides(config)
            assert config.cc_builder.use_api_key_auth is True

    def test_env_var_disables_api_key_auth(self):
        config = QuackingConfig()
        config.cc_builder.use_api_key_auth = True
        with patch.dict(os.environ, {"QUACKING_CC_BUILDER_API_KEY_AUTH": "0"}):
            config = QuackingConfig._apply_env_overrides(config)
            assert config.cc_builder.use_api_key_auth is False

    def test_toml_loading(self, tmp_path):
        toml_content = """
[cc_builder]
enabled = true
max_turns_per_step = 100
max_budget_per_step_usd = 10.0
allow_builder_testing = false
fallback_to_standard = false
"""
        toml_file = tmp_path / "config.toml"
        toml_file.write_text(toml_content)

        config = QuackingConfig._load_from_file(toml_file)
        assert config.cc_builder.enabled is True
        assert config.cc_builder.max_turns_per_step == 100
        assert config.cc_builder.max_budget_per_step_usd == 10.0
        assert config.cc_builder.allow_builder_testing is False
        assert config.cc_builder.fallback_to_standard is False

    def test_toml_loading_api_key_auth(self, tmp_path):
        toml_content = """
[cc_builder]
enabled = true
use_api_key_auth = true
"""
        toml_file = tmp_path / "config.toml"
        toml_file.write_text(toml_content)

        config = QuackingConfig._load_from_file(toml_file)
        assert config.cc_builder.use_api_key_auth is True


# ============================================================================
# TestCCBuilderSdkEnv - _build_sdk_env auth modes
# ============================================================================


class TestCCBuilderSdkEnv:
    """Tests for _build_sdk_env() API key handling."""

    def test_default_strips_api_key(self, quacking_config):
        """Default mode (use_api_key_auth=False) strips ANTHROPIC_API_KEY."""
        cc_config = CCBuilderConfig(use_api_key_auth=False)
        agent = CCBuilderAgent(config=quacking_config, cc_config=cc_config)

        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test123"}):
            env = agent._build_sdk_env()
            assert env["ANTHROPIC_API_KEY"] == ""

    def test_default_no_strip_when_no_env_key(self, quacking_config):
        """Default mode doesn't add empty key if not in environment."""
        cc_config = CCBuilderConfig(use_api_key_auth=False)
        agent = CCBuilderAgent(config=quacking_config, cc_config=cc_config)

        with patch.dict(os.environ, {}, clear=False):
            # Ensure ANTHROPIC_API_KEY is not set
            os.environ.pop("ANTHROPIC_API_KEY", None)
            env = agent._build_sdk_env()
            assert "ANTHROPIC_API_KEY" not in env

    def test_api_key_auth_passes_config_key(self, quacking_config):
        """API key auth mode passes key from config."""
        quacking_config.anthropic_api_key = "sk-ant-from-config"
        cc_config = CCBuilderConfig(use_api_key_auth=True)
        agent = CCBuilderAgent(config=quacking_config, cc_config=cc_config)

        env = agent._build_sdk_env()
        assert env["ANTHROPIC_API_KEY"] == "sk-ant-from-config"

    def test_api_key_auth_inherits_when_no_config_key(self, tmp_path):
        """API key auth mode inherits from process env when config has no key."""
        config = QuackingConfig()
        config.project_repo = tmp_path
        config.anthropic_api_key = ""  # No key in config
        cc_config = CCBuilderConfig(use_api_key_auth=True)
        agent = CCBuilderAgent(config=config, cc_config=cc_config)

        env = agent._build_sdk_env()
        # Should not set ANTHROPIC_API_KEY at all, letting process env pass through
        assert "ANTHROPIC_API_KEY" not in env

    def test_claudecode_always_unset(self, quacking_config):
        """CLAUDECODE is always unset regardless of auth mode."""
        for use_api_key_auth in [True, False]:
            cc_config = CCBuilderConfig(use_api_key_auth=use_api_key_auth)
            agent = CCBuilderAgent(config=quacking_config, cc_config=cc_config)

            with patch.dict(os.environ, {"CLAUDECODE": "1"}):
                env = agent._build_sdk_env()
                assert env["CLAUDECODE"] == ""


# ============================================================================
# TestCCBuilderPrompts
# ============================================================================


class TestCCBuilderPrompts:
    """Tests for prompt construction methods."""

    def test_build_system_prompt_includes_spec(self, agent, build_context):
        agent.set_spec_in_system_prompt("# My Builder Spec\nRequirements here.")
        prompt = agent._build_system_prompt(build_context)

        assert "Builder Agent" in prompt
        assert "Builder Specification" in prompt
        assert "My Builder Spec" in prompt

    def test_build_system_prompt_without_spec(self, agent, build_context):
        prompt = agent._build_system_prompt(build_context)

        assert "Builder Agent" in prompt
        assert "Builder Specification" not in prompt

    def test_build_step_prompt(self, agent, build_context):
        prompt = agent._build_step_prompt(build_context)

        assert "Build Step: step-01" in prompt
        assert "Implement the Counter class" in prompt
        assert "REQ-001" in prompt

    def test_build_ci_fix_prompt(self, agent, build_step, tmp_path):
        context = BuilderContext(
            specification="# Spec",
            feedback="",
            codebase_path=tmp_path,
            current_step=build_step,
            ci_feedback="FAILED test_counter.py::test_inc",
            existing_file_contents={"src/counter.py": "class Counter: pass"},
        )

        prompt = agent._build_ci_fix_prompt(context)

        assert "Fix CI Failures" in prompt
        assert "FAILED test_counter.py" in prompt

    def test_build_subtask_prompt(self, agent, build_context):
        sub_task = {
            "id": "sub-1",
            "files": ["src/counter.py", {"path": "tests/test_counter.py", "description": "test"}],
            "description": "Build the counter module",
        }

        prompt = agent._build_subtask_prompt(build_context, sub_task, 0, 3)

        assert "Subtask 1/3" in prompt
        assert "sub-1" in prompt
        assert "src/counter.py" in prompt
        assert "Build the counter module" in prompt

    def test_build_findings_prompt(self, agent, build_context):
        findings = [
            {
                "severity": "high",
                "category": "correctness",
                "description": "Missing return statement",
                "blocking": True,
                "file_path": "src/counter.py",
                "suggestion": "Add return self.count",
            },
            {
                "severity": "low",
                "category": "style",
                "description": "Inconsistent naming",
                "blocking": False,
            },
        ]

        prompt = agent._build_findings_prompt(build_context, findings, 2)

        assert "Address Review Findings: step-01 (Round 2)" in prompt
        assert "[HIGH] correctness [BLOCKING]" in prompt
        assert "Missing return statement" in prompt
        assert "File: src/counter.py" in prompt
        assert "Suggestion: Add return self.count" in prompt
        assert "[LOW] style:" in prompt

    def test_build_analysis_prompt(self, agent, build_context):
        prompt = agent._build_analysis_prompt(build_context)

        assert "Analyze Build Step: step-01" in prompt
        assert "REQ-001" in prompt
        assert "DO NOT generate any code yet" in prompt

    def test_extract_relevant_spec_with_requirements(self, agent):
        spec = "# General\nOverview\n# REQ-001\nBuild counter\n# REQ-003\nUnrelated"

        result = agent._extract_relevant_spec(spec, ["REQ-001"])

        assert "Build counter" in result
        # REQ-003 section should not be included
        assert "Unrelated" not in result

    def test_extract_relevant_spec_no_requirements(self, agent):
        spec = "# Full spec content"
        result = agent._extract_relevant_spec(spec, [])
        assert result == spec


# ============================================================================
# TestCCBuilderResultExtraction
# ============================================================================


class TestCCBuilderResultExtraction:
    """Tests for _extract_result and _extract_subtask_result."""

    def test_extract_result_with_structured_output(self, agent, mock_result_message):
        with patch.object(agent, "_get_all_changed_files", return_value=["src/counter.py"]), \
             patch.object(agent, "_get_created_files", return_value=["src/counter.py"]), \
             patch.object(agent, "_get_modified_files", return_value=[]):
            result = agent._extract_result("step-01", mock_result_message, [])

            assert result.step_id == "step-01"
            assert result.commit_message == "Implement step-01"
            assert result.success is True
            assert len(result.file_changes) == 1

    def test_extract_result_with_json_result_fallback(self, agent):
        mock_result = MagicMock()
        mock_result.structured_output = None
        mock_result.result = json.dumps({
            "commit_message": "Fix step-02",
            "spec_changes": [
                {
                    "requirement_id": "REQ-005",
                    "change_type": "clarify",
                    "description": "Clarify sorting behavior",
                    "rationale": "Spec is ambiguous",
                }
            ],
            "notes": "Had to clarify sorting",
        })
        mock_result.is_error = False
        mock_result.duration_ms = 5000
        mock_result.total_cost_usd = 0.10
        mock_result.usage = {"input_tokens": 1000, "output_tokens": 500}

        with patch.object(agent, "_get_all_changed_files", return_value=["src/sorter.py"]), \
             patch.object(agent, "_get_created_files", return_value=[]), \
             patch.object(agent, "_get_modified_files", return_value=["src/sorter.py"]):
            result = agent._extract_result("step-02", mock_result, [])

            assert result.commit_message == "Fix step-02"
            assert len(result.output.spec_changes) == 1
            assert result.output.spec_changes[0].id == "REQ-005"

    def test_extract_result_no_structured_output(self, agent):
        mock_result = MagicMock()
        mock_result.structured_output = None
        mock_result.result = "Some non-JSON text"
        mock_result.is_error = False
        mock_result.duration_ms = 2000
        mock_result.total_cost_usd = 0.05
        mock_result.usage = {"input_tokens": 500, "output_tokens": 200}

        with patch.object(agent, "_get_all_changed_files", return_value=["src/main.py"]), \
             patch.object(agent, "_get_created_files", return_value=["src/main.py"]), \
             patch.object(agent, "_get_modified_files", return_value=[]):
            result = agent._extract_result("step-03", mock_result, [])

            # Should use default commit message
            assert result.commit_message == "Implement step-03"
            assert result.success is True

    def test_extract_subtask_result(self, agent, mock_result_message):
        with patch.object(agent, "_get_all_changed_files", return_value=["src/counter.py"]):
            result = agent._extract_subtask_result("sub-1", mock_result_message, [])

            assert result.subtask_id == "sub-1"
            assert result.success is True
            assert len(result.file_changes) == 1


# ============================================================================
# TestCCBuilderGitOps
# ============================================================================


class TestCCBuilderGitOps:
    """Tests for git operations."""

    def test_get_all_changed_files_deduplicates(self, agent):
        with patch.object(agent, "_get_modified_files", return_value=["src/a.py", "src/b.py"]), \
             patch.object(agent, "_get_created_files", return_value=["src/b.py", "src/c.py"]):
            result = agent._get_all_changed_files()
            assert result == ["src/a.py", "src/b.py", "src/c.py"]

    def test_is_test_file(self):
        assert CCBuilderAgent._is_test_file("test_counter.py") is True
        assert CCBuilderAgent._is_test_file("tests/test_counter.py") is True
        assert CCBuilderAgent._is_test_file("counter_test.py") is True
        assert CCBuilderAgent._is_test_file("counter.py") is False
        assert CCBuilderAgent._is_test_file("src/counter.py") is False

    def test_get_modified_files_subprocess_error(self, agent):
        with patch("subprocess.run", side_effect=subprocess.SubprocessError("fail")):
            result = agent._get_modified_files()
            assert result == []

    def test_get_created_files_subprocess_error(self, agent):
        with patch("subprocess.run", side_effect=subprocess.SubprocessError("fail")):
            result = agent._get_created_files()
            assert result == []


# ============================================================================
# TestCCBuilderSchema
# ============================================================================


class TestCCBuilderSchema:
    """Tests for BUILDER_OUTPUT_SCHEMA."""

    def test_schema_has_required_fields(self):
        assert "commit_message" in BUILDER_OUTPUT_SCHEMA["properties"]
        assert "spec_changes" in BUILDER_OUTPUT_SCHEMA["properties"]
        assert "notes" in BUILDER_OUTPUT_SCHEMA["properties"]
        assert "commit_message" in BUILDER_OUTPUT_SCHEMA["required"]
        assert "spec_changes" in BUILDER_OUTPUT_SCHEMA["required"]

    def test_spec_changes_schema(self):
        items_schema = BUILDER_OUTPUT_SCHEMA["properties"]["spec_changes"]["items"]
        assert "requirement_id" in items_schema["properties"]
        assert "change_type" in items_schema["properties"]
        assert items_schema["properties"]["change_type"]["enum"] == [
            "clarify", "add", "modify", "remove"
        ]


# ============================================================================
# TestCCBuilderInvoke
# ============================================================================


class TestCCBuilderInvoke:
    """Tests for invoke() method (lightweight SDK session)."""

    @pytest.mark.asyncio
    async def test_invoke_sdk_error_returns_empty(self, agent):
        """When SDK import fails, invoke should return empty result."""
        with patch.dict("sys.modules", {"claude_code_sdk": None}):
            result_text, metrics = await agent.invoke("Fix this code")

            assert result_text == ""
            assert metrics.success is False

    @pytest.mark.asyncio
    async def test_invoke_success(self, agent):
        """Test invoke with mocked query() async generator."""
        from claude_code_sdk import ResultMessage

        mock_result = MagicMock(spec=ResultMessage)
        mock_result.result = "Fixed the issue"
        mock_result.is_error = False
        mock_result.duration_ms = 3000
        mock_result.total_cost_usd = 0.05
        mock_result.usage = {"input_tokens": 500, "output_tokens": 200}
        mock_result.subtype = "result"

        async def mock_query(**kwargs):
            yield mock_result

        with patch("claude_code_sdk.query", side_effect=mock_query):
            result_text, metrics = await agent.invoke("Fix this code")

            assert result_text == "Fixed the issue"
            assert metrics.success is True
