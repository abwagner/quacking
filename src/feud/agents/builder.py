"""
Builder Agent for Feud VDD Framework.

The Builder Agent is a persistent agent that implements features step by step.
It has access ONLY to the Project Repository and Builder Specification.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from feud.agents.base import PersistentAgent, AgentError, AgentMetrics
from feud.core.models import (
    BuilderContext,
    BuilderOutput,
    BuildStep,
    SpecChangeProposal,
)


@dataclass
class FileChange:
    """A file change produced by the Builder."""
    path: str
    action: str  # "create", "modify", "delete"
    content: Optional[str] = None


@dataclass
class BuilderStepResult:
    """Result of a build step execution."""
    step_id: str
    output: BuilderOutput
    file_changes: list[FileChange]
    commit_message: str
    metrics: AgentMetrics
    success: bool
    error: Optional[str] = None


class BuilderAgent(PersistentAgent):
    """
    Builder Agent that implements features step by step.

    This is a persistent agent that maintains conversation context
    across all build steps. It has access to:
    - Builder Specification (read/write via spec change proposals)
    - Feedback Document (read-only)
    - Project source code (read/write)

    It does NOT have access to:
    - Canonical Specification
    - Orchestrator Repository
    - Raw adversary findings
    """

    @property
    def agent_type(self) -> str:
        return "builder"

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
- Raw adversary review findings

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
- Be thorough - the adversary will try to find issues

## Feedback Response

When you receive feedback:
- Address ALL required corrections
- Don't repeat previous mistakes
- If feedback mentions "consider" or "research", investigate thoroughly
- Use feedback as hints to improve your implementation"""

    async def execute_step(
        self,
        context: BuilderContext,
    ) -> BuilderStepResult:
        """
        Execute a build step.

        Args:
            context: The builder context with spec, feedback, and step info

        Returns:
            BuilderStepResult with file changes and outputs
        """
        step = context.current_step

        # Build the prompt
        prompt = self._build_step_prompt(context)

        # Execute
        try:
            print(f"[Builder] Invoking API for step {step.step_id}...")
            print(f"[Builder] Model: {self.model}, max_tokens: {self.max_tokens}")
            response, metrics = await self.invoke(prompt)
            print(f"[Builder] API response received: {len(response)} chars, {metrics.input_tokens} in / {metrics.output_tokens} out")
            result = self._parse_step_response(step.step_id, response, metrics)
            print(f"[Builder] Parsed result: {len(result.file_changes)} files, commit_msg='{result.commit_message[:50]}...'")
            return result
        except Exception as e:
            print(f"[Builder] ERROR: {e}")
            import traceback
            traceback.print_exc()
            return BuilderStepResult(
                step_id=step.step_id,
                output=BuilderOutput(step_id=step.step_id, files_created=[], files_modified=[], tests_created=[], commit_message=""),
                file_changes=[],
                commit_message="",
                metrics=AgentMetrics(agent_type="builder", model=self.model, success=False, error=str(e)),
                success=False,
                error=str(e),
            )

    def _build_step_prompt(self, context: BuilderContext) -> str:
        """Build the prompt for a step."""
        step = context.current_step

        prompt_parts = [
            f"# Build Step: {step.step_id}",
            "",
            f"## Step Description",
            step.description,
            "",
            f"## Requirements to Implement",
            f"This step addresses: {', '.join(step.requirements)}",
            "",
        ]

        if step.dependencies:
            prompt_parts.extend([
                f"## Dependencies (already completed)",
                f"Steps: {', '.join(step.dependencies)}",
                "",
            ])

        # Add feedback if present
        if context.feedback:
            prompt_parts.extend([
                "## Current Feedback",
                "Address the following feedback from your previous work:",
                "",
                context.feedback,
                "",
            ])

        # Add relevant spec section
        prompt_parts.extend([
            "## Specification",
            "Relevant sections from the Builder Specification:",
            "",
            self._extract_relevant_spec(context.specification, step.requirements),
            "",
        ])

        # Add previous steps summary if available
        if context.previous_steps_summary:
            prompt_parts.extend([
                "## Previous Steps Summary",
                context.previous_steps_summary,
                "",
            ])

        prompt_parts.extend([
            "## Instructions",
            "Implement this step completely. Respond with JSON containing:",
            "- `files`: Array of {path, action, content} for each file change",
            "- `tests`: Array of test file paths created",
            "- `spec_changes`: Array of {id, change_type, section, proposed_text, rationale} if proposing changes",
            "- `commit_message`: Clear commit message",
            "- `notes`: Any observations or concerns",
            "",
            "Respond ONLY with the JSON object.",
        ])

        return "\n".join(prompt_parts)

    def _extract_relevant_spec(self, spec: str, requirements: list[str]) -> str:
        """Extract spec sections relevant to the given requirements."""
        if not requirements:
            return spec

        # Simple extraction - find sections containing requirement IDs
        lines = spec.split("\n")
        relevant_lines = []
        in_relevant_section = False
        current_section_lines = []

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

    def _parse_step_response(
        self,
        step_id: str,
        response: str,
        metrics: AgentMetrics,
    ) -> BuilderStepResult:
        """Parse the response from a step execution."""
        try:
            data = self._parse_json_response(response)
            print(f"[Builder] JSON parsed successfully: {len(data.get('files', []))} files")
        except AgentError as e:
            # Try to extract what we can
            print(f"[Builder] JSON parsing failed: {e}")
            print(f"[Builder] Response preview: {response[:500]}...")
            data = {"files": [], "tests": [], "spec_changes": [], "commit_message": "Build step", "notes": response}

        # Parse file changes
        file_changes = []
        files_created = []
        files_modified = []

        for f in data.get("files", []):
            path = f.get("path", "")
            action = f.get("action", "create")
            content = f.get("content", "")

            file_changes.append(FileChange(path=path, action=action, content=content))

            if action == "create":
                files_created.append(path)
            elif action == "modify":
                files_modified.append(path)

        # Parse spec changes
        spec_changes = []
        for sc in data.get("spec_changes", []):
            spec_changes.append(SpecChangeProposal(
                id=sc.get("id", f"SC-{step_id}-{len(spec_changes)+1}"),
                step_id=step_id,
                change_type=sc.get("change_type", "expansion"),
                section=sc.get("section", ""),
                proposed_text=sc.get("proposed_text", ""),
                rationale=sc.get("rationale"),
            ))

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
            else:
                # Create parent directories
                file_path.parent.mkdir(parents=True, exist_ok=True)

                # Write content
                if change.content is not None:
                    file_path.write_text(change.content)
                    modified_files.append(change.path)

        return modified_files
