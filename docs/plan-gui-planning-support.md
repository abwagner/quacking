# Plan: Add Planning Support to GUI Next

## Context

The gui_next NiceGUI interface currently has a "Start Planning" button on the projects page, but it triggers the full orchestration pipeline (planning → plan_review → building) with no user interaction. The user wants full planning workflow support:

1. **Chat-based spec creation** — conversational spec authoring in the GUI
2. **Spec input in GUI** — paste/write spec directly instead of only uploading files
3. **Plan review before build** — pause after planning, show plan, require approval
4. **Plan modification** — skip/reorder/edit steps before approving
5. **Planning progress detail** — token usage, sub-tasks during planning

**Key existing code to reuse:**
- `SpecWriterSkill` (`src/quacking/skills/spec_writing.py`) — already has conversational spec creation, LLM-assisted generation, state serialization. We'll wrap it for daemon/GUI use rather than building from scratch.
- `PersistentAgent` (`src/quacking/agents/base.py:1338`) — base for agents with conversation history, checkpoint/restore.
- `BuildPlan`/`BuildStep` (`src/quacking/core/models.py:127-230`) — already have `to_dict()`/`from_dict()`, `get_dependent_steps()`.
- `PlanningResult` (`src/quacking/agents/planning.py:38`) — has `build_plan`, `ci_config`, `builder_spec`, `metrics`.
- `VDDOrchestrator.run_project()` (`src/quacking/core/orchestrator.py:376`) — needs to be split for plan-only mode.

**Architectural gap:** `run_project()` tightly couples planning and building — there's no way to pause between them. Both `start` and `start_planning` daemon actions call `run_project()` which goes planning→building automatically.

---

## Phase 0: Orchestrator Plan-Only Mode (Backend Foundation)

### 0.1 Add `plan_only` parameter to orchestrator

**Files**: `src/quacking/core/orchestrator.py`

Add `plan_only: bool = False` parameter to `run_project()`. When `True`, return after Phase 1.5 (plan_review) instead of entering Phase 2 (building). Store `PlanningResult` on `self._planning_result` so it can be retrieved later.

Add `async def run_build_from_plan(self)` method that picks up from where `plan_only` stopped — enters Phase 2 directly using the stored `self.build_plan`.

**Tests** (new `tests/gui_next/test_plan_workflow.py`):
```
TestPlanOnlyMode:
  test_run_project_plan_only_stops_after_planning
  test_run_project_plan_only_returns_planning_result
  test_run_build_from_plan_uses_existing_plan
  test_run_build_from_plan_without_plan_raises
```

### 0.2 Add plan modification to orchestrator

**Files**: `src/quacking/core/orchestrator.py`

Add `modify_plan(modifications: dict)` method that accepts:
- `skip_steps: list[str]` — step IDs to remove
- `reorder_steps: list[str]` — new step order (validates dependencies still satisfied)
- `edit_steps: dict[str, dict]` — step_id → {description, estimated_loc, etc.}

Returns updated `BuildPlan`. Validates dependency constraints after modifications.

**Tests** (add to `tests/gui_next/test_plan_workflow.py`):
```
TestPlanModification:
  test_skip_step_removes_from_plan
  test_skip_step_with_dependents_raises
  test_reorder_steps_validates_dependencies
  test_edit_step_description
  test_modify_plan_returns_updated_plan
```

---

## Phase 1: Daemon Actions for Planning Workflow

### 1.1 New daemon actions

**Files**: `src/quacking/cli.py` (in `handle_ws_message`)

Add these new daemon actions:

| Action | Description | Request | Response |
|--------|-------------|---------|----------|
| `start_planning_only` | Run planning but stop before build | `{spec_content, project_name, project_folder}` | `{type: "ack"}` → broadcasts `planning.complete` event with plan data |
| `get_build_plan` | Get the current build plan | `{}` | `{type: "response", data: {plan: BuildPlan.to_dict()}}` |
| `approve_plan` | Approve plan and start building | `{modifications?: {skip_steps, reorder_steps, edit_steps}}` | `{type: "ack"}` → starts build |
| `modify_plan` | Modify plan without approving | `{skip_steps?, reorder_steps?, edit_steps?}` | `{type: "response", data: {plan: updated_plan}}` |
| `spec_chat` | Send a message to spec creator | `{message: str, project_name?: str}` | `{type: "response", data: {reply: str, state: dict}}` |
| `spec_chat_reset` | Reset spec chat session | `{project_name?: str}` | `{type: "ack"}` |
| `generate_spec` | Generate spec from chat session | `{use_llm?: bool}` | `{type: "response", data: {spec_content: str}}` |

The `start_planning_only` action:
1. Creates orchestrator with `plan_only=True`
2. Calls `run_project()` which stops after planning
3. Broadcasts `planning.complete` event: `{event: "planning.complete", data: {plan: ..., metrics: ..., builder_spec: ...}}`
4. Stores orchestrator in `daemon_state` for later `approve_plan`

The `spec_chat` action:
1. Creates/retrieves `SpecWriterSkill` in `daemon_state["spec_writer"]`
2. Calls `skill.process_input(message)`
3. Returns skill's reply and current state

**Tests** (new `tests/gui_next/test_daemon_planning.py`):
```
TestDaemonPlanningActions:
  test_start_planning_only_ack
  test_get_build_plan_returns_plan_data
  test_approve_plan_starts_build
  test_approve_plan_with_modifications
  test_modify_plan_returns_updated
  test_spec_chat_returns_reply
  test_spec_chat_reset_clears_session
  test_generate_spec_returns_content
```

### 1.2 New broadcast events

Add to daemon broadcasting:
- `planning.started` — when planning phase begins
- `planning.progress` — periodic updates with `{message, tokens_used, elapsed_seconds}`
- `planning.complete` — when plan is ready for review: `{plan, metrics, builder_spec}`
- `build.started` — when build phase begins after approval

---

## Phase 2: GUI Client Extensions

### 2.1 New client methods

**Files**: `src/quacking/gui_next/client.py`

Add data models:
```python
@dataclass
class GUIBuildStep:
    """Build step for GUI display and modification."""
    step_id: str
    component: str
    description: str
    dependencies: list[str]
    estimated_loc: int = 0
    requirements: list[str] = field(default_factory=list)
    testing_requirements: list[str] = field(default_factory=list)
    enabled: bool = True  # False = skipped

@dataclass
class GUIBuildPlan:
    """Build plan for GUI display."""
    project_id: str
    steps: list[GUIBuildStep]
    total_estimated_loc: int = 0
    total_estimated_hours: float = 0.0

    @classmethod
    def from_dict(cls, data: dict) -> "GUIBuildPlan": ...

@dataclass
class SpecChatMessage:
    """A message in the spec creation chat."""
    role: str  # "user" or "assistant"
    content: str
    timestamp: str | None = None
```

Add client methods:
```python
async def start_planning_only(spec_content, project_name, project_folder) -> tuple[bool, str | None]
async def get_build_plan() -> GUIBuildPlan | None
async def approve_plan(modifications=None) -> tuple[bool, str | None]
async def modify_plan(skip_steps=None, reorder_steps=None, edit_steps=None) -> GUIBuildPlan | None
async def spec_chat(message: str, project_name: str | None = None) -> dict
async def spec_chat_reset(project_name: str | None = None) -> bool
async def generate_spec(use_llm: bool = False) -> str | None
```

**Tests** (add to `tests/gui_next/test_client.py`):
```
TestPlanningClient:
  test_start_planning_only_success
  test_start_planning_only_error
  test_get_build_plan_returns_plan
  test_get_build_plan_empty
  test_approve_plan_success
  test_approve_plan_with_modifications
  test_modify_plan_returns_updated
  test_spec_chat_returns_reply
  test_spec_chat_reset
  test_generate_spec_returns_content
```

### 2.2 Extend AppState for planning

**Files**: `src/quacking/gui_next/state.py`

Add to `AppState`:
```python
# Planning state
build_plan: GUIBuildPlan | None = None
planning_metrics: dict = field(default_factory=dict)
plan_approved: bool = False

# Spec chat state
spec_chat_messages: list[SpecChatMessage] = field(default_factory=list)
spec_chat_project_name: str = ""
spec_draft: str = ""
```

Add methods:
```python
def update_build_plan(self, plan: GUIBuildPlan) -> None
def clear_planning_state(self) -> None
def add_spec_chat_message(self, role: str, content: str) -> None
def clear_spec_chat(self) -> None
```

**Tests** (add to `tests/gui_next/test_state.py`):
```
TestPlanningState:
  test_build_plan_default_none
  test_update_build_plan
  test_clear_planning_state
  test_add_spec_chat_message
  test_clear_spec_chat
  test_spec_chat_messages_ordered
```

---

## Phase 3: Spec Creator Page (Chat UI)

### 3.1 Spec creator page

**Files**: New `src/quacking/gui_next/pages/spec_creator.py`

Route: `@ui.page("/spec-creator")`

Layout:
- **Top**: Project name input + "New Chat" button
- **Main area**: Chat interface with scrollable message history
  - User messages on right (blue bubbles)
  - Assistant messages on left (gray bubbles)
  - Typing indicator while waiting for response
- **Input**: Text area + Send button at bottom
- **Right panel**: Live spec preview (rendered markdown)
  - "Generate Spec" button (template-based or LLM-assisted)
  - "Use This Spec" button → navigates to plan review or starts planning

Flow:
1. User enters project name and starts chatting about what they want to build
2. Each message calls `client.spec_chat(message)` which processes via `SpecWriterSkill`
3. User can click "Generate Spec" at any time to get a spec draft
4. User can click "Use This Spec" which either:
   - Saves spec and calls `start_planning_only` → redirects to `/plan-review`
   - Or navigates to a spec editor for manual tweaking first

**Tests** (new `tests/gui_next/test_spec_creator.py`):
```
TestSpecChatState:
  test_initial_state_empty
  test_add_message_appends
  test_clear_chat_resets
  test_message_roles_alternating

TestSpecChatClient:
  test_chat_roundtrip (uses mock_client fixture)
  test_generate_spec_from_chat
  test_reset_chat_session
```

### 3.2 Spec editor component

**Files**: New component in `src/quacking/gui_next/components/spec_editor.py`

A reusable markdown editor/viewer:
- Left pane: textarea for editing spec markdown
- Right pane: rendered markdown preview (using `ui.markdown`)
- Toolbar: Save, Reset, "Start Planning" button

This replaces the file-upload-only approach on the projects page.

### 3.3 Update projects page

**Files**: `src/quacking/gui_next/pages/projects.py`

In the "Start New Project" form, add two tabs:
1. **Upload Spec** (existing behavior)
2. **Write Spec** — inline spec editor component
3. **Chat to Create Spec** — link to `/spec-creator`

Change the "Start Planning" button behavior:
- Instead of calling `start_planning` (which runs full pipeline), call `start_planning_only`
- After planning completes, redirect to `/plan-review`

---

## Phase 4: Plan Review Page

### 4.1 Plan review page

**Files**: New `src/quacking/gui_next/pages/plan_review.py`

Route: `@ui.page("/plan-review")`

Layout:
- **Header**: Project name, planning metrics (tokens, cost, duration)
- **Steps table/list**: Each step shows:
  - Checkbox (enabled/disabled for skip)
  - Step ID, component, description
  - Dependencies (as badges)
  - Estimated LOC
  - Drag handle for reorder (or up/down buttons)
  - Edit button → inline editing
- **Dependency graph**: Visual DAG of steps (using `ui.mermaid` or simple node layout)
- **Action bar**:
  - "Approve & Build" button (green) → calls `approve_plan()` with modifications → redirects to dashboard
  - "Save Changes" button → calls `modify_plan()` to validate and update
  - "Back to Spec" button → returns to spec editor
  - "Reject & Replan" button → goes back to spec creator

**Tests** (new `tests/gui_next/test_plan_review.py`):
```
TestGUIBuildStep:
  test_build_step_from_dict
  test_build_step_defaults
  test_build_step_enabled_default_true

TestGUIBuildPlan:
  test_build_plan_from_dict
  test_build_plan_empty_steps
  test_build_plan_total_loc

TestPlanModificationState:
  test_skip_step_sets_enabled_false
  test_reorder_preserves_all_steps
  test_edit_step_description_updates
  test_modifications_to_dict
```

### 4.2 Planning progress panel

**Files**: `src/quacking/gui_next/components/panels.py` or new `components/planning_progress.py`

A reusable panel that shows:
- Current planning phase (analyzing spec, creating steps, reviewing plan)
- Token usage (input/output, cost)
- Elapsed time
- Animated progress indicator

Listens to `planning.progress` events via the client's event system.

---

## Phase 5: Navigation & Integration

### 5.1 Register new pages

**Files**: `src/quacking/gui_next/pages/__init__.py`

Add imports for:
- `spec_creator_page` from `spec_creator`
- `plan_review_page` from `plan_review`

### 5.2 Sidebar navigation

**Files**: `src/quacking/gui_next/components/sidebar.py`

Add navigation items:
- "Spec Creator" with `edit_note` icon → `/spec-creator`
- "Plan Review" with `checklist` icon → `/plan-review` (only visible when plan exists)

### 5.3 Event handling

**Files**: `src/quacking/gui_next/state.py`

Register handlers for new events:
- `planning.complete` → update `state.build_plan`, show notification, auto-navigate to `/plan-review`
- `planning.progress` → update progress display
- `build.started` → update phase, navigate to dashboard

### 5.4 Update `refresh_all_data`

**Files**: `src/quacking/gui_next/state.py`

Add build plan fetching to `refresh_all_data()`:
```python
if state.phase in ("plan_review", "planning"):
    plan = await client.get_build_plan()
    if plan:
        state.update_build_plan(plan)
```

---

## New Files

| File | Purpose |
|------|---------|
| `src/quacking/gui_next/pages/spec_creator.py` | Chat-based spec creation page |
| `src/quacking/gui_next/pages/plan_review.py` | Plan review and modification page |
| `src/quacking/gui_next/components/spec_editor.py` | Reusable spec markdown editor |
| `tests/gui_next/test_plan_workflow.py` | Orchestrator plan-only mode and modification tests |
| `tests/gui_next/test_daemon_planning.py` | Daemon action tests for planning workflow |
| `tests/gui_next/test_spec_creator.py` | Spec chat state and client tests |
| `tests/gui_next/test_plan_review.py` | Plan review data model and modification tests |

## Modified Files

| File | Changes |
|------|---------|
| `src/quacking/core/orchestrator.py` | Add `plan_only` param, `run_build_from_plan()`, `modify_plan()` |
| `src/quacking/cli.py` | Add 7 new daemon actions (spec_chat, get_build_plan, approve_plan, etc.) |
| `src/quacking/gui_next/client.py` | Add `GUIBuildStep`, `GUIBuildPlan`, `SpecChatMessage` models + 7 new methods |
| `src/quacking/gui_next/state.py` | Add planning state fields, spec chat state, event handlers |
| `src/quacking/gui_next/pages/projects.py` | Add spec input tabs, change planning to plan-only mode |
| `src/quacking/gui_next/pages/__init__.py` | Register new pages |
| `src/quacking/gui_next/components/sidebar.py` | Add Spec Creator and Plan Review nav items |
| `tests/gui_next/test_client.py` | Add `TestPlanningClient` (10 tests) |
| `tests/gui_next/test_state.py` | Add `TestPlanningState` (6 tests) |

## Implementation Order

```
Phase 0 (orchestrator plan-only) ← must be first, backend foundation
  └─→ Phase 1 (daemon actions) ← depends on orchestrator changes
       └─→ Phase 2 (client + state) ← depends on daemon protocol
            ├─→ Phase 3 (spec creator page) ← independent UI
            ├─→ Phase 4 (plan review page) ← independent UI
            └─→ Phase 5 (navigation & integration) ← ties everything together
```

## Verification

1. **Per-phase**: `pytest tests/gui_next/ -x -q` — all tests pass after each phase
2. **Full regression**: `pytest tests/ -x -q` — no breakage in core tests
3. **Integration smoke test**:
   - Start daemon: `uv run quacking daemon`
   - Start GUI: `uv run quacking gui-next`
   - Navigate to `/spec-creator` → chat to create spec → generate spec
   - Spec triggers `start_planning_only` → plan shown at `/plan-review`
   - Modify plan (skip/edit steps) → "Approve & Build" → redirects to dashboard
4. **Estimated new tests**: ~45-50 across 4 new + 3 modified test files
