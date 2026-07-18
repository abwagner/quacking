"""Claude Code print-mode runtime for non-interactive Quacking agents."""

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


class ClaudePrintRuntime(AgentRuntime):
    """Invoke Claude Code with ``claude -p`` and normalized JSON output."""

    name = "claude_print"
    capabilities = frozenset(
        {
            RuntimeCapability.STRUCTURED_OUTPUT,
            RuntimeCapability.TOOL_USE,
            RuntimeCapability.TOKEN_USAGE,
        }
    )

    def __init__(
        self,
        executable: str = "claude",
        default_timeout_seconds: float = 900.0,
    ) -> None:
        self.executable = executable
        self.default_timeout_seconds = default_timeout_seconds

    async def invoke(self, request: AgentRequest) -> AgentResult:
        """Run one non-interactive Claude Code session."""
        self.validate(request.definition)
        command = self._build_command(request)
        prompt = self._build_prompt(request)
        timeout = request.timeout_seconds or self.default_timeout_seconds

        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=request.definition.tool_policy.working_directory,
            )
        except OSError as error:
            raise AgentRuntimeError(f"Unable to start Claude CLI: {error}") from error

        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(prompt.encode()), timeout=timeout
            )
        except TimeoutError as error:
            process.kill()
            await process.wait()
            raise AgentRuntimeError(f"Claude CLI timed out after {timeout} seconds") from error

        stdout_text = stdout.decode(errors="replace")
        stderr_text = stderr.decode(errors="replace")
        if process.returncode != 0:
            detail = stderr_text.strip() or stdout_text.strip() or "no output"
            raise AgentRuntimeError(
                f"Claude CLI exited with status {process.returncode}: {detail}"
            )

        return self._parse_result(stdout_text)

    def _build_command(self, request: AgentRequest) -> list[str]:
        """Build an argv list without shell interpolation."""
        policy = request.definition.tool_policy
        command = [
            self.executable,
            "-p",
            "--output-format",
            "json",
            "--no-session-persistence",
            "--model",
            request.model,
            "--system-prompt",
            request.system_prompt,
        ]
        if request.definition.output_schema is not None:
            command.extend(["--json-schema", json.dumps(request.definition.output_schema)])
        if policy.allowed_tools:
            command.extend(["--allowed-tools", *policy.allowed_tools])
        else:
            command.extend(["--tools", ""])
        if policy.denied_tools:
            command.extend(["--disallowed-tools", *policy.denied_tools])
        if policy.permission_mode:
            command.extend(["--permission-mode", policy.permission_mode])
        return command

    @staticmethod
    def _build_prompt(request: AgentRequest) -> str:
        """Serialize prior turns for a stateless CLI invocation."""
        if len(request.messages) <= 1:
            return request.messages[-1].content if request.messages else ""

        history = "\n\n".join(
            f"[{message.role.upper()}]\n{message.content}" for message in request.messages[:-1]
        )
        return f"## Conversation history\n{history}\n\n## Current request\n{request.messages[-1].content}"

    @staticmethod
    def _parse_result(stdout: str) -> AgentResult:
        """Parse Claude CLI JSON while tolerating usage-field revisions."""
        try:
            payload: dict[str, Any] = json.loads(stdout)
        except json.JSONDecodeError as error:
            raise AgentRuntimeError(f"Claude CLI returned invalid JSON: {error}") from error

        content = payload.get("result") or payload.get("output_text") or payload.get("content")
        if not isinstance(content, str):
            raise AgentRuntimeError("Claude CLI JSON did not contain a text result")

        usage = payload.get("usage") or {}
        if not isinstance(usage, dict):
            usage = {}
        return AgentResult(
            content=content,
            input_tokens=int(usage.get("input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
            cache_creation_tokens=int(usage.get("cache_creation_input_tokens", 0)),
            cache_read_tokens=int(usage.get("cache_read_input_tokens", 0)),
            cost=payload.get("total_cost_usd"),
            trace_id=payload.get("session_id"),
            provider_metadata={"raw_result": payload},
        )
