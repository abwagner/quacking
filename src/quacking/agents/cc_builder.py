"""
Claude Code Builder Agent for Quacking VDD Framework.

Uses the Claude Agent SDK's query() function to execute build steps.
The CC builder reads, writes, edits, and tests files directly using
Claude Code's native tools. The orchestrator detects changes via git diff
and the existing commit/CI/review pipeline continues unchanged.

This agent is opt-in via config flag (cc_builder.enabled), CLI flag
(--cc-builder), or env var (QUACKING_CC_BUILDER=1).
"""

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from quacking.agents.base import AgentMetrics
from quacking.agents.builder import (
    BuilderStepResult,
    FileChange,
    SubtaskResult,
)
from quacking.core.config import CCBuilderConfig, QuackingConfig
from quacking.core.logging import get_logger
from quacking.core.models import (
    BuilderContext,
    BuilderOutput,
    SpecChangeProposal,
)

logger = get_logger(__name__)

# Structured output schema for SDK sessions
BUILDER_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "commit_message": {"type": "string"},
        "spec_changes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "requirement_id": {"type": "string"},
                    "change_type": {
                        "type": "string",
                        "enum": ["clarify", "add", "modify", "remove"],
                    },
                    "description": {"type": "string"},
                    "rationale": {"type": "string"},
                },
                "required": [
                    "requirement_id",
                    "change_type",
                    "description",
                    "rationale",
                ],
            },
        },
        "notes": {"type": "string"},
    },
    "required": ["commit_message", "spec_changes"],
}


class CCBuilderAgent:
    """
    Builder Agent that uses Claude Agent SDK (Claude Code) sessions.

    Each method that performs building (execute_step, execute_subtask,
    address_findings) creates a fresh SDK query() session. The SDK agent
    reads, writes, and edits project files directly. After the session
    completes, file_changes are populated from git diff so existing
    orchestrator checks work.

    Does NOT extend PersistentAgent — uses SDK sessions, not direct
    API calls. No conversation history to maintain.
    """

    def __init__(self, config: QuackingConfig, cc_config: CCBuilderConfig):
        self._config = config
        self._cc_config = cc_config
        self._spec: str = ""
        self._step_id: str | None = None
        self._phase: str | None = None
        self._project_id: str | None = None
        self._subtask_id: str | None = None

    @property
    def agent_type(self) -> str:
        return "cc_builder"

    # =========================================================================
    # Interface compatibility (called by orchestrator)
    # =========================================================================

    def set_spec_in_system_prompt(self, spec: str) -> None:
        """Store spec for prompt construction."""
        self._spec = spec

    def set_step_context(
        self,
        step_id: str | None,
        phase: str | None = None,
        project_id: str | None = None,
        subtask_id: str | None = None,
    ) -> None:
        """Set the current step context."""
        self._step_id = step_id
        self._phase = phase
        if project_id:
            self._project_id = project_id
        self._subtask_id = subtask_id

    def clear_step_context(self) -> None:
        """Clear the step context."""
        self._step_id = None
        self._phase = None
        self._subtask_id = None

    def get_conversation_history(self) -> list[Any]:
        """No conversation history — each SDK session is fresh."""
        return []

    def reset_conversation(self) -> None:
        """No-op — no conversation to reset."""
        pass

    def condense_last_exchange(
        self,
        user_summary: str | None = None,
        assistant_summary: str | None = None,
    ) -> None:
        """No-op — no conversation history to condense."""
        pass

    # =========================================================================
    # Core execution
    # =========================================================================

    async def execute_step(
        self,
        context: BuilderContext,
        sub_tasks: list[dict[str, Any]] | None = None,
    ) -> BuilderStepResult:
        """Execute a build step using an SDK session."""
        step = context.current_step

        try:
            system_prompt = self._build_system_prompt(context)
            user_prompt = self._build_step_prompt(context)

            result, messages = await self._run_sdk_session(system_prompt, user_prompt)

            return self._extract_result(step.step_id, result, messages)

        except Exception as e:
            logger.error(
                "cc_builder_execution_error",
                error=str(e),
                step_id=step.step_id,
                exc_info=True,
            )
            return BuilderStepResult(
                step_id=step.step_id,
                output=BuilderOutput(
                    step_id=step.step_id,
                    files_created=[],
                    files_modified=[],
                    tests_created=[],
                    commit_message="",
                ),
                file_changes=[],
                commit_message="",
                metrics=AgentMetrics(
                    agent_type="cc_builder",
                    model=self._config.models.builder,
                    success=False,
                    error=str(e),
                ),
                success=False,
                error=str(e),
            )

    async def execute_subtask(
        self,
        context: BuilderContext,
        sub_task: dict[str, Any],
        subtask_index: int,
        total_subtasks: int,
    ) -> SubtaskResult:
        """Execute a single subtask using an SDK session."""
        step = context.current_step
        sub_task_id = sub_task.get("id", f"sub-{subtask_index + 1}")

        logger.info(
            "cc_builder_executing_subtask",
            subtask_num=subtask_index + 1,
            total_subtasks=total_subtasks,
            subtask_id=sub_task_id,
        )

        try:
            system_prompt = self._build_system_prompt(context)
            user_prompt = self._build_subtask_prompt(
                context, sub_task, subtask_index, total_subtasks
            )

            result, messages = await self._run_sdk_session(system_prompt, user_prompt)

            # Get changed files from git
            changed_files = self._get_all_changed_files()
            file_changes = [
                FileChange(path=f, action="modify", content=None)
                for f in changed_files
            ]

            metrics = self._extract_metrics(result)

            return SubtaskResult(
                subtask_id=sub_task_id,
                file_changes=file_changes,
                metrics=metrics,
                success=True,
            )

        except Exception as e:
            logger.error(
                "cc_builder_subtask_error",
                error=str(e),
                subtask_id=sub_task_id,
                step_id=step.step_id,
                exc_info=True,
            )
            return SubtaskResult(
                subtask_id=sub_task_id,
                file_changes=[],
                metrics=AgentMetrics(
                    agent_type="cc_builder",
                    model=self._config.models.builder,
                    success=False,
                    error=str(e),
                ),
                success=False,
                error=str(e),
            )

    async def address_findings(
        self,
        context: BuilderContext,
        findings: list[dict[str, Any]],
        round_num: int,
    ) -> BuilderStepResult:
        """Address review findings using an SDK session."""
        step = context.current_step

        logger.info(
            "cc_builder_addressing_findings",
            step_id=step.step_id,
            round_num=round_num,
            findings_count=len(findings),
        )

        try:
            system_prompt = self._build_system_prompt(context)
            user_prompt = self._build_findings_prompt(context, findings, round_num)

            result, messages = await self._run_sdk_session(system_prompt, user_prompt)

            return self._extract_result(step.step_id, result, messages)

        except Exception as e:
            logger.error(
                "cc_builder_findings_error",
                error=str(e),
                step_id=step.step_id,
                exc_info=True,
            )
            return BuilderStepResult(
                step_id=step.step_id,
                output=BuilderOutput(
                    step_id=step.step_id,
                    files_created=[],
                    files_modified=[],
                    tests_created=[],
                    commit_message="",
                ),
                file_changes=[],
                commit_message="",
                metrics=AgentMetrics(
                    agent_type="cc_builder",
                    model=self._config.models.builder,
                    success=False,
                    error=str(e),
                ),
                success=False,
                error=str(e),
            )

    async def analyze_step(self, context: BuilderContext) -> dict[str, Any]:
        """Analyze a step using direct Anthropic API (lightweight Haiku call).

        Step analysis is a classification task — no benefit from SDK tool use.
        Uses AsyncAnthropic directly for efficiency.
        """
        step = context.current_step
        logger.info("cc_builder_analyzing_step", step_id=step.step_id)

        prompt = self._build_analysis_prompt(context)

        import anthropic

        client = anthropic.AsyncAnthropic(api_key=self._config.anthropic_api_key)

        try:
            response = await client.messages.create(
                model=self._config.models.analysis,
                max_tokens=4096,
                messages=[{"role": "user", "content": prompt}],
            )

            text = ""
            if response.content:
                first_block = response.content[0]
                if hasattr(first_block, "text"):
                    text = first_block.text

            analysis: dict[str, Any]
            try:
                analysis = json.loads(text)
            except json.JSONDecodeError:
                # Try to extract JSON from markdown code block
                import re

                match = re.search(r"```(?:json)?\s*\n(.*?)```", text, re.DOTALL)
                if match:
                    analysis = json.loads(match.group(1))
                else:
                    analysis = {
                        "understanding": text[:500],
                        "proposed_files": [],
                        "components": [],
                        "complexity": "medium",
                    }

            analysis["metrics"] = {
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens,
            }

            logger.info(
                "cc_builder_analysis_complete",
                step_id=step.step_id,
                proposed_files=len(analysis.get("proposed_files", [])),
                complexity=analysis.get("complexity", "unknown"),
            )

            return analysis

        except Exception as e:
            logger.error(
                "cc_builder_analysis_error",
                error=str(e),
                step_id=step.step_id,
                exc_info=True,
            )
            return {
                "understanding": f"Analysis failed: {e}",
                "proposed_files": [],
                "components": [],
                "complexity": "medium",
                "metrics": {"input_tokens": 0, "output_tokens": 0},
            }

    def apply_file_changes(
        self,
        changes: list[FileChange],
        project_path: Path,
    ) -> list[str]:
        """Return changed files from git.

        CC builder writes files directly during the SDK session,
        so the changes parameter is ignored. Returns the list of
        files that were actually changed according to git.
        """
        return self._get_all_changed_files()

    async def invoke(
        self,
        prompt: str,
        step_id: str | None = None,
        phase: str | None = None,
    ) -> tuple[str, AgentMetrics]:
        """Lightweight SDK session for pre-commit fix or other one-off prompts.

        Returns (result_text, metrics) matching the standard builder interface.
        """
        try:
            from claude_code_sdk import (
                ClaudeCodeOptions,
                ResultMessage,
                query,
            )

            sdk_env = self._build_sdk_env()

            options = ClaudeCodeOptions(
                max_turns=10,
                model=self._config.models.builder,
                cwd=str(self._config.project_repo),
                permission_mode="bypassPermissions",
                env=sdk_env,
            )

            result_msg = None
            async for message in query(prompt=prompt, options=options):
                if isinstance(message, ResultMessage):
                    result_msg = message

            metrics = self._extract_metrics(result_msg)
            result_text = result_msg.result if result_msg and result_msg.result else ""
            return result_text, metrics

        except Exception as e:
            logger.error("cc_builder_invoke_error", error=str(e), exc_info=True)
            return "", AgentMetrics(
                agent_type="cc_builder",
                model=self._config.models.builder,
                success=False,
                error=str(e),
            )

    # =========================================================================
    # Internal: SDK session management
    # =========================================================================

    def _build_sdk_env(self) -> dict[str, str]:
        """Build environment dict for SDK subprocess.

        Auth modes (controlled by cc_builder.use_api_key_auth):
        - False (default): Strips ANTHROPIC_API_KEY so Claude Code falls
          back to OAuth/subscription auth (e.g., Claude Max plan).
        - True: Passes ANTHROPIC_API_KEY to the subprocess for per-token
          API billing. Uses config.anthropic_api_key if available,
          otherwise falls through to the process environment.

        Also unsets CLAUDECODE to allow nested sessions.
        """
        env: dict[str, str] = {}

        if self._cc_config.use_api_key_auth:
            # Explicitly pass API key for per-token billing
            api_key = self._config.anthropic_api_key
            if api_key:
                env["ANTHROPIC_API_KEY"] = api_key
            # If no key in config, let it inherit from process env
        else:
            # Strip API key so SDK uses subscription/OAuth auth
            if os.environ.get("ANTHROPIC_API_KEY"):
                env["ANTHROPIC_API_KEY"] = ""

        # Allow nested Claude Code sessions
        if os.environ.get("CLAUDECODE"):
            env["CLAUDECODE"] = ""

        return env

    async def _run_sdk_session(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> tuple[Any, list[Any]]:
        """Run an SDK query() session.

        Args:
            system_prompt: System prompt for the session
            user_prompt: User prompt for the session

        Returns:
            Tuple of (ResultMessage, list[messages])
        """
        from claude_code_sdk import (
            AssistantMessage,
            ClaudeCodeOptions,
            ResultMessage,
            query,
        )

        sdk_env = self._build_sdk_env()

        options = ClaudeCodeOptions(
            max_turns=self._cc_config.max_turns_per_step,
            system_prompt=system_prompt,
            model=self._config.models.builder,
            cwd=str(self._config.project_repo),
            permission_mode="bypassPermissions",
            env=sdk_env,
        )

        # Collect messages during streaming
        messages: list[Any] = []
        result_msg = None

        async for message in query(prompt=user_prompt, options=options):
            if isinstance(message, AssistantMessage):
                messages.append(message)
            elif isinstance(message, ResultMessage):
                result_msg = message

        if result_msg is None:
            raise RuntimeError("SDK session ended without a ResultMessage")

        return result_msg, messages

    def _sandbox_callback(
        self,
        tool_name: str,
        input_data: dict[str, Any],
    ) -> bool:
        """Sandbox callback that controls tool permissions.

        Denies writes to protected paths (.quacking/, canonical spec).
        Optionally blocks pytest if allow_builder_testing is False.

        Returns:
            True if the tool call is allowed, False to deny.
        """
        deny_paths = self._cc_config.sandbox_deny_paths

        # Check Write/Edit tools
        if tool_name in ("Write", "Edit"):
            file_path = input_data.get("file_path", "")
            for deny_path in deny_paths:
                if deny_path in file_path:
                    logger.warning(
                        "cc_builder_sandbox_denied",
                        tool=tool_name,
                        path=file_path,
                        reason=f"matches deny path: {deny_path}",
                    )
                    return False
            return True

        # Check Bash commands
        if tool_name == "Bash":
            command = input_data.get("command", "")

            # Block destructive commands targeting protected paths
            for deny_path in deny_paths:
                if deny_path in command and any(
                    cmd in command for cmd in ("rm ", "rm\t", "rmdir", "> ", ">> ")
                ):
                    logger.warning(
                        "cc_builder_sandbox_denied",
                        tool=tool_name,
                        command=command[:100],
                        reason=f"destructive command targeting: {deny_path}",
                    )
                    return False

            # Block pytest if testing not allowed
            if not self._cc_config.allow_builder_testing:
                if "pytest" in command or "python -m pytest" in command:
                    logger.warning(
                        "cc_builder_sandbox_denied",
                        tool=tool_name,
                        command=command[:100],
                        reason="builder testing disabled",
                    )
                    return False

            return True

        # Allow all other tools (Read, Glob, Grep, etc.)
        return True

    # =========================================================================
    # Internal: Prompt construction
    # =========================================================================

    def _build_system_prompt(self, context: BuilderContext) -> str:
        """Build the system prompt for SDK sessions."""
        parts = [
            "You are the Builder Agent in a Verification-Driven Development system.",
            "Your role is to implement features step by step according to the specification.",
            "",
            "## Your Access",
            "",
            "You have direct access to the project filesystem via tools:",
            "- **Read/Glob/Grep**: Explore and understand existing code",
            "- **Write/Edit**: Create and modify project files",
            "- **Bash**: Run commands (install deps, run tests, etc.)",
            "",
            "## Guidelines",
            "",
            "- Read existing code before making changes",
            "- Write clean, well-documented code following project conventions",
            "- Write comprehensive tests for all new functionality",
            "- Make targeted changes — do not rewrite files unnecessarily",
            "- If requirements are unclear, note them but continue with best judgment",
            "",
            "## Important Constraints",
            "",
            "- Do NOT modify files in .quacking/ directory",
            "- Do NOT modify the canonical specification",
            "- Focus only on the implementation task described below",
        ]

        if self._spec:
            parts.extend(
                [
                    "",
                    "## Builder Specification",
                    "",
                    "The following is your authoritative Builder Specification.",
                    "Use it to understand the requirements for each step.",
                    "",
                    self._spec,
                ]
            )

        return "\n".join(parts)

    def _build_step_prompt(self, context: BuilderContext) -> str:
        """Build the user prompt for step execution."""
        step = context.current_step

        if context.ci_feedback and context.existing_file_contents:
            return self._build_ci_fix_prompt(context)

        parts = [
            f"# Build Step: {step.step_id}",
            "",
            "## Step Description",
            step.description,
            "",
            "## Requirements to Implement",
            f"This step addresses: {', '.join(step.requirements)}",
            "",
        ]

        if step.dependencies:
            parts.extend(
                [
                    "## Dependencies (already completed)",
                    f"Steps: {', '.join(step.dependencies)}",
                    "",
                ]
            )

        if context.feedback:
            parts.extend(
                [
                    "## Current Feedback",
                    "Address the following feedback from your previous work:",
                    "",
                    context.feedback,
                    "",
                ]
            )

        spec_section = self._extract_relevant_spec(
            context.specification, step.requirements
        )
        parts.extend(
            [
                "## Specification",
                spec_section,
                "",
                "## Instructions",
                "",
                "Implement this step completely:",
                "1. Read existing project files to understand the codebase",
                "2. Create/modify source files as needed",
                "3. Write comprehensive tests",
                "4. Ensure all tests pass",
                "",
                "After completing the implementation, provide a structured summary with:",
                '- "commit_message": a clear commit message describing your work',
                '- "spec_changes": array of proposed spec changes (empty if none)',
                '- "notes": any observations or concerns',
            ]
        )

        return "\n".join(parts)

    def _build_ci_fix_prompt(self, context: BuilderContext) -> str:
        """Build prompt for CI fix retry."""
        step = context.current_step

        parts = [
            f"# Fix CI Failures: {step.step_id}",
            "",
            "## Context",
            f"Step: {step.description}",
            f"Requirements: {', '.join(step.requirements)}",
            "",
            "## CI Failure Output",
            "Your previous implementation failed CI. Here is the output:",
            "",
            "```",
            context.ci_feedback or "",
            "```",
            "",
            "## Instructions",
            "",
            "Fix ONLY the failing tests:",
            "1. Read the failing test files and source files to understand the failures",
            "2. Make minimal targeted fixes — do NOT rewrite files that are passing",
            "3. Do NOT rename functions, classes, or change overall structure",
            "4. Run tests to verify your fixes work",
            "",
            "After fixing, provide a structured summary with:",
            '- "commit_message": clear message describing the fixes',
            '- "spec_changes": [] (empty for fix rounds)',
            '- "notes": root cause analysis of the CI failures',
        ]

        return "\n".join(parts)

    def _build_subtask_prompt(
        self,
        context: BuilderContext,
        sub_task: dict[str, Any],
        index: int,
        total: int,
    ) -> str:
        """Build prompt for subtask execution."""
        step = context.current_step
        sub_task_id = sub_task.get("id", f"sub-{index + 1}")
        files = sub_task.get("files", [])
        description = sub_task.get("description", "")

        file_list = []
        for f in files:
            if isinstance(f, str):
                file_list.append(f)
            elif isinstance(f, dict):
                file_list.append(f.get("path", str(f)))
            else:
                file_list.append(str(f))

        parts = [
            f"# Subtask {index + 1}/{total}: {sub_task_id}",
            f"## Step: {step.step_id} — {step.description[:80]}",
            "",
            "## Subtask Description",
            description,
            "",
            "## Files to Implement",
            "\n".join(f"- {f}" for f in file_list),
            "",
            "## Requirements",
            f"This step addresses: {', '.join(step.requirements)}",
            "",
        ]

        spec_section = self._extract_relevant_spec(
            context.specification, step.requirements
        )
        parts.extend(
            [
                "## Specification",
                spec_section[:3000],
                "",
                "## Instructions",
                "",
                f"Implement subtask {index + 1} of {total}.",
                "Focus on the files listed above.",
                "Read existing code first, then make your changes.",
                "",
                "After completing, provide a structured summary with:",
                '- "commit_message": describing this subtask\'s work',
                '- "spec_changes": [] (empty unless you found spec issues)',
                '- "notes": any observations',
            ]
        )

        return "\n".join(parts)

    def _build_findings_prompt(
        self,
        context: BuilderContext,
        findings: list[dict[str, Any]],
        round_num: int,
    ) -> str:
        """Build prompt for addressing review findings."""
        step = context.current_step

        findings_text = []
        for i, f in enumerate(findings, 1):
            severity = f.get("severity", "medium")
            category = f.get("category", "unknown")
            blocking = " [BLOCKING]" if f.get("blocking", False) else ""
            findings_text.append(
                f"{i}. [{severity.upper()}] {category}{blocking}: "
                f"{f.get('description', '')}"
            )
            if f.get("file_path"):
                findings_text.append(f"   File: {f['file_path']}")
            if f.get("suggestion"):
                findings_text.append(f"   Suggestion: {f['suggestion']}")

        parts = [
            f"# Address Review Findings: {step.step_id} (Round {round_num})",
            "",
            "## Review Findings to Address",
            "",
            "\n".join(findings_text),
            "",
            "## Requirements",
            f"This step addresses: {', '.join(step.requirements)}",
            "",
            "## Instructions",
            "",
            "Address ALL blocking findings listed above:",
            "1. Read the relevant files to understand the current state",
            "2. Fix each issue in the relevant file(s)",
            "3. Ensure tests cover the fixes",
            "4. Run tests to verify your fixes work",
            "",
            "After fixing, provide a structured summary with:",
            '- "commit_message": describing the fixes',
            '- "spec_changes": [] (empty unless findings reveal spec issues)',
            '- "notes": what was fixed and why',
        ]

        return "\n".join(parts)

    def _build_analysis_prompt(self, context: BuilderContext) -> str:
        """Build prompt for step analysis (uses direct API, not SDK)."""
        step = context.current_step

        parts = [
            f"# Analyze Build Step: {step.step_id}",
            "",
            "## Step Description",
            step.description,
            "",
            "## Requirements",
            f"This step addresses: {', '.join(step.requirements)}",
            "",
        ]

        if step.dependencies:
            parts.extend(
                [
                    "## Completed Dependencies",
                    f"Steps already done: {', '.join(step.dependencies)}",
                    "",
                ]
            )

        spec_section = self._extract_relevant_spec(
            context.specification, step.requirements
        )
        parts.extend(
            [
                "## Specification",
                spec_section,
                "",
                "## Instructions",
                "Analyze this step and propose an implementation approach.",
                "Respond with JSON containing:",
                "",
                "- `understanding`: Your understanding of what needs to be built (2-3 sentences)",
                "- `proposed_files`: Array of files to create/modify:",
                "  - `path`: File path (e.g., 'backend/src/models/user.py')",
                "  - `action`: 'create' or 'modify'",
                "  - `description`: What this file will contain",
                "  - `estimated_lines`: Rough estimate of lines of code",
                "- `components`: Logical components/modules being built",
                "- `dependencies`: Which proposed files depend on others",
                "- `complexity`: 'low', 'medium', or 'high'",
                "- `needs_decomposition`: true if this step should be broken into sub-tasks",
                "- `decomposition_reason`: If needs_decomposition is true, explain why",
                "- `notes`: Any concerns or clarifications needed",
                "",
                "DO NOT generate any code yet. Just analyze and plan.",
                "Respond ONLY with the JSON object.",
            ]
        )

        return "\n".join(parts)

    def _extract_relevant_spec(self, spec: str, requirements: list[str]) -> str:
        """Extract spec sections relevant to the given requirements.

        Reuses the same logic as BuilderAgent._extract_relevant_spec.
        """
        if not requirements:
            return spec

        lines = spec.split("\n")
        relevant_lines: list[str] = []
        in_relevant_section = False
        current_section_lines: list[str] = []

        for line in lines:
            is_relevant = any(req in line for req in requirements)

            if line.startswith("#"):
                if in_relevant_section and current_section_lines:
                    relevant_lines.extend(current_section_lines)
                current_section_lines = [line]
                in_relevant_section = is_relevant
            else:
                current_section_lines.append(line)
                if is_relevant:
                    in_relevant_section = True

        if in_relevant_section and current_section_lines:
            relevant_lines.extend(current_section_lines)

        return "\n".join(relevant_lines) if relevant_lines else spec[:5000]

    # =========================================================================
    # Internal: Result extraction
    # =========================================================================

    def _extract_result(
        self,
        step_id: str,
        result: Any,
        messages: list[Any],
    ) -> BuilderStepResult:
        """Extract BuilderStepResult from SDK result."""
        metrics = self._extract_metrics(result)

        # Get changed files from git
        changed_files = self._get_all_changed_files()
        created_files = self._get_created_files()
        modified_files = self._get_modified_files()

        file_changes = [
            FileChange(path=f, action="modify", content=None)
            for f in changed_files
        ]

        # Extract structured output
        commit_message = f"Implement {step_id}"
        spec_changes: list[SpecChangeProposal] = []
        notes = None

        structured = None
        if hasattr(result, "structured_output") and result.structured_output:
            structured = result.structured_output
        elif hasattr(result, "result") and result.result:
            result_text = result.result
            try:
                structured = json.loads(result_text)
            except (json.JSONDecodeError, TypeError):
                # Try extracting JSON from a markdown code block in the result
                import re

                match = re.search(r"```(?:json)?\s*\n(.*?)```", result_text, re.DOTALL)
                if match:
                    try:
                        structured = json.loads(match.group(1))
                    except (json.JSONDecodeError, TypeError):
                        pass

        if structured and isinstance(structured, dict):
            commit_message = structured.get("commit_message", commit_message)
            notes = structured.get("notes")

            for sc in structured.get("spec_changes", []):
                spec_changes.append(
                    SpecChangeProposal(
                        id=sc.get(
                            "requirement_id",
                            f"SC-{step_id}-{len(spec_changes) + 1}",
                        ),
                        step_id=step_id,
                        change_type=sc.get("change_type", "clarify"),
                        section=sc.get("description", ""),
                        proposed_text=sc.get("description", ""),
                        rationale=sc.get("rationale"),
                    )
                )

        test_files = [f for f in changed_files if self._is_test_file(f)]

        output = BuilderOutput(
            step_id=step_id,
            files_created=created_files,
            files_modified=modified_files,
            tests_created=test_files,
            commit_message=commit_message,
            spec_changes=spec_changes,
            notes=notes,
        )

        return BuilderStepResult(
            step_id=step_id,
            output=output,
            file_changes=file_changes,
            commit_message=commit_message,
            metrics=metrics,
            success=len(file_changes) > 0,
            error=None if file_changes else "No files changed",
        )

    def _extract_subtask_result(
        self,
        subtask_id: str,
        result: Any,
        messages: list[Any],
    ) -> SubtaskResult:
        """Extract SubtaskResult from SDK result."""
        metrics = self._extract_metrics(result)
        changed_files = self._get_all_changed_files()
        file_changes = [
            FileChange(path=f, action="modify", content=None)
            for f in changed_files
        ]

        return SubtaskResult(
            subtask_id=subtask_id,
            file_changes=file_changes,
            metrics=metrics,
            success=True,
        )

    def _extract_metrics(self, result: Any) -> AgentMetrics:
        """Extract AgentMetrics from SDK ResultMessage."""
        metrics = AgentMetrics(
            agent_type="cc_builder",
            model=self._config.models.builder,
            success=True,
        )

        if result is None:
            return metrics

        if hasattr(result, "is_error") and result.is_error:
            metrics.success = False

        if hasattr(result, "duration_ms") and result.duration_ms:
            metrics.duration_seconds = result.duration_ms / 1000.0

        if hasattr(result, "total_cost_usd") and result.total_cost_usd:
            metrics.cost = result.total_cost_usd

        if hasattr(result, "usage") and result.usage:
            usage = result.usage
            if isinstance(usage, dict):
                metrics.input_tokens = usage.get("input_tokens", 0)
                metrics.output_tokens = usage.get("output_tokens", 0)
            elif hasattr(usage, "input_tokens"):
                metrics.input_tokens = usage.input_tokens
                metrics.output_tokens = usage.output_tokens

        return metrics

    # =========================================================================
    # Internal: Git operations
    # =========================================================================

    def _get_all_changed_files(self) -> list[str]:
        """Get all changed files (modified + untracked) from git."""
        modified = self._get_modified_files()
        created = self._get_created_files()
        # Combine and deduplicate while preserving order
        seen = set()
        all_files = []
        for f in modified + created:
            if f not in seen:
                seen.add(f)
                all_files.append(f)
        return all_files

    def _get_created_files(self) -> list[str]:
        """Get untracked files from git."""
        try:
            result = subprocess.run(
                ["git", "ls-files", "--others", "--exclude-standard"],
                capture_output=True,
                text=True,
                cwd=str(self._config.project_repo),
                timeout=10,
            )
            if result.returncode != 0:
                return []
            return [f.strip() for f in result.stdout.strip().split("\n") if f.strip()]
        except Exception:
            return []

    def _get_modified_files(self) -> list[str]:
        """Get modified tracked files from git."""
        try:
            result = subprocess.run(
                ["git", "diff", "--name-only"],
                capture_output=True,
                text=True,
                cwd=str(self._config.project_repo),
                timeout=10,
            )
            if result.returncode != 0:
                return []
            return [f.strip() for f in result.stdout.strip().split("\n") if f.strip()]
        except Exception:
            return []

    @staticmethod
    def _is_test_file(path: str) -> bool:
        """Check if a file path is a test file."""
        basename = path.rsplit("/", 1)[-1] if "/" in path else path
        return basename.startswith("test_") or basename.endswith("_test.py")
