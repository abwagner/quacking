"""Tests for Builder Agent."""

import json
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from quacking.agents.base import AgentMetrics
from quacking.agents.builder import (
    BuilderAgent,
    BuilderStepResult,
    FileChange,
)
from quacking.core.models import (
    BuilderContext,
    BuilderOutput,
    BuildStep,
)


class TestFileChange:
    """Tests for FileChange dataclass."""

    def test_create_file_change(self):
        change = FileChange(
            path="src/main.py",
            action="create",
            content="print('hello')",
        )

        assert change.path == "src/main.py"
        assert change.action == "create"
        assert change.content == "print('hello')"

    def test_file_change_default_content(self):
        change = FileChange(path="file.txt", action="delete")
        assert change.content is None

    def test_modify_action(self):
        change = FileChange(path="config.py", action="modify", content="new content")
        assert change.action == "modify"


class TestBuilderStepResult:
    """Tests for BuilderStepResult dataclass."""

    def test_create_successful_result(self):
        output = BuilderOutput(
            step_id="step-1",
            files_created=["src/main.py"],
            files_modified=[],
            tests_created=["tests/test_main.py"],
            commit_message="Add main module",
        )
        metrics = AgentMetrics(agent_type="builder", model="test")
        file_changes = [FileChange(path="src/main.py", action="create", content="code")]

        result = BuilderStepResult(
            step_id="step-1",
            output=output,
            file_changes=file_changes,
            commit_message="Add main module",
            metrics=metrics,
            success=True,
        )

        assert result.step_id == "step-1"
        assert result.success is True
        assert result.error is None
        assert len(result.file_changes) == 1

    def test_create_failed_result(self):
        output = BuilderOutput(
            step_id="step-2",
            files_created=[],
            files_modified=[],
            tests_created=[],
            commit_message="",
        )
        metrics = AgentMetrics(agent_type="builder", model="test", success=False)

        result = BuilderStepResult(
            step_id="step-2",
            output=output,
            file_changes=[],
            commit_message="",
            metrics=metrics,
            success=False,
            error="API timeout",
        )

        assert result.success is False
        assert result.error == "API timeout"


class TestBuilderAgentAnalysisModel:
    """Tests for analysis model configuration."""

    def test_analysis_model_stored(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            builder = BuilderAgent(
                model="claude-opus-4-6",
                analysis_model="claude-haiku-4-5-20251001",
                analysis_max_tokens=4096,
            )
        assert builder._analysis_model == "claude-haiku-4-5-20251001"
        assert builder._analysis_max_tokens == 4096
        assert builder.model == "claude-opus-4-6"

    def test_no_analysis_model_by_default(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            builder = BuilderAgent(model="claude-opus-4-6")
        assert builder._analysis_model is None

    @pytest.mark.asyncio
    async def test_analyze_step_swaps_model(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            builder = BuilderAgent(
                model="claude-opus-4-6",
                analysis_model="claude-haiku-4-5-20251001",
                analysis_max_tokens=2048,
            )

        # Mock invoke to capture which model is set during the call
        captured_model = None
        captured_max_tokens = None

        async def mock_invoke(prompt):
            nonlocal captured_model, captured_max_tokens
            captured_model = builder.model
            captured_max_tokens = builder.max_tokens
            return ('{"complexity": "low", "proposed_files": []}', AgentMetrics(
                agent_type="builder", model=captured_model,
                input_tokens=100, output_tokens=50,
            ))

        builder.invoke = mock_invoke

        context = BuilderContext(
            specification="test spec",
            feedback="",
            codebase_path=Path("/tmp/test"),
            current_step=BuildStep(
                step_id="step-1", component="auth",
                description="Test", requirements=["REQ-001"], dependencies=[],
            ),
        )

        await builder.analyze_step(context)

        # During the call, model should have been swapped to haiku
        assert captured_model == "claude-haiku-4-5-20251001"
        assert captured_max_tokens == 2048
        # After the call, model should be restored to opus
        assert builder.model == "claude-opus-4-6"

    @pytest.mark.asyncio
    async def test_analyze_step_restores_model_on_error(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            builder = BuilderAgent(
                model="claude-opus-4-6",
                analysis_model="claude-haiku-4-5-20251001",
            )

        async def mock_invoke_error(prompt):
            raise RuntimeError("API error")

        builder.invoke = mock_invoke_error

        context = BuilderContext(
            specification="test spec",
            feedback="",
            codebase_path=Path("/tmp/test"),
            current_step=BuildStep(
                step_id="step-1", component="auth",
                description="Test", requirements=["REQ-001"], dependencies=[],
            ),
        )

        with pytest.raises(RuntimeError):
            await builder.analyze_step(context)

        # Model should be restored even after error
        assert builder.model == "claude-opus-4-6"


class TestBuilderAgent:
    """Tests for BuilderAgent class."""

    @pytest.fixture
    def builder(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield BuilderAgent(model="test-model")

    def test_agent_type(self, builder):
        assert builder.agent_type == "builder"

    def test_default_system_prompt(self, builder):
        prompt = builder._default_system_prompt()
        assert "Builder Agent" in prompt
        assert "Verification-Driven Development" in prompt
        assert "Builder Specification" in prompt

    def test_set_spec_in_system_prompt(self, builder):
        spec = "REQ-001: Users can login\nREQ-002: Users can logout\n" * 50
        builder.set_spec_in_system_prompt(spec)
        assert "Builder Specification" in builder.system_prompt
        assert "REQ-001" in builder.system_prompt
        assert "Builder Agent" in builder.system_prompt  # Base prompt still there
        # Should be substantially larger than default
        assert len(builder.system_prompt) > 2000

    def test_set_spec_in_system_prompt_preserves_base(self, builder):
        base = builder._default_system_prompt()
        builder.set_spec_in_system_prompt("small spec")
        assert builder.system_prompt.startswith(base)


class TestBuilderAgentPromptBuilding:
    """Tests for prompt building methods."""

    @pytest.fixture
    def builder(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield BuilderAgent(model="test-model")

    @pytest.fixture
    def context(self):
        step = BuildStep(
            step_id="step-1",
            component="auth",
            description="Implement user authentication",
            requirements=["REQ-001", "REQ-002"],
            dependencies=[],
        )
        return BuilderContext(
            specification="# Spec\n\n## Auth\nREQ-001: Users can login\nREQ-002: Users can logout",
            feedback="",
            codebase_path=Path("/project/src"),
            current_step=step,
        )

    def test_build_step_prompt(self, builder, context):
        prompt = builder._build_step_prompt(context)

        assert "step-1" in prompt
        assert "Implement user authentication" in prompt
        assert "REQ-001" in prompt
        assert "REQ-002" in prompt
        assert "Respond with JSON" in prompt

    def test_build_step_prompt_with_feedback(self, builder, context):
        context.feedback = "Add better error handling"
        prompt = builder._build_step_prompt(context)

        assert "Current Feedback" in prompt
        assert "Add better error handling" in prompt

    def test_build_step_prompt_with_dependencies(self, builder, context):
        context.current_step.dependencies = ["step-0"]
        prompt = builder._build_step_prompt(context)

        assert "Dependencies" in prompt
        assert "step-0" in prompt

    def test_build_step_prompt_with_previous_summary(self, builder, context):
        context.previous_steps_summary = "Previous work completed auth models."
        prompt = builder._build_step_prompt(context)

        assert "Previous Steps Summary" in prompt
        assert "auth models" in prompt

    def test_build_step_prompt_ci_fix_mode(self, builder, context):
        """When ci_feedback AND existing_file_contents are present, uses fix mode."""
        context.ci_feedback = "FAILED tests/test_auth.py::test_login - AssertionError"
        context.existing_file_contents = {
            "auth/login.py": "def login():\n    pass\n",
            "tests/test_auth.py": "def test_login():\n    assert login() == True\n",
        }
        prompt = builder._build_step_prompt(context)

        # Fix mode header
        assert "Fix CI Failures" in prompt
        # CI output included
        assert "FAILED tests/test_auth.py" in prompt
        # Existing files included with their content
        assert "Current Project Source" in prompt
        assert "auth/login.py" in prompt
        assert "def login():" in prompt
        assert "tests/test_auth.py" in prompt
        assert "def test_login():" in prompt
        # Fix mode instructions
        assert "Fix ONLY the failing tests" in prompt
        assert "Do NOT rewrite files" in prompt
        assert "minimum changes" in prompt
        # Should NOT have full implementation instructions
        assert "Implement this step completely" not in prompt

    def test_build_step_prompt_ci_feedback_without_files_falls_back(self, builder, context):
        """When ci_feedback is present but no existing files, falls back to full prompt."""
        context.ci_feedback = "FAILED tests/test_auth.py::test_login"
        prompt = builder._build_step_prompt(context)

        # Uses full prompt with CI feedback section
        assert "Previous CI Failure" in prompt
        assert "FAILED tests/test_auth.py" in prompt
        # Still uses full implementation instructions
        assert "Implement this step completely" in prompt

    def test_build_ci_fix_prompt_stable_before_volatile(self, builder, context):
        """Stable content (spec, files) should appear before volatile CI output."""
        context.ci_feedback = "FAILED tests/test_auth.py::test_login - AssertionError"
        context.existing_file_contents = {
            "auth/login.py": "def login():\n    pass\n",
        }
        prompt = builder._build_step_prompt(context)

        spec_pos = prompt.index("Specification")
        source_pos = prompt.index("Current Project Source")
        ci_pos = prompt.index("CI Failure Output")
        instructions_pos = prompt.index("Instructions")

        # Stable content first, then CI output, then instructions
        assert spec_pos < source_pos < ci_pos < instructions_pos

    def test_build_ci_fix_prompt_includes_broken_files(self, builder, context):
        """Fix mode includes broken_file_contents not already in existing_file_contents."""
        context.ci_feedback = "ImportError: cannot import name 'helper' from 'auth.utils'"
        context.existing_file_contents = {
            "auth/login.py": "from auth.utils import helper\n",
        }
        context.broken_file_contents = {
            "auth/login.py": "from auth.utils import helper\n",  # duplicate - should be excluded
            "auth/utils.py": "# utils module\n",  # extra - should be included
        }
        prompt = builder._build_step_prompt(context)

        assert "Additional Files Referenced in Errors" in prompt
        assert "auth/utils.py" in prompt

    def test_build_analysis_prompt(self, builder, context):
        prompt = builder._build_analysis_prompt(context)

        assert "Analyze Build Step" in prompt
        assert "step-1" in prompt
        assert "proposed_files" in prompt
        assert "DO NOT generate any code yet" in prompt

    def test_build_manifest_prompt(self, builder, context):
        prompt = builder._build_manifest_prompt(context)

        assert "File Planning" in prompt
        assert "step-1" in prompt
        assert "DO NOT include file contents yet" in prompt


class TestBuilderAgentSpecExtraction:
    """Tests for spec extraction."""

    @pytest.fixture
    def builder(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield BuilderAgent(model="test-model")

    def test_extract_relevant_spec_with_requirements(self, builder):
        spec = """# Specification

## Authentication
REQ-001: Users must be able to log in with email and password.
Additional details about auth flow.

## Database
REQ-002: Use PostgreSQL for storage.
Database configuration info.

## API
REQ-003: REST API endpoints.
"""
        extracted = builder._extract_relevant_spec(spec, ["REQ-001"])

        assert "Authentication" in extracted
        assert "REQ-001" in extracted

    def test_extract_relevant_spec_no_requirements(self, builder):
        spec = "Full specification text here"
        extracted = builder._extract_relevant_spec(spec, [])

        assert extracted == spec

    def test_extract_relevant_spec_no_matches(self, builder):
        spec = "Short spec without matching requirements"
        extracted = builder._extract_relevant_spec(spec, ["REQ-999"])

        # Should return truncated full spec when no matches
        assert extracted == spec


class TestBuilderAgentResponseParsing:
    """Tests for response parsing methods."""

    @pytest.fixture
    def builder(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield BuilderAgent(model="test-model")

    def test_parse_step_response_success(self, builder):
        response = json.dumps(
            {
                "files": [
                    {"path": "src/auth.py", "action": "create", "content": "class Auth: pass"},
                    {"path": "src/config.py", "action": "modify", "content": "CONFIG = {}"},
                ],
                "tests": ["tests/test_auth.py"],
                "spec_changes": [],
                "commit_message": "Add authentication module",
                "notes": "Implemented basic auth",
            }
        )
        metrics = AgentMetrics(
            agent_type="builder", model="test", input_tokens=100, output_tokens=200
        )

        result = builder._parse_step_response("step-1", response, metrics)

        assert result.success is True
        assert result.step_id == "step-1"
        assert len(result.file_changes) == 2
        assert result.output.files_created == ["src/auth.py"]
        assert result.output.files_modified == ["src/config.py"]
        assert result.commit_message == "Add authentication module"

    def test_parse_step_response_with_spec_changes(self, builder):
        response = json.dumps(
            {
                "files": [{"path": "src/api.py", "action": "create", "content": "api code"}],
                "tests": [],
                "spec_changes": [
                    {
                        "id": "SC-1",
                        "change_type": "clarification",
                        "section": "API",
                        "proposed_text": "API should support pagination",
                        "rationale": "Not specified but needed",
                    }
                ],
                "commit_message": "Add API",
                "notes": None,
            }
        )
        metrics = AgentMetrics(agent_type="builder", model="test")

        result = builder._parse_step_response("step-2", response, metrics)

        assert len(result.output.spec_changes) == 1
        assert result.output.spec_changes[0].change_type == "clarification"

    def test_parse_step_response_with_patches(self, builder):
        response = json.dumps(
            {
                "files": [
                    {
                        "path": "src/calc.py",
                        "action": "patch",
                        "patches": [
                            {"search": "return a - b", "replace": "return a + b"},
                        ],
                    },
                    {
                        "path": "src/new.py",
                        "action": "create",
                        "content": "new file content",
                    },
                ],
                "tests": [],
                "spec_changes": [],
                "commit_message": "Fix subtraction bug",
                "notes": "Changed minus to plus",
            }
        )
        metrics = AgentMetrics(agent_type="builder", model="test")

        result = builder._parse_step_response("step-1", response, metrics)

        assert result.success is True
        assert len(result.file_changes) == 2

        # Patch file change
        patch_change = result.file_changes[0]
        assert patch_change.action == "patch"
        assert patch_change.patches == [{"search": "return a - b", "replace": "return a + b"}]
        assert patch_change.content is None

        # Create file change
        create_change = result.file_changes[1]
        assert create_change.action == "create"
        assert create_change.content == "new file content"

        # Patch action classified as modified
        assert "src/calc.py" in result.output.files_modified
        assert "src/new.py" in result.output.files_created

    def test_parse_step_response_invalid_json_recovery(self, builder):
        # Truncated/invalid JSON that should trigger recovery
        response = '{"files": [{"path": "src/main.py", "action": "create", "content": "code"}], "commit_message": "test"'
        metrics = AgentMetrics(agent_type="builder", model="test")

        result = builder._parse_step_response("step-3", response, metrics)

        # Should still extract what it can
        assert result.step_id == "step-3"


class TestBuilderAgentFileContentParsing:
    """Tests for file content parsing."""

    @pytest.fixture
    def builder(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield BuilderAgent(model="test-model")

    def test_parse_file_content_response_with_code_block(self, builder):
        response = """Here's the file content:

```python
def main():
    print("Hello, World!")

if __name__ == "__main__":
    main()
```
"""
        content = builder._parse_file_content_response(response, "main.py")

        assert "def main():" in content
        assert "print(" in content

    def test_parse_file_content_response_no_language(self, builder):
        response = """```
plain content here
```"""
        content = builder._parse_file_content_response(response, "file.txt")

        assert content == "plain content here"

    def test_parse_file_content_response_no_code_block(self, builder):
        response = "just raw content without code blocks"
        content = builder._parse_file_content_response(response, "file.txt")

        assert content == "just raw content without code blocks"

    def test_parse_file_content_response_empty(self, builder):
        response = "```\n```"
        content = builder._parse_file_content_response(response, "file.txt")

        # Empty content should return None or empty
        assert content is None or content == ""


class TestBuilderAgentManifestParsing:
    """Tests for manifest parsing."""

    @pytest.fixture
    def builder(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield BuilderAgent(model="test-model")

    def test_parse_manifest_response_success(self, builder):
        response = json.dumps(
            {
                "files": [
                    {"path": "src/main.py", "action": "create", "description": "Entry point"},
                    {"path": "src/utils.py", "action": "create", "description": "Utilities"},
                ],
                "commit_message": "Initial implementation",
                "spec_changes": [],
            }
        )

        manifest = builder._parse_manifest_response(response)

        assert len(manifest["files"]) == 2
        assert manifest["commit_message"] == "Initial implementation"
        assert manifest["spec_changes"] == []

    def test_parse_manifest_response_malformed(self, builder):
        # Malformed JSON that should trigger fallback
        response = 'Some text with "path": "src/file.py" embedded'

        manifest = builder._parse_manifest_response(response)

        # Should extract what it can
        assert "files" in manifest
        assert manifest["commit_message"] == "Implement step"


class TestBuilderAgentTruncatedJsonRecovery:
    """Tests for truncated JSON recovery."""

    @pytest.fixture
    def builder(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield BuilderAgent(model="test-model")

    def test_recover_truncated_json_complete_files(self, builder):
        # JSON with complete file objects but truncated overall
        response = """```json
{
  "files": [
    {"path": "src/main.py", "action": "create", "content": "print('hello')"},
    {"path": "src/utils.py", "action": "create", "content": "def util(): pass"}
  ],
  "commit_message": "Add files",
  "spec_changes"""  # Truncated

        result = builder._recover_truncated_json(response, "step-1")

        assert len(result["files"]) == 2
        assert result["files"][0]["path"] == "src/main.py"
        assert result["commit_message"] == "Add files"

    def test_recover_truncated_json_partial_file(self, builder):
        # JSON with one complete file and one truncated
        response = """{"files": [
    {"path": "complete.py", "action": "create", "content": "code"},
    {"path": "incomplete.py", "action": "create", "content": "partial co"""

        result = builder._recover_truncated_json(response, "step-2")

        # Should only recover the complete file
        assert len(result["files"]) == 1
        assert result["files"][0]["path"] == "complete.py"

    def test_recover_truncated_json_no_files_array(self, builder):
        response = "Invalid response without files"

        result = builder._recover_truncated_json(response, "step-3")

        assert result["files"] == []


class TestBuilderAgentChunkedResult:
    """Tests for building chunked results."""

    @pytest.fixture
    def builder(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield BuilderAgent(model="test-model")

    def test_build_chunked_result(self, builder):
        file_changes = [
            FileChange(path="src/main.py", action="create", content="code1"),
            FileChange(path="src/test_main.py", action="create", content="test code"),
            FileChange(path="src/config.py", action="modify", content="config"),
        ]
        manifest = {
            "commit_message": "Implement feature",
            "spec_changes": [],
        }
        metrics = AgentMetrics(
            agent_type="builder",
            model="test",
            input_tokens=500,
            output_tokens=1000,
        )

        result = builder._build_chunked_result("step-1", file_changes, manifest, metrics)

        assert result.step_id == "step-1"
        assert result.success is True
        assert len(result.file_changes) == 3
        assert "src/main.py" in result.output.files_created
        assert "src/test_main.py" in result.output.files_created
        assert "src/config.py" in result.output.files_modified
        assert "src/test_main.py" in result.output.tests_created  # Full path contains "test"

    def test_build_chunked_result_no_files(self, builder):
        file_changes = []
        manifest = {"commit_message": "Empty", "spec_changes": []}
        metrics = AgentMetrics(agent_type="builder", model="test")

        result = builder._build_chunked_result("step-2", file_changes, manifest, metrics)

        assert result.success is False
        assert result.error == "No files generated"


class TestApplyPatches:
    """Tests for _apply_patches static method."""

    def test_single_patch(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            f = Path(tmpdir) / "test.py"
            f.write_text("def hello():\n    return 'world'\n")
            result = BuilderAgent._apply_patches(f, [
                {"search": "return 'world'", "replace": "return 'universe'"},
            ])
            assert "return 'universe'" in result
            assert "return 'world'" not in result

    def test_multiple_patches(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            f = Path(tmpdir) / "test.py"
            f.write_text("a = 1\nb = 2\nc = 3\n")
            result = BuilderAgent._apply_patches(f, [
                {"search": "a = 1", "replace": "a = 10"},
                {"search": "c = 3", "replace": "c = 30"},
            ])
            assert result == "a = 10\nb = 2\nc = 30\n"

    def test_empty_search_skipped(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            f = Path(tmpdir) / "test.py"
            f.write_text("original\n")
            result = BuilderAgent._apply_patches(f, [
                {"search": "", "replace": "ignored"},
            ])
            assert result == "original\n"

    def test_search_not_found_raises(self):
        from quacking.agents.base import AgentError
        with tempfile.TemporaryDirectory() as tmpdir:
            f = Path(tmpdir) / "test.py"
            f.write_text("original content\n")
            with pytest.raises(AgentError, match="not found"):
                BuilderAgent._apply_patches(f, [
                    {"search": "nonexistent text", "replace": "new"},
                ])

    def test_replaces_only_first_occurrence(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            f = Path(tmpdir) / "test.py"
            f.write_text("x = 1\nx = 1\n")
            result = BuilderAgent._apply_patches(f, [
                {"search": "x = 1", "replace": "x = 2"},
            ])
            assert result == "x = 2\nx = 1\n"


class TestBuilderAgentFileChanges:
    """Tests for applying file changes."""

    @pytest.fixture
    def builder(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield BuilderAgent(model="test-model")

    def test_apply_file_changes_create(self, builder):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_path = Path(tmpdir)
            changes = [
                FileChange(path="src/main.py", action="create", content="print('hello')"),
                FileChange(path="src/utils/helper.py", action="create", content="def help(): pass"),
            ]

            modified = builder.apply_file_changes(changes, project_path)

            assert len(modified) == 2
            assert (project_path / "src/main.py").exists()
            assert (project_path / "src/main.py").read_text() == "print('hello')"
            assert (project_path / "src/utils/helper.py").exists()

    def test_apply_file_changes_modify(self, builder):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_path = Path(tmpdir)

            # Create existing file
            (project_path / "existing.py").write_text("old content")

            changes = [
                FileChange(path="existing.py", action="modify", content="new content"),
            ]

            modified = builder.apply_file_changes(changes, project_path)

            assert len(modified) == 1
            assert (project_path / "existing.py").read_text() == "new content"

    def test_apply_file_changes_delete(self, builder):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_path = Path(tmpdir)

            # Create file to delete
            (project_path / "to_delete.py").write_text("content")

            changes = [
                FileChange(path="to_delete.py", action="delete"),
            ]

            modified = builder.apply_file_changes(changes, project_path)

            assert len(modified) == 1
            assert not (project_path / "to_delete.py").exists()

    def test_apply_file_changes_delete_nonexistent(self, builder):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_path = Path(tmpdir)
            changes = [
                FileChange(path="nonexistent.py", action="delete"),
            ]

            # Should not raise
            modified = builder.apply_file_changes(changes, project_path)
            assert len(modified) == 0

    def test_apply_file_changes_creates_directories(self, builder):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_path = Path(tmpdir)
            changes = [
                FileChange(path="deep/nested/dir/file.py", action="create", content="code"),
            ]

            modified = builder.apply_file_changes(changes, project_path)

            assert (project_path / "deep/nested/dir/file.py").exists()

    def test_apply_file_changes_patch_action(self, builder):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_path = Path(tmpdir)
            (project_path / "src").mkdir()
            (project_path / "src" / "calc.py").write_text(
                "def add(a, b):\n    return a - b\n"
            )

            changes = [
                FileChange(
                    path="src/calc.py",
                    action="patch",
                    patches=[{"search": "return a - b", "replace": "return a + b"}],
                ),
            ]

            modified = builder.apply_file_changes(changes, project_path)
            assert len(modified) == 1
            assert (project_path / "src" / "calc.py").read_text() == (
                "def add(a, b):\n    return a + b\n"
            )

    def test_apply_file_changes_patch_fallback_to_content(self, builder):
        """When patch fails, falls back to full content if available."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_path = Path(tmpdir)
            (project_path / "file.py").write_text("original\n")

            changes = [
                FileChange(
                    path="file.py",
                    action="patch",
                    patches=[{"search": "nonexistent", "replace": "x"}],
                    content="fallback content\n",
                ),
            ]

            modified = builder.apply_file_changes(changes, project_path)
            assert len(modified) == 1
            assert (project_path / "file.py").read_text() == "fallback content\n"

    def test_apply_file_changes_patch_no_fallback(self, builder):
        """When patch fails and no content fallback, file is unchanged."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_path = Path(tmpdir)
            (project_path / "file.py").write_text("original\n")

            changes = [
                FileChange(
                    path="file.py",
                    action="patch",
                    patches=[{"search": "nonexistent", "replace": "x"}],
                ),
            ]

            modified = builder.apply_file_changes(changes, project_path)
            assert len(modified) == 0
            assert (project_path / "file.py").read_text() == "original\n"


class TestBuilderAgentExecution:
    """Tests for step execution."""

    @pytest.fixture
    def builder(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            agent = BuilderAgent(model="test-model")
            yield agent

    @pytest.fixture
    def context(self):
        step = BuildStep(
            step_id="step-1",
            component="auth",
            description="Implement authentication",
            requirements=["REQ-001"],
            dependencies=[],
        )
        return BuilderContext(
            specification="# Spec\nREQ-001: Auth required",
            feedback="",
            codebase_path=Path("/project/src"),
            current_step=step,
        )

    @pytest.mark.asyncio
    async def test_execute_step_simple_success(self, builder, context):
        # Mock the invoke method
        mock_response = json.dumps(
            {
                "files": [{"path": "src/auth.py", "action": "create", "content": "auth code"}],
                "tests": [],
                "spec_changes": [],
                "commit_message": "Add auth",
                "notes": None,
            }
        )
        builder.invoke = AsyncMock(
            return_value=(
                mock_response,
                AgentMetrics(
                    agent_type="builder", model="test", input_tokens=100, output_tokens=200
                ),
            )
        )

        result = await builder.execute_step(context)

        assert result.success is True
        assert result.step_id == "step-1"
        assert len(result.file_changes) == 1

    @pytest.mark.asyncio
    async def test_execute_step_with_sub_tasks(self, builder, context):
        # Use dict format for files as expected by _build_file_content_prompt
        sub_tasks = [
            {
                "id": "subtask-1",
                "files": [
                    {"path": "src/auth.py", "description": "Auth module", "action": "create"}
                ],
                "description": "Create auth module",
            }
        ]

        # Mock invoke for file content generation
        builder.invoke = AsyncMock(
            return_value=(
                "```python\nclass Auth:\n    pass\n```",
                AgentMetrics(
                    agent_type="builder", model="test", input_tokens=50, output_tokens=100
                ),
            )
        )

        result = await builder.execute_step(context, sub_tasks=sub_tasks)

        assert result.success is True
        assert len(result.file_changes) == 1
        assert result.file_changes[0].path == "src/auth.py"

    @pytest.mark.asyncio
    async def test_execute_step_error_handling(self, builder, context):
        # Mock invoke to raise an error
        builder.invoke = AsyncMock(side_effect=Exception("API Error"))

        result = await builder.execute_step(context)

        assert result.success is False
        assert "API Error" in result.error

    @pytest.mark.asyncio
    async def test_analyze_step(self, builder, context):
        mock_response = json.dumps(
            {
                "understanding": "Need to implement auth with login/logout",
                "proposed_files": [
                    {"path": "src/auth.py", "action": "create", "description": "Auth module"},
                ],
                "components": ["authentication"],
                "complexity": "medium",
                "notes": None,
            }
        )
        builder.invoke = AsyncMock(
            return_value=(
                mock_response,
                AgentMetrics(
                    agent_type="builder", model="test", input_tokens=100, output_tokens=150
                ),
            )
        )

        analysis = await builder.analyze_step(context)

        assert "understanding" in analysis
        assert len(analysis["proposed_files"]) == 1
        assert analysis["complexity"] == "medium"
        assert "metrics" in analysis


class TestBuilderAgentFeedback:
    """Tests for feedback processing."""

    @pytest.fixture
    def builder(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield BuilderAgent(model="test-model")

    @pytest.mark.asyncio
    async def test_process_feedback(self, builder):
        builder.invoke = AsyncMock(
            return_value=(
                "I understand the feedback. I will add better error handling.",
                AgentMetrics(agent_type="builder", model="test"),
            )
        )

        response = await builder.process_feedback(
            "Add better error handling for edge cases", "step-1"
        )

        assert "feedback" in response.lower() or "error handling" in response.lower()
        builder.invoke.assert_called_once()
