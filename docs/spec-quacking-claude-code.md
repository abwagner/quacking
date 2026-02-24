# Spec: Quacking via Claude Agent SDK

## 1. Overview & Motivation

### Current Architecture

Quacking orchestrates multiple Claude agents via direct Anthropic API calls. The Python orchestrator manages the full VDD loop: planning, building, CI, review, and spec management. The **Builder agent** generates code as JSON file descriptions (path, action, content), and the Python orchestrator parses that JSON and applies file changes to disk via `apply_file_changes()`.

### Problem

The Builder's JSON-based file generation is indirect and lossy:

- The Builder must describe entire files as JSON strings, losing natural code structure
- The orchestrator must parse and apply file changes, adding a translation layer
- On CI retries, the Builder needs all existing source files injected into its prompt (CI fix mode) because it cannot read the project itself
- The Builder cannot run tests or iterate on failures within its own session — it depends entirely on the orchestrator's CI loop for feedback
- JSON output format limits the Builder to batch file operations rather than incremental, surgical edits

### Solution

Replace the Builder agent with a **Claude Agent SDK session** that directly reads, writes, edits, and tests files using Claude Code's native tools (Read, Write, Edit, Bash, Glob, Grep).

### What Stays the Same

Everything except the Builder:

| Component | Status |
|-----------|--------|
| `Orchestrator` (scheduling, coordination) | Unchanged |
| `WorkScheduler` (step state machine) | Unchanged |
| `PlanningAgent` (plan creation) | Unchanged |
| `CodeReviewerAgent` (review against canonical spec) | Unchanged |
| `SpecReviewerAgent` (plan review) | Unchanged |
| `SpecManagerAgent` (findings transformation) | Unchanged |
| `CIManager` (formal CI execution) | Unchanged |
| `EscalationHandler` (human decision points) | Unchanged |

## 2. Architecture

### Hybrid Model

```
Python Orchestrator (unchanged)
  ├── Planning Agent        → Anthropic API (unchanged)
  ├── Builder Agent         → Claude Agent SDK session (REPLACED)
  ├── Code Reviewer         → Anthropic API, ephemeral (unchanged)
  ├── Spec Reviewer         → Anthropic API, ephemeral (unchanged)
  ├── Spec Manager          → Anthropic API, persistent (unchanged)
  ├── Work Scheduler        → Python (unchanged)
  ├── CI Manager            → Python (unchanged)
  └── Escalation Handler    → Python, file-based polling (unchanged)
```

### Why This Hybrid

- **Token efficient** — The Python orchestrator manages state for free (no LLM tokens). Only builder and reviewer API calls cost tokens.
- **Full VDD preservation** — Information asymmetry, adversarial review, traps, and spec manager firewall all maintained.
- **Better code generation** — Claude Code's native tool use (Edit, Bash, Glob) is more natural than JSON file descriptions.
- **Builder self-iteration** — The CC builder can run tests and fix issues in its own agentic loop before handing off to formal CI.

### Key Source Files

| File | Relevant Code |
|------|--------------|
| `src/quacking/core/orchestrator.py` | `run_project()`, `_assign_to_builder()`, `_run_review()` |
| `src/quacking/agents/builder.py` | `BuilderAgent`, `execute_step()`, `execute_subtask()`, `apply_file_changes()` |
| `src/quacking/agents/base.py` | `Agent.invoke()`, `PersistentAgent`, `AgentMetrics` |
| `src/quacking/core/config.py` | `ModelConfig`, `QuackingConfig`, cost calculation |
| `src/quacking/core/ci_manager.py` | `CIManager`, `run_pre_commit_hooks()`, `run_post_commit_runners()` |
| `src/quacking/core/work_scheduler.py` | `WorkScheduler`, step states (PENDING → IN_PROGRESS → COMMITTED → CI_PASSED → REVIEWED) |

## 3. Builder Replacement: Claude Agent SDK Integration

### SDK Package

```
pip install claude-agent-sdk
```

Package: `claude-agent-sdk` (>= 0.1.39). The SDK bundles the Claude Code CLI automatically.

### New `CCBuilderAgent` Class

Replace `BuilderAgent(PersistentAgent)` with `CCBuilderAgent`. Unlike `BuilderAgent`, the CC variant does **not** extend `PersistentAgent` — each step gets a fresh SDK session. The class manages prompt construction, SDK invocation, sandbox enforcement, and metrics extraction.

```python
# src/quacking/agents/cc_builder.py

from claude_agent_sdk import (
    query,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    AssistantMessage,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
    CLINotFoundError,
    ProcessError,
)

class CCBuilderAgent:
    """Builder agent backed by Claude Agent SDK sessions."""

    def __init__(self, config: QuackingConfig, cc_config: CCBuilderConfig):
        self.config = config
        self.cc_config = cc_config
        self.project_path = config.project_repo
        self._metrics: AgentMetrics | None = None

    async def execute_step(
        self, context: BuilderContext, sub_tasks: list[dict] | None = None
    ) -> BuilderStepResult:
        """Execute a build step via Claude Agent SDK session."""
        ...

    async def address_findings(
        self, context: BuilderContext, findings: list[dict], round_num: int
    ) -> BuilderStepResult:
        """Address review findings in a new SDK session."""
        ...

    async def analyze_step(self, context: BuilderContext) -> dict[str, Any]:
        """Lightweight step analysis — keep as Anthropic API call (Haiku)."""
        ...
```

### Step Execution Flow

```
1. Orchestrator calls cc_builder.execute_step(context)
2. CCBuilderAgent constructs system prompt (builder spec + role instructions)
3. CCBuilderAgent constructs user prompt (step description + requirements)
4. SDK query() launches Claude Code session in project_path
5. Claude Code reads files, writes code, runs tests (if allowed), iterates
6. SDK yields messages; CCBuilderAgent collects metrics from ResultMessage
7. Orchestrator runs `git diff` to identify changed files
8. Orchestrator runs `git add` + `git commit`
9. Formal CI runs (pre-commit hooks + post-commit runners)
10. Review proceeds as normal
```

### SDK Usage Pattern

```python
async def _run_sdk_session(
    self, system_prompt: str, user_prompt: str
) -> tuple[ResultMessage, list[AssistantMessage]]:
    """Run a single SDK session and collect results."""

    options = ClaudeAgentOptions(
        system_prompt=system_prompt,
        model=self.config.models.builder,
        cwd=str(self.project_path),
        permission_mode="bypassPermissions",
        allowed_tools=self.cc_config.allowed_tools,
        max_turns=self.cc_config.max_turns_per_step,
        max_budget_usd=self.cc_config.max_budget_per_step_usd,
        can_use_tool=self._sandbox_callback,
    )

    messages: list[AssistantMessage] = []
    result: ResultMessage | None = None

    async for message in query(prompt=user_prompt, options=options):
        if isinstance(message, AssistantMessage):
            messages.append(message)
        elif isinstance(message, ResultMessage):
            result = message

    if result is None:
        raise ProcessError("SDK session ended without ResultMessage")

    return result, messages
```

### Address Findings Flow

When the Code Reviewer identifies issues, the Spec Manager transforms findings into a builder-facing feedback document (stripping canonical spec references). The CC builder receives this as a **new SDK session** with the findings context:

```python
async def address_findings(
    self, context: BuilderContext, findings: list[dict], round_num: int
) -> BuilderStepResult:
    system_prompt = self._build_system_prompt(context)
    user_prompt = self._build_findings_prompt(context, findings, round_num)
    result, messages = await self._run_sdk_session(system_prompt, user_prompt)
    return self._extract_result(context.step_id, result, messages)
```

Each findings round is a fresh session. The CC builder can read the current project state (including its own changes from previous rounds) since `cwd` points to the project repo.

### Step Analysis

Keep `analyze_step()` as a lightweight **direct Anthropic API call** using the analysis model (typically Haiku). Step analysis is a simple classification task that doesn't benefit from tool use:

```python
async def analyze_step(self, context: BuilderContext) -> dict[str, Any]:
    """Use standard Anthropic API for step analysis (Haiku)."""
    # Reuse existing Agent._call_api() pattern
    # Returns: complexity estimate, suggested approach, dependency analysis
    ...
```

### Sub-task Decomposition

Two options for handling decomposed steps:

1. **One SDK session per sub-task** (recommended): The orchestrator splits the step, and each sub-task gets its own `query()` session with focused scope. This provides better cost control and clearer git diffs per sub-task.

2. **Single SDK session handles all sub-tasks**: Pass all sub-tasks in one prompt and let CC handle sequencing. Simpler but harder to attribute costs and review per sub-task.

The recommended approach (option 1) aligns with the existing `execute_subtask()` pattern:

```python
async def execute_subtask(
    self, context: BuilderContext, sub_task: dict, subtask_index: int, total_subtasks: int
) -> SubtaskResult:
    system_prompt = self._build_system_prompt(context)
    user_prompt = self._build_subtask_prompt(context, sub_task, subtask_index, total_subtasks)
    result, messages = await self._run_sdk_session(system_prompt, user_prompt)
    return self._extract_subtask_result(sub_task["id"], result, messages)
```

### Session Management

- **Fresh session per step** — No persistent conversation across steps. Each `execute_step()`, `address_findings()`, or `execute_subtask()` call creates a new SDK session via `query()`.
- **No `ClaudeSDKClient`** — We use the stateless `query()` function, not the stateful `ClaudeSDKClient`. The orchestrator already manages state across steps.
- **Why fresh sessions** — VDD requires clean information boundaries between steps. The Builder should not carry implicit context from step N into step N+1.

## 4. Spec Integrity Protection (Sandboxing)

### Requirement

The Builder **can read** the canonical spec — it receives a copy embedded in its system prompt. The concern is not about reading but about **unreviewed modifications**. If the Builder could modify the canonical spec directly, the Reviewer might not notice the goals have shifted, undermining the entire review loop.

**Protection model:** The Builder works from a **read-only copy** of the spec (embedded in its prompt). It cannot write to the canonical spec file in `.quacking/`. Any spec change proposals go through the SpecReviewer → SpecManager pipeline, ensuring all modifications are reviewed against the original canonical spec before being applied.

### Sandbox Mechanisms

#### 1. Working Directory Isolation

```python
ClaudeAgentOptions(
    cwd=str(self.config.project_repo),  # e.g., /workspaces/textstats
    # NOT the .quacking/ parent directory
)
```

The SDK session's working directory is the **project repo**, not the orchestrator workspace. The `.quacking/` directory (containing the live canonical spec, escalation files, reviewer transcripts) is outside the CC builder's natural scope.

#### 2. `can_use_tool` Callback

The SDK's `can_use_tool` parameter provides a Python callback that intercepts every tool call before execution. The callback **blocks writes** to orchestrator-managed files while allowing reads within the project:

```python
from claude_agent_sdk.types import PermissionResultAllow, PermissionResultDeny

# Paths the builder must not WRITE to (but can read via prompt-embedded copy)
WRITE_DENY_PATTERNS = [
    ".quacking/",               # All orchestrator state
    "canonical_spec.md",        # Canonical spec (live copy)
    "canonical-spec.md",
]

async def _sandbox_callback(
    tool_name: str,
    input_data: dict[str, Any],
    context: ToolPermissionContext,
) -> PermissionResultAllow | PermissionResultDeny:
    """Prevent builder from modifying orchestrator-managed files."""

    # Block WRITE operations to protected paths
    if tool_name in ("Write", "Edit"):
        path = input_data.get("file_path", "")
        for pattern in WRITE_DENY_PATTERNS:
            if pattern in str(path).lower():
                self._log_sandbox_violation(tool_name, path)
                return PermissionResultDeny(
                    message=f"Write denied: {pattern} is managed by the orchestrator",
                )

    # Block Bash commands that could modify protected files
    if tool_name == "Bash":
        command = input_data.get("command", "")
        # Check for write-oriented commands targeting protected paths
        write_commands = ["mv ", "cp ", "rm ", "tee ", "sed -i", ">>", "> "]
        for pattern in WRITE_DENY_PATTERNS:
            if pattern in command.lower():
                for wcmd in write_commands:
                    if wcmd in command.lower():
                        self._log_sandbox_violation(tool_name, command)
                        return PermissionResultDeny(
                            message=f"Write denied: command modifies {pattern}",
                        )

    return PermissionResultAllow(updated_input=input_data)
```

#### 3. Spec Delivery: Read-Only Copy in System Prompt

The Builder receives the canonical spec (or the builder-facing version produced by the Planning Agent) **embedded in its system prompt**. This is a snapshot — a read-only copy. The Builder cannot modify the source file, and any changes to the spec must go through the SpecManager pipeline:

```
Builder proposes spec change → SpecChangeProposal (via structured output)
  → SpecReviewer evaluates against canonical spec
  → SpecManager applies if approved
```

#### 4. Audit Logging

Use SDK hooks to log all file access for post-run security verification:

```python
async def _audit_file_access(
    input_data: dict[str, Any],
    tool_use_id: str | None,
    context: HookContext,
) -> dict[str, Any]:
    """Log all file read/write operations for audit."""
    tool_name = input_data.get("tool_name", "")
    if tool_name in ("Read", "Write", "Edit", "Glob", "Grep"):
        path = input_data.get("tool_input", {}).get("file_path", "")
        logger.info(f"[AUDIT] {tool_name}: {path}")
    return {}

# In ClaudeAgentOptions:
hooks={
    "PostToolUse": [HookMatcher(hooks=[_audit_file_access])],
}
```

### Testing Spec Integrity

Integration tests must verify:
- CC builder cannot `Write` or `Edit` any file matching write-deny patterns
- CC builder cannot use `Bash` to overwrite or delete protected files
- CC builder **can** `Read` project files normally (no read restrictions within project)
- Spec change proposals flow through the SpecReviewer pipeline, not direct file writes
- Audit log captures all file access attempts (reads and writes, allowed and denied)

## 5. Builder Prompt Design

### Current vs. CC Approach

| Aspect | Current (JSON Builder) | CC Builder |
|--------|----------------------|------------|
| System prompt | Role + spec + output format instructions | Role + spec (cached) |
| User prompt | Full step context + existing file contents + format examples | Step description + requirements |
| Output | JSON with `file_changes` array → parsed into `BuilderStepResult` | Direct file operations via tools + structured output for metadata |
| File context | Injected into prompt (`existing_file_contents`) | CC reads files on demand |
| CI retry | `_build_ci_fix_prompt()` with full source + error output | New session with CI output in prompt; CC reads its own code |
| Commit message | Extracted from JSON response | Extracted from structured output |
| Spec changes | `SpecChangeProposal` list in JSON response | Extracted from structured output (or MCP tool) |

### System Prompt Template

The system prompt is passed via `ClaudeAgentOptions.system_prompt` and benefits from SDK-level prompt caching:

```
You are a software builder working on a project. Your role is to implement
code changes according to the step specification below.

## Constraints
- You MUST only implement what is specified in the step requirements
- You MUST NOT modify files outside the project repository
- You MUST follow the project's existing code style and conventions
- You MUST write tests for new functionality when the step requires it
- You MUST commit nothing — the orchestrator handles git operations

## Specification
{spec_content}

## Project Structure
{project_structure_summary}
```

The spec is embedded directly in the system prompt. Since it's typically 2,000–10,000 tokens, it benefits from Anthropic's prompt caching (minimum 2048 tokens for Opus).

### User Prompt Template (Step Execution)

```
## Step: {step_id}
Component: {component}
Description: {step_description}

## Requirements
{requirements_list}

## Dependencies
The following steps have been completed:
{completed_dependencies}

## Instructions
1. Read the existing codebase to understand the current state
2. Implement the requirements listed above
3. Ensure all existing tests continue to pass
4. Write new tests for the functionality you add
{conditional: 5. Run `pytest` to verify your changes pass}

Do not create git commits. The orchestrator will handle committing your changes.
```

### User Prompt Template (CI Fix Retry)

```
## CI Failure — Fix Required

Step: {step_id}
Component: {component}

The previous implementation failed CI. Here is the test output:

```
{ci_output}
```

## Instructions
1. Read the failing test output carefully
2. Read the relevant source files to understand the issue
3. Make targeted fixes — do NOT rewrite files from scratch
4. Run the tests locally to verify your fix
```

### User Prompt Template (Address Findings)

```
## Review Findings — Round {round_num}

Step: {step_id}
Component: {component}

The code reviewer identified the following issues:

{findings_document}

## Instructions
1. Read each finding carefully
2. Read the relevant source files
3. Address each finding with minimal, targeted changes
4. Run tests to verify your changes don't break anything
```

### Key Difference: Less Prompt, More Tool Use

The current Builder requires massive prompts because it can't read files. The CC builder can `Read` files on demand, so prompts are smaller and more focused. This shifts cost from input tokens (prompt) to tool-use turns (agentic loops), which is generally more efficient for complex steps.

## 5a. Output Handling: From JSON to Structured Output

### The Problem

The current builder returns a JSON document that the orchestrator parses into structured dataclasses. The CC builder writes files directly via tool use — there is no JSON response. But the orchestrator still needs several pieces of metadata that the JSON response provided:

| Data | Current Source | Used By |
|------|---------------|---------|
| `file_changes: list[FileChange]` | JSON `files` array | `apply_file_changes()` → writes to disk |
| `commit_message: str` | JSON `commit_message` field | `git commit -m` |
| `files_created: list[str]` | JSON `files_created` | Metrics, CI tracking |
| `files_modified: list[str]` | JSON `files_modified` | Metrics, CI tracking |
| `tests_created: list[str]` | JSON `tests_created` | Coverage tracking |
| `spec_changes: list[SpecChangeProposal]` | JSON `spec_changes` array | SpecReviewer pipeline |
| `notes: str` | JSON `notes` field | Logging |

### What's No Longer Needed

**`file_changes` and `apply_file_changes()`** — The CC builder writes files directly to disk using Write/Edit tools. The orchestrator no longer needs to parse file descriptions and apply them. Changed files are detected via `git diff --name-only HEAD` after the session completes.

**`files_created`, `files_modified`** — Derivable from `git diff`:
```python
# New files (untracked or added)
git diff --name-only --diff-filter=A HEAD

# Modified files
git diff --name-only --diff-filter=M HEAD
```

**`tests_created`** — Derivable from the created files list by convention (files matching `test_*.py` or `*_test.py`).

### What Still Needs Extraction

**`commit_message`** and **`spec_changes`** cannot be inferred from the filesystem. The CC builder must communicate these back to the orchestrator.

### Solution: SDK Structured Output

The Claude Agent SDK supports structured output via `ClaudeAgentOptions.output_format`:

```python
BUILDER_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "commit_message": {
            "type": "string",
            "description": "Concise commit message summarizing changes made",
        },
        "spec_changes": {
            "type": "array",
            "description": "Proposed changes to the specification (empty if none)",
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
                "required": ["requirement_id", "change_type", "description", "rationale"],
            },
        },
        "notes": {
            "type": "string",
            "description": "Any notes about the implementation (optional)",
        },
    },
    "required": ["commit_message", "spec_changes"],
}

options = ClaudeAgentOptions(
    # ... other options ...
    output_format={
        "type": "json_schema",
        "schema": BUILDER_OUTPUT_SCHEMA,
    },
)
```

The SDK returns this in `ResultMessage.structured_output`, which the orchestrator parses:

```python
def _extract_result(
    self, step_id: str, result: ResultMessage, messages: list[AssistantMessage]
) -> BuilderStepResult:
    """Extract BuilderStepResult from CC session output."""

    # Structured metadata from SDK
    output_data = result.structured_output or {}
    commit_message = output_data.get("commit_message", f"Implement {step_id}")
    spec_changes = [
        SpecChangeProposal(**sc) for sc in output_data.get("spec_changes", [])
    ]

    # File tracking from git
    modified_files = self._get_modified_files()
    created_files = self._get_created_files()
    test_files = [f for f in created_files if self._is_test_file(f)]

    return BuilderStepResult(
        step_id=step_id,
        output=BuilderOutput(
            step_id=step_id,
            files_created=created_files,
            files_modified=modified_files,
            tests_created=test_files,
            commit_message=commit_message,
            spec_changes=spec_changes,
            notes=output_data.get("notes"),
        ),
        file_changes=[],  # Empty — CC already applied changes to disk
        commit_message=commit_message,
        metrics=self._extract_metrics(result),
        success=not result.is_error,
        error=result.result if result.is_error else None,
    )
```

### Alternative: MCP Tool for Spec Changes

Instead of structured output, spec changes could be proposed via a custom MCP tool that the CC builder calls during its session:

```python
@tool("propose_spec_change", "Propose a change to the project specification", {
    "requirement_id": str,
    "change_type": str,
    "description": str,
    "rationale": str,
})
async def propose_spec_change(args: dict[str, Any]) -> dict[str, Any]:
    # Collect proposals during session; orchestrator reads them after
    self._pending_spec_changes.append(SpecChangeProposal(**args))
    return {"content": [{"type": "text", "text": "Spec change proposal recorded."}]}
```

This approach lets the builder propose changes as it discovers them during implementation, rather than retrospectively in the final output. However, structured output is simpler and sufficient for the initial implementation.

### Downstream Impact Summary

| Orchestrator Code | Change Required |
|-------------------|----------------|
| `apply_file_changes()` | **Not called** for CC builder (files already on disk) |
| `_commit_changes()` | Unchanged — uses `commit_message` from structured output |
| `WorkScheduler.on_step_committed()` | Unchanged — receives `modified_files` from git diff |
| `CIManager.run_post_commit_runners()` | Unchanged — operates on committed files |
| SpecReviewer pipeline | Unchanged — receives `spec_changes` from structured output |
| `ContextManager.get_code_reviewer_context()` | Unchanged — uses `git diff` (same format regardless of builder type) |
| `BuilderStepResult` dataclass | Unchanged — CC builder populates same fields, just from different sources |
| `BuilderOutput` dataclass | Unchanged — fields populated from git diff + structured output |

The key insight: **no downstream dataclass changes are needed**. The `CCBuilderAgent` produces the same `BuilderStepResult` the orchestrator expects — it just derives the data from git state and structured output instead of JSON parsing.

## 6. Orchestrator Changes

### Modified Methods

#### `_assign_to_builder(step_id)`

Currently calls `BuilderAgent.execute_step()`, which returns a `BuilderStepResult` with `file_changes`. Both builder types return the same `BuilderStepResult` — the difference is in how the data is sourced (see Section 5a):

```python
async def _assign_to_builder(self, step_id: str) -> None:
    context = self._build_builder_context(step_id)

    if self.config.cc_builder.enabled:
        # CC builder: files already on disk, metadata from structured output + git
        result = await self.cc_builder.execute_step(context)
        modified_files = result.output.files_created + result.output.files_modified
    else:
        # Standard builder: files from JSON, applied to disk
        result = await self.builder.execute_step(context)
        modified_files = BuilderAgent.apply_file_changes(
            result.file_changes, self.config.project_repo
        )

    # Common path: commit, CI, review (identical for both builders)
    commit_hash = self._commit_changes(step_id, result.commit_message, modified_files)
    self.scheduler.on_step_committed(step_id, commit_hash, modified_files)
```

#### After CC Builder Completes

1. **Files already on disk** — CC wrote/edited files during its session. No `apply_file_changes()` needed.
2. **File lists from git** — `CCBuilderAgent._extract_result()` populates `files_created` and `files_modified` from `git diff` (see Section 5a).
3. **Git commit**: Orchestrator runs `git add` + `git commit` using `commit_message` from structured output.
4. **CI**: Runs as before — pre-commit hooks + post-commit runners.
5. **Review**: Reviewer gets `git diff` of CC's changes (identical format regardless of builder type).

### New Methods

#### `_create_cc_builder()`

```python
def _create_cc_builder(self) -> CCBuilderAgent:
    """Factory method for Claude Code builder."""
    return CCBuilderAgent(
        config=self.config,
        cc_config=self.config.cc_builder,
    )
```

#### `_get_modified_files()`

```python
def _get_modified_files(self) -> list[str]:
    """Detect files changed by CC builder via git."""
    result = subprocess.run(
        ["git", "diff", "--name-only", "HEAD"],
        cwd=self.config.project_repo,
        capture_output=True, text=True,
    )
    return [f for f in result.stdout.strip().split("\n") if f]
```

### Error Handling in Orchestrator

```python
async def _assign_to_builder(self, step_id: str) -> None:
    try:
        if self.config.cc_builder.enabled:
            result = await self.cc_builder.execute_step(context)
        else:
            result = await self.builder.execute_step(context)
    except CLINotFoundError:
        if self.config.cc_builder.fallback_to_standard:
            logger.warning("Claude Agent SDK not available, falling back to standard builder")
            result = await self.builder.execute_step(context)
        else:
            raise
    except ProcessError as e:
        # SDK process failure — retry or escalate
        ...
```

### Progress Reporting

Stream CC builder messages to the daemon for GUI display:

```python
async for message in query(prompt=user_prompt, options=options):
    if isinstance(message, AssistantMessage):
        for block in message.content:
            if isinstance(block, ToolUseBlock):
                await self._broadcast_event("builder.tool_use", {
                    "step_id": step_id,
                    "tool": block.name,
                    "input": block.input,
                })
            elif isinstance(block, TextBlock):
                await self._broadcast_event("builder.progress", {
                    "step_id": step_id,
                    "text": block.text[:200],  # Truncate for GUI
                })
```

## 7. Configuration

### New `CCBuilderConfig` Dataclass

```python
@dataclass
class CCBuilderConfig:
    """Configuration for Claude Agent SDK builder."""
    enabled: bool = False                          # Opt-in, not default
    max_turns_per_step: int = 50                   # Max agentic turns per SDK session
    max_budget_per_step_usd: float = 5.0           # Cost cap per step
    allowed_tools: list[str] = field(default_factory=lambda: [
        "Read", "Write", "Edit", "Bash", "Glob", "Grep",
    ])
    allow_builder_testing: bool = True             # Let CC run pytest in its loop
    fallback_to_standard: bool = True              # Fall back to BuilderAgent on SDK failure
    sandbox_deny_paths: list[str] = field(default_factory=lambda: [
        "canonical_spec.md",
        "canonical-spec.md",
        ".quacking/",
    ])
```

### Integration with `QuackingConfig`

```python
@dataclass
class QuackingConfig:
    # ... existing fields ...
    cc_builder: CCBuilderConfig = field(default_factory=CCBuilderConfig)
```

### Config File (`.quacking/config.toml`)

```toml
[cc_builder]
enabled = true
max_turns_per_step = 50
max_budget_per_step_usd = 5.0
allowed_tools = ["Read", "Write", "Edit", "Bash", "Glob", "Grep"]
allow_builder_testing = true
fallback_to_standard = true
sandbox_deny_paths = ["canonical_spec.md", "canonical-spec.md", ".quacking/"]
```

### Activation Methods

| Method | Example |
|--------|---------|
| Config file | `[cc_builder] enabled = true` |
| Environment variable | `QUACKING_CC_BUILDER=1` |
| CLI flag | `quacking run --cc-builder` |

CLI flag and env var override the config file. The flag is a simple boolean toggle.

## 8. CI Integration with CC Builder

### Two-Tier Testing

#### Tier 1: CC Self-Testing (In-Session, Optional)

When `allow_builder_testing=True`, the CC builder has the `Bash` tool and can run `pytest` during its agentic loop. This is purely for the builder's own iteration benefit — it allows the builder to catch and fix test failures before completing its session.

- Self-testing is **not** recorded in formal CI results
- The builder decides when and how often to run tests
- This should reduce formal CI failures significantly

#### Tier 2: Formal CI (Post-Commit, Unchanged)

After the CC builder completes and the orchestrator commits, the existing `CIManager` runs:

1. **Pre-commit hooks**: `ruff check`, `mypy`, etc. via `run_pre_commit_hooks()`
2. **Post-commit runners**: `pytest --cov` via `run_post_commit_runners()`
3. Results feed into `WorkScheduler.on_ci_complete()`
4. On failure: retry loop with new CC session (CI fix prompt)

### CI Retry with CC Builder

On formal CI failure, the orchestrator creates a new CC session with the CI output:

```python
# In orchestrator retry loop:
context.ci_feedback = ci_results.formatted_output()
# No need for context.existing_file_contents — CC can read files
result = await self.cc_builder.execute_step(context)
```

The CC builder reads its own previous code via `Read` tool and applies targeted fixes. This replaces the current CI fix mode (`_build_ci_fix_prompt()` + `existing_file_contents` injection).

### Same-Failure Detection

The existing same-failure detection logic (`classify_ci_failure()`, normalized output comparison) works identically with CC builder output. If two consecutive CI runs produce the same normalized failure, the step is immediately escalated rather than wasting another CC session.

### Controlling Test Execution

If `allow_builder_testing=False`:

```python
# Remove Bash from allowed tools to prevent test execution
allowed_tools = [t for t in self.cc_config.allowed_tools if t != "Bash"]
```

Or use the `can_use_tool` callback to selectively deny `pytest` commands while allowing other Bash usage:

```python
if tool_name == "Bash" and not self.cc_config.allow_builder_testing:
    command = input_data.get("command", "")
    if "pytest" in command or "python -m pytest" in command:
        return PermissionResultDeny(message="Builder testing disabled")
```

## 9. Review Integration

### Unchanged Flow

```
1. CC builder writes/edits files via SDK tools
2. Orchestrator detects changes via `git diff --name-only`
3. Orchestrator commits (git add + git commit)
4. CIManager runs formal CI (pre-commit + post-commit)
5. ContextManager assembles review context (git diff, test results)
6. CodeReviewerAgent evaluates against canonical spec (Anthropic API, ephemeral)
7. If findings → SpecManagerAgent transforms (strips canonical references)
8. Orchestrator creates new CC session with findings document
9. CC builder addresses findings (reads code, applies fixes)
10. Repeat from step 2 (up to 3 review rounds)
```

### What's Different

- **Git diff is identical**: The reviewer sees the same `git diff` format regardless of whether code was generated by JSON→apply or CC tool use
- **Findings round = new session**: Each "address findings" call creates a fresh `query()` session (not a continued conversation)
- **More granular edits**: CC's `Edit` tool produces surgical changes (find-and-replace) rather than full file replacements, resulting in cleaner diffs for the reviewer
- **Builder reads its own code**: When addressing findings, the CC builder reads the current file state rather than having it injected via prompt

### Review Quality Improvement

CC builder changes are expected to produce better review experiences because:
- Smaller, more focused diffs (Edit tool vs full file replacement)
- Self-tested code (if `allow_builder_testing=True`) means fewer CI failures
- Fewer CI retries means fewer confusing multi-iteration diffs

## 10. Error Handling & Fallback

### CC-Specific Errors

| Error | Handling |
|-------|----------|
| `CLINotFoundError` | Claude Agent SDK / CLI not installed. Fall back to standard `BuilderAgent` if `fallback_to_standard=True`, otherwise raise. |
| `ProcessError` | SDK process crashed. Retry the step (new session), then escalate after max retries. |
| `CLIConnectionError` | Connection to CLI failed. Retry once, then fall back or escalate. |
| `CLIJSONDecodeError` | Malformed SDK output. Log and retry. |
| Budget exceeded (`max_budget_usd`) | `ResultMessage.is_error=True`. Escalate to human with cost details. |
| Max turns exceeded (`max_turns`) | `ResultMessage.is_error=True`. Retry with higher budget or escalate. |
| Sandbox violation | `can_use_tool` returns `PermissionResultDeny`. Logged and denied. CC builder continues with reduced information — this is by design. |

### Graceful Degradation Strategy

```python
async def _assign_to_builder_with_fallback(self, step_id: str) -> None:
    """Try CC builder, fall back to standard on failure."""
    cc_failures = 0
    max_cc_failures = 2

    while cc_failures < max_cc_failures:
        try:
            result = await self.cc_builder.execute_step(context)
            return result
        except (CLINotFoundError, CLIConnectionError):
            break  # Immediate fallback
        except ProcessError:
            cc_failures += 1
            logger.warning(f"CC builder failed ({cc_failures}/{max_cc_failures})")

    if self.config.cc_builder.fallback_to_standard:
        logger.info("Falling back to standard BuilderAgent")
        result = await self.builder.execute_step(context)
        return result
    else:
        raise EscalationRequired(f"CC builder failed {cc_failures} times")
```

### Per-Step Fallback

The fallback decision is per-step, not global. If the CC builder fails for step-03 but succeeds for step-04, only step-03 uses the standard builder.

## 11. Metrics & Cost Tracking

### From SDK `ResultMessage`

The `ResultMessage` returned at the end of each `query()` session provides:

```python
@dataclass
class ResultMessage:
    subtype: str              # "success" or "error"
    duration_ms: int          # Wall clock time
    duration_api_ms: int      # API call time only
    is_error: bool            # Whether session ended in error
    num_turns: int            # Number of agentic turns
    session_id: str           # SDK session identifier
    total_cost_usd: float | None  # Total session cost
    usage: dict[str, Any] | None  # Token usage breakdown
    result: str | None        # Final text result
```

### Mapping to Existing `AgentMetrics`

```python
def _extract_metrics(self, result: ResultMessage) -> AgentMetrics:
    usage = result.usage or {}
    return AgentMetrics(
        agent_type="cc_builder",
        model=self.config.models.builder,
        input_tokens=usage.get("input_tokens", 0),
        output_tokens=usage.get("output_tokens", 0),
        cache_creation_tokens=usage.get("cache_creation_tokens", 0),
        cache_read_tokens=usage.get("cache_read_tokens", 0),
        duration_seconds=result.duration_ms / 1000,
        cost=result.total_cost_usd or 0.0,
        success=not result.is_error,
        error=result.result if result.is_error else None,
    )
```

### New CC-Specific Metrics

| Metric | Source | Purpose |
|--------|--------|---------|
| `num_turns` | `ResultMessage.num_turns` | Agentic turns per step (unique to CC mode) |
| `tool_use_breakdown` | Count `ToolUseBlock` by `name` from `AssistantMessage` stream | How many Read/Write/Edit/Bash calls per step |
| `self_test_count` | Count Bash tool calls containing `pytest` | How many times CC ran tests in its loop |
| `duration_api_ms` | `ResultMessage.duration_api_ms` | API time vs wall time ratio |

### Metrics Storage

CC metrics integrate into the existing `AgentMetrics` and project metrics infrastructure. The `agent_type` field distinguishes `"cc_builder"` from `"builder"` for comparison analysis.

## 12. CLI & Daemon Changes

### CLI

#### New Flag

```bash
quacking run --cc-builder          # Enable CC builder for this run
quacking run --no-cc-builder       # Force standard builder (override config)
```

#### Doctor Check

```bash
quacking doctor
```

Add a new check:

```python
def check_cc_builder_available() -> tuple[bool, str]:
    """Verify Claude Agent SDK is installed and functional."""
    try:
        import claude_agent_sdk
        return True, f"claude-agent-sdk {claude_agent_sdk.__version__} available"
    except ImportError:
        return False, "claude-agent-sdk not installed (pip install claude-agent-sdk)"
```

### Daemon Events

New WebSocket events for GUI progress tracking:

| Event | Payload | When |
|-------|---------|------|
| `builder.tool_use` | `{step_id, tool, input_summary}` | CC builder uses a tool |
| `builder.self_test` | `{step_id, test_output_summary, passed}` | CC builder runs pytest |
| `builder.session_start` | `{step_id, mode: "claude_code"}` | CC session begins |
| `builder.session_end` | `{step_id, num_turns, cost_usd, success}` | CC session completes |

### Status Field

Add to the status response:

```json
{
  "builder_mode": "claude_code",
  "cc_session_active": true,
  "cc_current_turn": 12,
  "cc_budget_remaining_usd": 3.50
}
```

## 13. Testing Strategy

### Unit Tests

#### `test_cc_builder.py`

```python
class TestCCBuilderAgent:
    async def test_execute_step_success(self, mock_query):
        """Verify execute_step calls query() with correct options."""

    async def test_execute_step_with_subtasks(self, mock_query):
        """Verify sub-task decomposition creates separate sessions."""

    async def test_address_findings_new_session(self, mock_query):
        """Verify findings create a fresh SDK session."""

    async def test_metrics_extraction(self):
        """Verify ResultMessage fields map to AgentMetrics correctly."""

    async def test_budget_exceeded_handling(self, mock_query):
        """Verify budget exceeded triggers escalation."""

    async def test_max_turns_exceeded(self, mock_query):
        """Verify max turns exceeded triggers retry/escalation."""
```

#### `test_cc_sandbox.py`

```python
class TestSandboxCallback:
    async def test_deny_canonical_spec_read(self):
        """Verify Read of canonical_spec.md is denied."""

    async def test_deny_canonical_spec_glob(self):
        """Verify Glob matching canonical spec is denied."""

    async def test_deny_quacking_directory_access(self):
        """Verify access to .quacking/ is denied."""

    async def test_deny_bash_cat_canonical(self):
        """Verify Bash 'cat canonical_spec.md' is denied."""

    async def test_allow_normal_project_read(self):
        """Verify normal project file access is allowed."""

    async def test_violation_logging(self):
        """Verify sandbox violations are logged for audit."""
```

#### `test_cc_config.py`

```python
class TestCCBuilderConfig:
    def test_default_config(self):
        """Verify CC builder is disabled by default."""

    def test_config_from_toml(self):
        """Verify TOML config loading."""

    def test_env_var_override(self):
        """Verify QUACKING_CC_BUILDER env var enables CC builder."""

    def test_cli_flag_override(self):
        """Verify --cc-builder CLI flag enables CC builder."""
```

### Integration Tests

#### End-to-End

```python
class TestCCBuilderIntegration:
    async def test_full_step_lifecycle(self):
        """spec → plan → CC build → commit → CI → review → complete"""

    async def test_ci_retry_with_cc(self):
        """CC build → CI fail → new CC session with CI output → CI pass"""

    async def test_findings_round_with_cc(self):
        """CC build → review findings → new CC session → re-review"""

    async def test_fallback_to_standard(self):
        """CC fails → standard BuilderAgent completes the step"""
```

#### Spec Integrity

```python
class TestSpecIntegrity:
    async def test_cc_cannot_write_canonical_spec(self):
        """Run CC session, verify Write to canonical_spec.md is blocked."""

    async def test_cc_cannot_edit_canonical_spec(self):
        """Run CC session, verify Edit of canonical_spec.md is blocked."""

    async def test_cc_cannot_bash_modify_canonical(self):
        """Verify Bash commands that modify .quacking/ files are blocked."""

    async def test_cc_can_read_project_files(self):
        """Verify normal project file reads are allowed."""

    async def test_spec_changes_flow_through_pipeline(self):
        """Verify spec change proposals go through SpecReviewer, not direct writes."""

    async def test_audit_log_completeness(self):
        """Verify audit log captures all file access attempts."""
```

### Comparison Tests

For benchmarking CC builder vs standard builder:

```python
class TestBuilderComparison:
    async def test_same_step_both_builders(self):
        """Run identical step with both builders, compare output quality."""

    async def test_cost_comparison(self):
        """Track token usage for same step, compare costs."""

    async def test_ci_pass_rate_comparison(self):
        """Compare first-attempt CI pass rates between builders."""
```

## Appendix: Reuse Map

| What | Current Location | How to Reuse in CC Builder |
|------|-----------------|---------------------------|
| Builder prompt construction | `builder.py:_build_full_step_prompt()` | Adapt for CC system/user prompt split |
| CI fix prompt | `builder.py:_build_ci_fix_prompt()` | Adapt for CC retry session user prompt |
| Step analysis | `builder.py:analyze_step()` | Keep as direct Anthropic API call (Haiku) |
| File change tracking | `builder.py:apply_file_changes()` | Not needed — CC writes directly; use `git diff` for file lists |
| JSON response parsing | `builder.py:_parse_response()` | Not needed — use SDK structured output + git diff instead |
| `BuilderStepResult` | `builder.py:BuilderStepResult` | Same dataclass, populated from `ResultMessage` + git diff |
| `BuilderOutput` | `models.py:BuilderOutput` | Same dataclass, populated from structured output + git diff |
| `SpecChangeProposal` | `models.py:SpecChangeProposal` | Same dataclass, populated from structured output |
| Metrics collection | `base.py:AgentMetrics` | Map from `ResultMessage` fields |
| Prompt caching | `base.py:_format_system_with_caching()` | SDK handles caching via `system_prompt` parameter |
| Retry logic | `orchestrator.py:_assign_to_builder()` | New CC session per retry, same retry count logic |
| Sub-task decomposition | `planning.py:create_sub_tasks()` | One CC session per sub-task |
| Same-failure detection | `ci_manager.py:classify_ci_failure()` | Unchanged — operates on CI output, not builder output |
| Cost calculation | `config.py:calculate_cost()` | Use `ResultMessage.total_cost_usd` directly (SDK calculates cost) |

## Appendix: SDK API Quick Reference

```python
# Package
pip install claude-agent-sdk

# Core imports
from claude_agent_sdk import (
    query,                   # Stateless session function
    ClaudeAgentOptions,      # Configuration dataclass
    AssistantMessage,        # Claude's responses
    ResultMessage,           # Final result with cost/usage
    TextBlock,               # Text content
    ToolUseBlock,            # Tool invocation
    CLINotFoundError,        # CLI not installed
    ProcessError,            # CLI process failure
)

# Permission types
from claude_agent_sdk.types import (
    PermissionResultAllow,   # Allow tool call (optionally modify input)
    PermissionResultDeny,    # Deny tool call (with message)
    ToolPermissionContext,   # Context for permission callback
)

# Hook types
from claude_agent_sdk import HookMatcher, HookContext

# Permission modes
PermissionMode = "default" | "acceptEdits" | "plan" | "bypassPermissions"
```
