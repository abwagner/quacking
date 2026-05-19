"""
Builder Agent for Quacking VDD Framework.

The Builder Agent is a persistent agent that implements features step by step.
It has access ONLY to the Project Repository and Builder Specification.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from quacking.agents.base import AgentError, AgentMetrics, PersistentAgent
from quacking.core.logging import get_logger
from quacking.core.models import (
    BuilderContext,
    BuilderOutput,
    SpecChangeProposal,
)

logger = get_logger(__name__)


@dataclass
class FileChange:
    """A file change produced by the Builder."""

    path: str
    action: str  # "create", "modify", "delete", "patch"
    content: str | None = None
    patches: list[dict[str, str]] | None = None  # For action="patch": [{search, replace}]


@dataclass
class SubtaskResult:
    """Result of a single subtask execution."""

    subtask_id: str
    file_changes: list[FileChange]
    metrics: AgentMetrics
    success: bool
    error: str | None = None
    spec_changes: list[Any] | None = None  # list[SpecChangeProposal] from models


@dataclass
class BuilderStepResult:
    """Result of a build step execution."""

    step_id: str
    output: BuilderOutput
    file_changes: list[FileChange]
    commit_message: str
    metrics: AgentMetrics
    success: bool
    error: str | None = None


class BuilderAgent(PersistentAgent):
    """
    Builder Agent that implements features step by step.

    This is a persistent agent that maintains conversation context
    across all build steps. It has access to:
    - Builder Specification (read/write via spec change proposals)
    - Feedback Document (read-only)
    - Project source code (read/write)

    It does NOT have access to:
    - Canonical Specification (works from Builder Spec)
    - Orchestrator Repository
    """

    def __init__(
        self,
        *args: Any,
        analysis_model: str | None = None,
        analysis_max_tokens: int = 4096,
        **kwargs: Any,
    ):
        super().__init__(*args, **kwargs)
        self._analysis_model = analysis_model
        self._analysis_max_tokens = analysis_max_tokens

    @property
    def agent_type(self) -> str:
        return "builder"

    def set_spec_in_system_prompt(self, spec: str) -> None:
        """Embed the builder specification into the system prompt.

        This pushes the system prompt above Anthropic's minimum cacheable
        size (2048 tokens for Opus, 1024 for others), enabling prompt caching
        across all invocations within a step.

        Call this before each step execution when the spec is available.
        """
        base = self._default_system_prompt()
        self.system_prompt = (
            f"{base}\n\n"
            "## Builder Specification\n\n"
            "The following is your authoritative Builder Specification. "
            "Use it to understand the requirements for each step.\n\n"
            f"{spec}"
        )

    def _default_system_prompt(self) -> str:
        return """You are the Builder Agent in a Verification-Driven Development system. Your role is to implement features step by step according to the specification.

## Your Access

You have access to:
- **Builder Specification**: Your authoritative source of requirements
- **Feedback Document**: Guidance from the review process
- **Project Codebase**: Full read/write access to implement features

You do NOT have access to:
- The Canonical Specification (you work from the Builder Spec)
- The Orchestrator Repository

## Your Responsibilities

For each step:
1. Read and understand the requirements for this step
2. Implement the required functionality
3. Write comprehensive tests
4. If you discover spec gaps or ambiguities, propose spec changes
5. Commit your work with a clear commit message

## Output Format

For each step, respond with JSON containing:
- `files`: Array of file changes with path, action (create/modify/delete), content
- `tests`: Array of test files created
- `spec_changes`: Array of proposed spec changes (if any)
- `commit_message`: Commit message describing your work
- `notes`: Any notes or observations

## Guidelines

- Write clean, well-documented code
- Follow the project's coding conventions
- Write tests that verify all acceptance criteria
- If requirements are unclear, propose a spec clarification
- Be thorough - the reviewer will try to find issues

## Feedback Response

When you receive feedback:
- Address ALL required corrections
- Don't repeat previous mistakes
- If feedback mentions "consider" or "research", investigate thoroughly
- Use feedback as hints to improve your implementation"""

    async def execute_step(
        self,
        context: BuilderContext,
        sub_tasks: list[dict[str, Any]] | None = None,
    ) -> BuilderStepResult:
        """
        Execute a build step, optionally with pre-planned sub-tasks.

        If sub_tasks is provided (from Planner), executes each sub-task.
        Otherwise, executes the step directly (for simple steps).

        Args:
            context: The builder context with spec, feedback, and step info
            sub_tasks: Optional list of sub-tasks from Planner

        Returns:
            BuilderStepResult with file changes and outputs
        """
        step = context.current_step

        try:
            if sub_tasks:
                # Execute pre-planned sub-tasks from Planner
                return await self._execute_sub_tasks(context, sub_tasks)
            else:
                # Simple execution for steps without sub-tasks
                return await self._execute_simple_step(context)

        except Exception as e:
            logger.error(
                "builder_execution_error", error=str(e), step_id=step.step_id, exc_info=True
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
                    agent_type="builder", model=self.model, success=False, error=str(e)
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
        """
        Execute a single subtask and return its file changes.

        Unlike execute_step() which runs all subtasks and accumulates results,
        this method runs one subtask at a time so the orchestrator can commit
        and queue reviews per-subtask.

        Conversation context is preserved across calls (same agent instance).

        Args:
            context: The builder context with spec, feedback, and step info
            sub_task: Single subtask dict with id, files, description
            subtask_index: 0-based index of this subtask
            total_subtasks: Total number of subtasks in this step

        Returns:
            SubtaskResult with this subtask's file changes and metrics
        """
        step = context.current_step
        sub_task_id = sub_task.get("id", f"sub-{subtask_index + 1}")
        files = sub_task.get("files", [])
        description = sub_task.get("description", "")

        # Normalize files to list of dicts
        normalized_files = []
        for f in files:
            if isinstance(f, str):
                normalized_files.append({"path": f, "description": "", "action": "create"})
            elif isinstance(f, dict):
                normalized_files.append(
                    {
                        "path": f.get("path", ""),
                        "description": f.get("description", ""),
                        "action": f.get("action", "create"),
                    }
                )
            else:
                normalized_files.append({"path": str(f), "description": "", "action": "create"})

        file_paths = [f["path"] for f in normalized_files]

        logger.info(
            "builder_executing_subtask",
            subtask_num=subtask_index + 1,
            total_subtasks=total_subtasks,
            subtask_id=sub_task_id,
            files=file_paths,
            batch_mode=self.use_batch_api,
        )

        file_changes: list[FileChange] = []
        metrics = AgentMetrics(agent_type="builder", model=self.model, success=True)

        try:
            if self.use_batch_api and self.batch_client and len(normalized_files) > 1:
                # Parallel batch execution
                batch_requests = []
                for file_info in normalized_files:
                    prompt = self._build_file_content_prompt(
                        context,
                        file_info["path"],
                        file_info["description"],
                        {"files": files, "sub_task": description},
                    )
                    batch_requests.append((file_info["path"], prompt))

                results = await self.invoke_batch_parallel(
                    batch_requests,
                    step_id=step.step_id,
                    phase=f"subtask_{sub_task_id}",
                )

                for file_info in normalized_files:
                    file_path = file_info["path"]
                    if file_path in results:
                        response, m = results[file_path]
                        metrics.input_tokens += m.input_tokens
                        metrics.output_tokens += m.output_tokens
                        metrics.duration_seconds += m.duration_seconds
                        metrics.cost += m.cost

                        if m.success:
                            content = self._parse_file_content_response(response, file_path)
                            if content:
                                file_changes.append(
                                    FileChange(
                                        path=file_path,
                                        action=file_info["action"],
                                        content=content,
                                    )
                                )
                        else:
                            logger.warning(
                                "builder_file_generation_failed",
                                file_path=file_path,
                                error=m.error,
                            )
            else:
                # Sequential execution
                for file_info in normalized_files:
                    prompt = self._build_file_content_prompt(
                        context,
                        file_info["path"],
                        file_info["description"],
                        {"files": files, "sub_task": description},
                    )
                    response, m = await self.invoke(prompt)

                    # Condense the prompt in history — full spec/file-description
                    # text served its purpose for the API call
                    self.condense_last_exchange(
                        user_summary=f"[Subtask {sub_task_id}] Generate file: {file_info['path']}"
                    )

                    metrics.input_tokens += m.input_tokens
                    metrics.output_tokens += m.output_tokens
                    metrics.duration_seconds += m.duration_seconds
                    metrics.cost += m.cost

                    content = self._parse_file_content_response(response, file_info["path"])
                    if content:
                        file_changes.append(
                            FileChange(
                                path=file_info["path"],
                                action=file_info["action"],
                                content=content,
                            )
                        )

            return SubtaskResult(
                subtask_id=sub_task_id,
                file_changes=file_changes,
                metrics=metrics,
                success=True,
            )

        except Exception as e:
            logger.error(
                "builder_subtask_error",
                error=str(e),
                subtask_id=sub_task_id,
                step_id=step.step_id,
                exc_info=True,
            )
            metrics.success = False
            metrics.error = str(e)
            return SubtaskResult(
                subtask_id=sub_task_id,
                file_changes=file_changes,
                metrics=metrics,
                success=False,
                error=str(e),
            )

    async def analyze_step(self, context: BuilderContext) -> dict[str, Any]:
        """
        Analyze a step and propose an implementation approach.

        This is Phase 1 of the chunked workflow. The Builder examines the step
        and outputs its understanding and proposed approach, which the Planner
        then uses to create sub-tasks.

        Args:
            context: The builder context

        Returns:
            Analysis dict with proposed_files, components, dependencies, complexity
        """
        step = context.current_step
        logger.info("builder_analyzing_step", step_id=step.step_id)

        # Clear conversation history for fresh analysis
        # (analysis is separate from execution)
        self.reset_conversation()

        prompt = self._build_analysis_prompt(context)

        # Use lightweight analysis model if configured (e.g., Haiku)
        original_model = None
        original_max_tokens = None
        if self._analysis_model:
            original_model = self.model
            original_max_tokens = self.max_tokens
            self.model = self._analysis_model
            self.max_tokens = self._analysis_max_tokens

        try:
            response, metrics = await self.invoke(prompt)
        finally:
            if original_model is not None:
                assert original_max_tokens is not None  # set together with original_model
                self.model = original_model
                self.max_tokens = original_max_tokens

        # Clear again so execution starts fresh
        self.reset_conversation()

        try:
            analysis = self._parse_json_response(response)
        except AgentError:
            # Fallback to basic analysis
            analysis = {
                "understanding": response[:500],
                "proposed_files": [],
                "components": [],
                "complexity": "medium",
            }

        analysis["metrics"] = {
            "input_tokens": metrics.input_tokens,
            "output_tokens": metrics.output_tokens,
        }

        logger.info(
            "builder_analysis_complete",
            step_id=step.step_id,
            proposed_files=len(analysis.get("proposed_files", [])),
            complexity=analysis.get("complexity", "unknown"),
        )

        return analysis

    async def _execute_sub_tasks(
        self,
        context: BuilderContext,
        sub_tasks: list[dict[str, Any]],
    ) -> BuilderStepResult:
        """
        Execute a list of sub-tasks created by the Planner.

        Uses parallel batching when batch mode is enabled and there are
        multiple files to generate, providing significant cost savings.
        """
        step = context.current_step
        all_file_changes = []
        total_metrics = AgentMetrics(
            agent_type="builder",
            model=self.model,
            success=True,
        )

        for i, sub_task in enumerate(sub_tasks):
            sub_task_id = sub_task.get("id", f"sub-{i + 1}")
            files = sub_task.get("files", [])
            description = sub_task.get("description", "")

            # Normalize files to list of dicts for consistent processing
            normalized_files = []
            for f in files:
                if isinstance(f, str):
                    normalized_files.append({"path": f, "description": "", "action": "create"})
                elif isinstance(f, dict):
                    normalized_files.append(
                        {
                            "path": f.get("path", ""),
                            "description": f.get("description", ""),
                            "action": f.get("action", "create"),
                        }
                    )
                else:
                    normalized_files.append({"path": str(f), "description": "", "action": "create"})

            file_paths = [f["path"] for f in normalized_files]

            logger.info(
                "builder_executing_subtask",
                subtask_num=i + 1,
                total_subtasks=len(sub_tasks),
                subtask_id=sub_task_id,
                files=file_paths,
                batch_mode=self.use_batch_api,
            )

            # Use parallel batching if batch mode is enabled and multiple files
            if self.use_batch_api and self.batch_client and len(normalized_files) > 1:
                # Build prompts for all files in this sub-task
                batch_requests = []
                for file_info in normalized_files:
                    prompt = self._build_file_content_prompt(
                        context,
                        file_info["path"],
                        file_info["description"],
                        {"files": files, "sub_task": description},
                    )
                    batch_requests.append((file_info["path"], prompt))

                logger.info(
                    "builder_batch_parallel_files",
                    file_count=len(batch_requests),
                    step_id=step.step_id,
                    subtask_id=sub_task_id,
                )

                # Execute in parallel
                results = await self.invoke_batch_parallel(
                    batch_requests,
                    step_id=step.step_id,
                    phase=f"subtask_{sub_task_id}",
                )

                # Process results
                for file_info in normalized_files:
                    file_path = file_info["path"]
                    if file_path in results:
                        response, metrics = results[file_path]

                        # Accumulate metrics
                        total_metrics.input_tokens += metrics.input_tokens
                        total_metrics.output_tokens += metrics.output_tokens
                        total_metrics.duration_seconds += metrics.duration_seconds
                        total_metrics.cost += metrics.cost

                        if metrics.success:
                            content = self._parse_file_content_response(response, file_path)
                            if content:
                                all_file_changes.append(
                                    FileChange(
                                        path=file_path,
                                        action=file_info["action"],
                                        content=content,
                                    )
                                )
                                logger.debug(
                                    "builder_generated_file",
                                    file_path=file_path,
                                    content_length=len(content),
                                )
                        else:
                            logger.warning(
                                "builder_file_generation_failed",
                                file_path=file_path,
                                error=metrics.error,
                            )
            else:
                # Sequential execution (original behavior)
                for file_info in normalized_files:
                    prompt = self._build_file_content_prompt(
                        context,
                        file_info["path"],
                        file_info["description"],
                        {"files": files, "sub_task": description},
                    )
                    response, metrics = await self.invoke(prompt)

                    # Condense the prompt in history — the full spec/file-description
                    # text served its purpose for the API call but doesn't need to persist
                    self.condense_last_exchange(
                        user_summary=f"[Subtask {sub_task_id}] Generate file: {file_info['path']}"
                    )

                    # Accumulate metrics
                    total_metrics.input_tokens += metrics.input_tokens
                    total_metrics.output_tokens += metrics.output_tokens
                    total_metrics.duration_seconds += metrics.duration_seconds
                    total_metrics.cost += metrics.cost

                    content = self._parse_file_content_response(response, file_info["path"])
                    if content:
                        all_file_changes.append(
                            FileChange(
                                path=file_info["path"],
                                action=file_info["action"],
                                content=content,
                            )
                        )
                        logger.debug(
                            "builder_generated_file",
                            file_path=file_info["path"],
                            content_length=len(content),
                        )

        return self._build_chunked_result(
            step.step_id,
            all_file_changes,
            {"commit_message": f"Implement {step.step_id}", "spec_changes": []},
            total_metrics,
        )

    async def _execute_simple_step(self, context: BuilderContext) -> BuilderStepResult:
        """Execute a simple step without sub-task chunking."""
        step = context.current_step

        prompt = self._build_step_prompt(context)

        logger.info("builder_invoking_api", step_id=step.step_id)
        response, metrics = await self.invoke(prompt)
        logger.info(
            "builder_api_response",
            step_id=step.step_id,
            response_length=len(response),
            input_tokens=metrics.input_tokens,
            output_tokens=metrics.output_tokens,
        )

        # Condense the prompt in history — for CI fix retries, the full CI
        # output and file contents don't need to persist in conversation
        if context.ci_feedback:
            self.condense_last_exchange(
                user_summary=(
                    f"[CI Fix] {step.step_id}: Fix CI failures "
                    f"({len(context.ci_feedback)} chars of CI output provided)"
                )
            )
        else:
            self.condense_last_exchange(
                user_summary=f"[Build] {step.step_id}: {step.description[:100]}"
            )

        result = self._parse_step_response(step.step_id, response, metrics)
        return result

    def _build_analysis_prompt(self, context: BuilderContext) -> str:
        """Build prompt for step analysis (before Planner creates sub-tasks)."""
        step = context.current_step

        prompt_parts = [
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
            prompt_parts.extend(
                [
                    "## Completed Dependencies",
                    f"Steps already done: {', '.join(step.dependencies)}",
                    "",
                ]
            )

        prompt_parts.extend(
            [
                "## Specification",
                self._extract_relevant_spec(context.specification, step.requirements),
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
                "- `needs_decomposition`: true if this step should be broken into sub-tasks by the planner",
                "- `decomposition_reason`: If needs_decomposition is true, explain why (e.g., 'Multiple independent components', 'Too many files for a single pass')",
                "- `notes`: Any concerns or clarifications needed",
                "",
                "Set `needs_decomposition` to true if:",
                "- The step involves more than 3 files",
                "- The step has multiple independent components that could be built separately",
                "- The complexity is high and would benefit from structured sub-task planning",
                "",
                "DO NOT generate any code yet. Just analyze and plan.",
                "Respond ONLY with the JSON object.",
            ]
        )

        return "\n".join(prompt_parts)

    def _build_step_prompt(self, context: BuilderContext) -> str:
        """Build the prompt for a step.

        When ci_feedback is present (CI retry), uses a targeted "fix mode" prompt
        that includes the builder's previous file contents and instructs it to make
        minimal targeted fixes rather than regenerating everything from scratch.
        """
        if context.ci_feedback and context.existing_file_contents:
            return self._build_ci_fix_prompt(context)
        return self._build_full_step_prompt(context)

    def _build_ci_fix_prompt(self, context: BuilderContext) -> str:
        """Build a targeted fix prompt for CI retry.

        Instead of asking the builder to 'implement this step completely',
        shows the builder its own previous code and the CI failures, and
        asks for minimal targeted fixes to only the files that need changes.

        Stable content (spec, existing files) is placed BEFORE volatile content
        (CI output) to maximize prompt cache prefix hits across retries.
        """
        # Callers gate on `ci_feedback and existing_file_contents` being truthy.
        assert context.ci_feedback is not None
        assert context.existing_file_contents is not None

        step = context.current_step

        # Stable content first (maximizes cache prefix hits between retries)
        prompt_parts = [
            f"# Fix CI Failures: {step.step_id}",
            "",
            "## Context",
            f"Step: {step.description}",
            f"Requirements: {', '.join(step.requirements)}",
            "",
            "## Specification",
            self._extract_relevant_spec(context.specification, step.requirements),
            "",
            "## Current Project Source",
            "Below are the current source files in the project, including files",
            "from previous steps and your previous attempt for this step.",
            "Read them carefully — use the correct function/class/method names.",
            "",
        ]

        for fpath, content in context.existing_file_contents.items():
            ext = fpath.rsplit(".", 1)[-1] if "." in fpath else ""
            lang = {"py": "python", "toml": "toml"}.get(ext, "")
            prompt_parts.extend(
                [
                    f"### {fpath}",
                    f"```{lang}",
                    content,
                    "```",
                    "",
                ]
            )

        # Include broken file contents for import errors (if different from existing)
        if context.broken_file_contents:
            extra_files = {
                k: v
                for k, v in context.broken_file_contents.items()
                if k not in context.existing_file_contents
            }
            if extra_files:
                prompt_parts.extend(
                    [
                        "## Additional Files Referenced in Errors",
                        "",
                    ]
                )
                for fpath, content in extra_files.items():
                    prompt_parts.extend(
                        [
                            f"### {fpath}",
                            "```python",
                            content,
                            "```",
                            "",
                        ]
                    )

        # Volatile content last (changes between retries)
        prompt_parts.extend(
            [
                "## CI Failure Output",
                "Your previous implementation failed CI. Here is the output:",
                "",
                "```",
                context.ci_feedback,
                "```",
                "",
            ]
        )

        prompt_parts.extend(
            [
                "## Instructions",
                "Fix ONLY the failing tests. Do NOT rewrite files that are already working.",
                "",
                "Key rules:",
                "1. Analyze the CI failures and identify the root cause",
                "2. Only include files in your response that need changes to fix the failures",
                "3. Do NOT regenerate files that are passing tests — omit them entirely",
                "4. Do NOT rename functions, classes, or change the overall structure",
                "5. Make the minimum changes necessary to pass CI",
                "",
                "Respond with JSON containing:",
                "- `files`: Array of file changes ONLY for files that need fixes.",
                "  For small, targeted fixes use **patch format** (preferred):",
                '  `{"path": "file.py", "action": "patch", "patches": [{"search": "exact old text", "replace": "new text"}]}`',
                "  Each patch does an exact string search-and-replace. Use enough surrounding",
                "  context in `search` to match uniquely. Order patches so earlier ones don't",
                "  invalidate later search strings.",
                "  For large rewrites or new files, use full content format:",
                '  `{"path": "file.py", "action": "modify", "content": "...full file..."}` or',
                '  `{"path": "file.py", "action": "create", "content": "...full file..."}`',
                "- `tests`: Array of test file paths modified",
                "- `spec_changes`: Array of proposed spec changes (if any)",
                "- `commit_message`: Clear commit message describing the fixes",
                "- `notes`: Root cause analysis of the CI failures",
                "",
                "Respond ONLY with the JSON object.",
            ]
        )

        return "\n".join(prompt_parts)

    def _build_full_step_prompt(self, context: BuilderContext) -> str:
        """Build the full implementation prompt for a step (first attempt)."""
        step = context.current_step

        prompt_parts = [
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
            prompt_parts.extend(
                [
                    "## Dependencies (already completed)",
                    f"Steps: {', '.join(step.dependencies)}",
                    "",
                ]
            )

        # Add feedback if present
        if context.feedback:
            prompt_parts.extend(
                [
                    "## Current Feedback",
                    "Address the following feedback from your previous work:",
                    "",
                    context.feedback,
                    "",
                ]
            )

        # Fallback: CI feedback without existing files (shouldn't normally happen)
        if context.ci_feedback and not context.existing_file_contents:
            prompt_parts.extend(
                [
                    "## Previous CI Failure",
                    "Your previous implementation failed CI. Here is the output:",
                    "",
                    "```",
                    context.ci_feedback,
                    "```",
                    "",
                    "Fix the failing tests. Focus on making the implementation pass"
                    " these specific test failures.",
                    "",
                ]
            )

            if context.broken_file_contents:
                prompt_parts.extend(
                    [
                        "## Files Involved in Import Errors",
                        "The following files are referenced in the CI errors above.",
                        "You may modify these files if needed to fix import issues.",
                        "",
                    ]
                )
                for fpath, content in context.broken_file_contents.items():
                    prompt_parts.extend(
                        [
                            f"### {fpath}",
                            "```python",
                            content,
                            "```",
                            "",
                        ]
                    )

        # Add relevant spec section
        prompt_parts.extend(
            [
                "## Specification",
                "Relevant sections from the Builder Specification:",
                "",
                self._extract_relevant_spec(context.specification, step.requirements),
                "",
            ]
        )

        # Add previous steps summary if available
        if context.previous_steps_summary:
            prompt_parts.extend(
                [
                    "## Previous Steps Summary",
                    context.previous_steps_summary,
                    "",
                ]
            )

        prompt_parts.extend(
            [
                "## Instructions",
                "Implement this step completely. Respond with JSON containing:",
                "- `files`: Array of {path, action, content} for each file change",
                "- `tests`: Array of test file paths created",
                "- `spec_changes`: Array of {id, change_type, section, proposed_text, rationale} if proposing changes",
                "- `commit_message`: Clear commit message",
                "- `notes`: Any observations or concerns",
                "",
                "Respond ONLY with the JSON object.",
            ]
        )

        return "\n".join(prompt_parts)

    def _extract_relevant_spec(self, spec: str, requirements: list[str]) -> str:
        """Extract spec sections relevant to the given requirements."""
        if not requirements:
            return spec

        # Simple extraction - find sections containing requirement IDs
        lines = spec.split("\n")
        relevant_lines: list[str] = []
        in_relevant_section = False
        current_section_lines: list[str] = []

        for line in lines:
            # Check if this line references any of our requirements
            is_relevant = any(req in line for req in requirements)

            # Track section headers
            if line.startswith("#"):
                if in_relevant_section and current_section_lines:
                    relevant_lines.extend(current_section_lines)
                current_section_lines = [line]
                in_relevant_section = is_relevant
            else:
                current_section_lines.append(line)
                if is_relevant:
                    in_relevant_section = True

        # Don't forget the last section
        if in_relevant_section and current_section_lines:
            relevant_lines.extend(current_section_lines)

        return "\n".join(relevant_lines) if relevant_lines else spec[:5000]

    # =========================================================================
    # CHUNKED GENERATION METHODS
    # =========================================================================

    def _build_manifest_prompt(self, context: BuilderContext) -> str:
        """Build prompt to get the file manifest (Phase 1)."""
        step = context.current_step

        prompt_parts = [
            f"# Build Step: {step.step_id} - File Planning",
            "",
            "## Step Description",
            step.description,
            "",
            "## Requirements",
            f"This step addresses: {', '.join(step.requirements)}",
            "",
        ]

        if step.dependencies:
            prompt_parts.extend(
                [
                    "## Dependencies (already completed)",
                    f"Steps: {', '.join(step.dependencies)}",
                    "",
                ]
            )

        if context.feedback:
            prompt_parts.extend(
                [
                    "## Current Feedback",
                    context.feedback,
                    "",
                ]
            )

        prompt_parts.extend(
            [
                "## Specification",
                self._extract_relevant_spec(context.specification, step.requirements),
                "",
                "## Instructions",
                "Plan the files needed for this step. Respond with JSON containing:",
                "- `files`: Array of {path, action, description} for each file",
                "  - path: Full file path (e.g., 'backend/src/main.py')",
                "  - action: 'create' or 'modify'",
                "  - description: Brief description of what the file will contain",
                "- `commit_message`: Commit message for this step",
                "- `spec_changes`: Array of proposed spec changes (if any)",
                "",
                "DO NOT include file contents yet - just plan the files.",
                "Respond ONLY with the JSON object.",
            ]
        )

        return "\n".join(prompt_parts)

    def _parse_manifest_response(self, response: str) -> dict[str, Any]:
        """Parse the manifest response."""
        try:
            data = self._parse_json_response(response)
            return {
                "files": data.get("files", []),
                "commit_message": data.get("commit_message", "Implement step"),
                "spec_changes": data.get("spec_changes", []),
            }
        except AgentError:
            # Try to extract file list from malformed response
            import re

            files = []
            for match in re.finditer(r'"path"\s*:\s*"([^"]+)"', response):
                files.append({"path": match.group(1), "action": "create", "description": ""})
            return {
                "files": files,
                "commit_message": "Implement step",
                "spec_changes": [],
            }

    def _build_file_content_prompt(
        self,
        context: BuilderContext,
        file_path: str,
        file_description: str,
        manifest: dict[str, Any],
    ) -> str:
        """Build prompt to generate a single file's content (Phase 2)."""
        step = context.current_step

        # List other files being created for context
        other_files = [f["path"] for f in manifest["files"] if f["path"] != file_path]

        prompt_parts = [
            f"# Generate File: {file_path}",
            "",
            "## Context",
            f"Step: {step.step_id} - {step.description[:100]}",
            "",
        ]

        if file_description:
            prompt_parts.extend(
                [
                    "## File Purpose",
                    file_description,
                    "",
                ]
            )

        if other_files:
            prompt_parts.extend(
                [
                    "## Other Files in This Step",
                    "\n".join(f"- {f}" for f in other_files[:10]),
                    "",
                ]
            )

        prompt_parts.extend(
            [
                "## Specification Reference",
                self._extract_relevant_spec(context.specification, step.requirements)[:3000],
                "",
                "## Instructions",
                f"Generate the complete content for `{file_path}`.",
                "",
                "Respond with the file content wrapped in a code block:",
                "```",
                "<file content here>",
                "```",
                "",
                "Include ONLY the code block with the file content. No explanations.",
            ]
        )

        return "\n".join(prompt_parts)

    def _parse_file_content_response(self, response: str, file_path: str) -> str | None:
        """Extract file content from response."""

        # Try to find content in code block
        # Match ```language or just ```
        pattern = r"```(?:\w+)?\n(.*?)```"
        match = re.search(pattern, response, re.DOTALL)

        if match:
            return match.group(1).strip()

        # If no code block, try to use the whole response (minus any markdown)
        text = response.strip()
        if text.startswith("```"):
            text = text[3:]
            if "\n" in text:
                text = text[text.index("\n") + 1 :]
        if text.endswith("```"):
            text = text[:-3]

        return text.strip() if text.strip() else None

    def _build_chunked_result(
        self,
        step_id: str,
        file_changes: list[FileChange],
        manifest: dict[str, Any],
        metrics: AgentMetrics,
    ) -> BuilderStepResult:
        """Build the final result from chunked generation."""
        files_created = [fc.path for fc in file_changes if fc.action == "create"]
        files_modified = [fc.path for fc in file_changes if fc.action == "modify"]

        # Parse spec changes from manifest
        spec_changes: list[SpecChangeProposal] = []
        for sc in manifest.get("spec_changes", []):
            spec_changes.append(
                SpecChangeProposal(
                    id=sc.get("id", f"SC-{step_id}-{len(spec_changes) + 1}"),
                    step_id=step_id,
                    change_type=sc.get("change_type", "expansion"),
                    section=sc.get("section", ""),
                    proposed_text=sc.get("proposed_text", ""),
                    rationale=sc.get("rationale"),
                )
            )

        output = BuilderOutput(
            step_id=step_id,
            files_created=files_created,
            files_modified=files_modified,
            tests_created=[p for p in files_created if "test" in p.lower()],
            commit_message=manifest.get("commit_message", f"Implement step {step_id}"),
            spec_changes=spec_changes,
            notes=f"Generated {len(file_changes)} files via chunked generation",
        )

        return BuilderStepResult(
            step_id=step_id,
            output=output,
            file_changes=file_changes,
            commit_message=output.commit_message,
            metrics=metrics,
            success=len(file_changes) > 0,
            error=None if file_changes else "No files generated",
        )

    def _parse_step_response(
        self,
        step_id: str,
        response: str,
        metrics: AgentMetrics,
    ) -> BuilderStepResult:
        """Parse the response from a step execution."""
        try:
            data = self._parse_json_response(response)
            logger.debug(
                "builder_json_parsed", step_id=step_id, file_count=len(data.get("files", []))
            )
        except AgentError as e:
            # Try to recover partial JSON from truncated response
            logger.warning(
                "builder_json_parse_failed",
                step_id=step_id,
                error=str(e),
                response_preview=response[:500],
            )
            data = self._recover_truncated_json(response, step_id)
            if data.get("files"):
                logger.info(
                    "builder_recovered_truncated_json",
                    step_id=step_id,
                    file_count=len(data["files"]),
                )

        # Parse file changes
        file_changes = []
        files_created = []
        files_modified = []

        for f in data.get("files", []):
            path = f.get("path", "")
            action = f.get("action", "create")
            content = f.get("content", "")
            patches = f.get("patches")

            file_changes.append(FileChange(
                path=path, action=action, content=content or None,
                patches=patches,
            ))

            if action == "create":
                files_created.append(path)
            elif action in ("modify", "patch"):
                files_modified.append(path)

        # Parse spec changes
        spec_changes: list[SpecChangeProposal] = []
        for sc in data.get("spec_changes", []):
            spec_changes.append(
                SpecChangeProposal(
                    id=sc.get("id", f"SC-{step_id}-{len(spec_changes) + 1}"),
                    step_id=step_id,
                    change_type=sc.get("change_type", "expansion"),
                    section=sc.get("section", ""),
                    proposed_text=sc.get("proposed_text", ""),
                    rationale=sc.get("rationale"),
                )
            )

        # Build output
        output = BuilderOutput(
            step_id=step_id,
            files_created=files_created,
            files_modified=files_modified,
            tests_created=data.get("tests", []),
            commit_message=data.get("commit_message", f"Implement step {step_id}"),
            spec_changes=spec_changes,
            notes=data.get("notes"),
            input_tokens=metrics.input_tokens,
            output_tokens=metrics.output_tokens,
        )

        return BuilderStepResult(
            step_id=step_id,
            output=output,
            file_changes=file_changes,
            commit_message=output.commit_message,
            metrics=metrics,
            success=True,
        )

    def _recover_truncated_json(self, response: str, step_id: str) -> dict[str, Any]:
        """
        Try to recover file data from a truncated JSON response.

        When the response is cut off mid-JSON due to token limits,
        this extracts any complete file objects we can find.
        """

        result = {
            "files": [],
            "tests": [],
            "spec_changes": [],
            "commit_message": f"Implement step {step_id} (partial)",
            "notes": "Response was truncated - partial recovery",
        }

        # Strip markdown code blocks
        text = response.strip()
        if text.startswith("```json"):
            text = text[7:]
        elif text.startswith("```"):
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()

        # Try to find complete file objects using regex
        # Pattern matches {"path": "...", "action": "...", "content": "..."}
        # We need to be careful with nested quotes in content

        # First, try to find the files array
        files_match = re.search(r'"files"\s*:\s*\[', text)
        if not files_match:
            return result

        # Find each complete file object by tracking brace depth
        start_idx = files_match.end()
        files = []
        i = start_idx

        while i < len(text):
            # Skip whitespace
            while i < len(text) and text[i] in " \t\n\r,":
                i += 1

            if i >= len(text) or text[i] != "{":
                break

            # Found start of object, find matching close brace
            obj_start = i
            brace_depth = 0
            in_string = False
            escape_next = False

            while i < len(text):
                c = text[i]

                if escape_next:
                    escape_next = False
                    i += 1
                    continue

                if c == "\\" and in_string:
                    escape_next = True
                    i += 1
                    continue

                if c == '"' and not escape_next:
                    in_string = not in_string
                elif not in_string:
                    if c == "{":
                        brace_depth += 1
                    elif c == "}":
                        brace_depth -= 1
                        if brace_depth == 0:
                            # Found complete object
                            obj_str = text[obj_start : i + 1]
                            try:
                                obj = json.loads(obj_str)
                                if "path" in obj and "content" in obj:
                                    files.append(obj)
                                    logger.debug(
                                        "builder_recovered_file", file_path=obj.get("path")
                                    )
                            except json.JSONDecodeError:
                                pass  # Incomplete object
                            i += 1
                            break

                i += 1

            if brace_depth != 0:
                # Object was truncated, stop trying
                break

        result["files"] = files

        # Try to find commit_message if present
        commit_match = re.search(r'"commit_message"\s*:\s*"([^"]*)"', text)
        if commit_match:
            result["commit_message"] = commit_match.group(1)

        return result

    async def address_findings(
        self,
        context: BuilderContext,
        findings: list[dict[str, Any]],
        round_num: int,
    ) -> BuilderStepResult:
        """
        Address review findings by rebuilding the step.

        Called during the review loop when the code reviewer finds blocking
        issues. The builder receives the raw findings and produces updated
        file changes.

        Args:
            context: The builder context with spec and step info
            findings: Raw reviewer findings (list of finding dicts)
            round_num: Which rebuild round this is (1-based)

        Returns:
            BuilderStepResult with updated file changes
        """
        step = context.current_step

        # Format findings for the prompt
        findings_text = []
        for i, f in enumerate(findings, 1):
            severity = f.get("severity", "medium")
            category = f.get("category", "unknown")
            blocking = " [BLOCKING]" if f.get("blocking", False) else ""
            findings_text.append(
                f"{i}. [{severity.upper()}] {category}{blocking}: {f.get('description', '')}"
            )
            if f.get("file_path"):
                findings_text.append(f"   File: {f['file_path']}")
            if f.get("suggestion"):
                findings_text.append(f"   Suggestion: {f['suggestion']}")

        prompt_parts = [
            f"# Address Review Findings: {step.step_id} (Round {round_num})",
            "",
            "## Review Findings to Address",
            "",
            "\n".join(findings_text),
            "",
            "## Requirements",
            f"This step addresses: {', '.join(step.requirements)}",
            "",
            "## Specification",
            self._extract_relevant_spec(context.specification, step.requirements),
            "",
            "## Instructions",
            "Address ALL blocking findings listed above. For each finding:",
            "1. Fix the issue in the relevant file(s)",
            "2. Ensure tests cover the fix",
            "3. Do not introduce new issues",
            "",
            "Respond with JSON containing:",
            "- `files`: Array of {path, action, content} for each file change",
            "- `tests`: Array of test file paths created/updated",
            "- `commit_message`: Clear commit message describing the fixes",
            "- `notes`: Any observations about the fixes",
            "",
            "Respond ONLY with the JSON object.",
        ]

        prompt = "\n".join(prompt_parts)

        logger.info(
            "builder_addressing_findings",
            step_id=step.step_id,
            round_num=round_num,
            findings_count=len(findings),
        )

        response, metrics = await self.invoke(prompt)

        result = self._parse_step_response(step.step_id, response, metrics)
        return result

    async def process_feedback(
        self,
        feedback: str,
        step_id: str,
    ) -> str:
        """
        Process feedback and acknowledge understanding.

        This is used when the Builder receives feedback but isn't
        immediately starting a new step.
        """
        prompt = f"""You've received feedback for step {step_id}:

{feedback}

Briefly acknowledge your understanding of the feedback and what you'll do differently.
Keep your response under 200 words."""

        response, _ = await self.invoke(prompt)
        return response

    @staticmethod
    def _apply_patches(file_path: Path, patches: list[dict[str, str]]) -> str:
        """Apply search/replace patches to an existing file.

        Args:
            file_path: Path to the existing file
            patches: List of {search, replace} dicts

        Returns:
            The patched file content

        Raises:
            AgentError: If a search string is not found in the file
        """
        content = file_path.read_text()
        for patch in patches:
            search = patch.get("search", "")
            replace = patch.get("replace", "")
            if not search:
                continue
            if search not in content:
                raise AgentError(
                    f"Patch search text not found in {file_path.name}: "
                    f"{search[:80]}..."
                )
            content = content.replace(search, replace, 1)
        return content

    def apply_file_changes(
        self,
        changes: list[FileChange],
        project_path: Path,
    ) -> list[str]:
        """
        Apply file changes to the project directory.

        Args:
            changes: List of file changes to apply
            project_path: Path to the project root

        Returns:
            List of modified file paths
        """
        modified_files = []

        for change in changes:
            file_path = project_path / change.path

            if change.action == "delete":
                if file_path.exists():
                    file_path.unlink()
                    modified_files.append(change.path)
            elif change.action == "patch" and change.patches:
                # Apply search/replace patches to existing file
                if file_path.exists():
                    try:
                        patched = self._apply_patches(file_path, change.patches)
                        file_path.write_text(patched)
                        modified_files.append(change.path)
                    except AgentError:
                        # Fall back to full content if available
                        if change.content is not None:
                            file_path.write_text(change.content)
                            modified_files.append(change.path)
                        else:
                            logger.warning(
                                "patch_failed_no_fallback", path=change.path
                            )
            else:
                # Create or modify with full content
                file_path.parent.mkdir(parents=True, exist_ok=True)
                if change.content is not None:
                    file_path.write_text(change.content)
                    modified_files.append(change.path)

        return modified_files
