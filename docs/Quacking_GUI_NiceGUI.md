# NiceGUI GUI Documentation

**Status:** Primary/Future Implementation
**Version:** 1.0
**Last Updated:** February 6, 2026

---

## Overview

The NiceGUI GUI (`quacking gui-next`) is the next-generation implementation of the Quacking VDD dashboard. It provides a real-time interface built with [NiceGUI](https://nicegui.io/), using WebSocket push updates instead of polling for instant UI responsiveness.

**Related Documentation:**

- [GUI Design](./Quacking_GUI_Design.md) - Conceptual design and shared concepts
- [Streamlit GUI](./Quacking_GUI_Streamlit.md) - Legacy GUI implementation

---

## Technology Stack

| Component | Technology | Rationale |
|-----------|-----------|-----------|
| Framework | NiceGUI | FastAPI + Starlette, Python-native, modern async |
| Real-time Updates | WebSocket push | Instant updates without polling |
| Client | Async `AsyncQuackingDaemonClient` | Non-blocking async WebSocket client |
| UI Updates | `@ui.refreshable` partial updates | Efficient component-level refreshes |
| File Picker | Native OS dialogs | AppleScript (macOS) / zenity (Linux) |

**Advantages:**

- **Instant Updates**: WebSocket push events provide real-time UI updates
- **Efficient Rendering**: Partial updates instead of full page rerenders
- **Async Architecture**: Non-blocking async client for better performance
- **Native File Dialogs**: Better UX than text input for file selection
- **Modern Framework**: Built on FastAPI/Starlette for scalability

---

## Features

### 3.1 Implemented Features

- **Dashboard** with phase indicator, progress, escalations, approvals, metrics, and activity timeline
- **Work tree view** with step details and click-to-expand dialogs
- **Step detail dialogs** showing transcripts and invocations
- **Escalation management** (view, resolve) with inline resolution
- **Approval management** with configuration (mode/threshold) and approval history
- **Metrics display** (tokens, cost) - totals shown, per-agent data available but not rendered
- **History timeline** with event icons and categorization
- **Activity timeline** showing recent agent prompts/responses
- **Project management** - load existing, create new, resume recoverable projects
- **Pause/Resume controls** for orchestration
- **Native file/folder pickers** (macOS AppleScript, Linux zenity)
- **WebSocket push updates** - no polling needed, instant UI updates
- **Connection status** indicator and automatic reconnection

### 3.2 Missing Features (Compared to Streamlit GUI)

The following features from the Streamlit GUI are not yet implemented in `gui_next`:

#### Critical Priority

1. **API Key Setup & Management**
   - API key validation on startup
   - API key setup page with validation
   - Save to user or project location
   - Settings page integration
   - **Impact**: Users must configure API keys via CLI or environment variables

2. **Conversational Spec Creation**
   - Interactive chat interface using `SpecWriterSkill`
   - Real-time spec preview
   - Conversation history
   - "Generate Specification" button
   - **Impact**: Users cannot create specs through conversation; must write spec files manually

3. **Spec Preview with Mermaid Rendering**
   - Extracts mermaid code blocks from markdown
   - Renders mermaid diagrams
   - Shows rendered markdown + diagrams side-by-side
   - **Impact**: Users cannot preview specs before creating projects

#### High Priority

1. **Auto-Refresh Configuration**
   - Checkbox to enable/disable auto-refresh
   - Slider for refresh interval
   - **Note**: Less critical since WebSocket push eliminates need for polling, but manual refresh controls may still be useful

2. **Configurable Daemon URL in Sidebar**
   - Connection settings expander in sidebar
   - Text input for daemon URL
   - Auto-disconnect/reconnect on URL change
   - **Impact**: Users must restart GUI to change daemon URL

3. **Per-Agent Metrics Breakdown**
   - Expandable sections per agent (Builder, Code Reviewer, Spec Reviewer, Spec Manager)
   - Input/output tokens per agent
   - Cost per agent
   - Invocation count per agent
   - **Status**: Data exists in `metrics.by_agent` but not rendered
   - **Impact**: Users cannot see which agents consume the most tokens/cost

4. **Token Approval History Charts**
   - Token usage trend chart (bar chart)
   - Shows recent requests with token counts
   - **Impact**: Users cannot visualize token usage trends over time

5. **Settings Page**
   - API key management section
   - Project info display
   - Models configuration display
   - Batching configuration display
   - JSON view of config
   - **Impact**: Users cannot view or modify configuration through GUI

#### Medium Priority

1. **Archive Page**
   - View archived projects
   - Archive project cards with final status
   - View archived project details
   - **Note**: Depends on daemon support for archive functionality

2. **Project Status Validation**
    - Validates project directory exists
    - Checks for `.quacking` directory
    - Checks for `build_plan.json`
    - Checks for spec files
    - **Status**: Minimal validation currently

3. **Enhanced Sub-Task Integration**
    - Show sub-tasks within step cards
    - Sub-task status indicators
    - **Status**: Simpler implementation than Streamlit GUI

4. **Elapsed Time Calculation**
    - Show elapsed time for in-progress steps
    - Calculate and display duration
    - **Impact**: Users cannot see how long steps have been running

5. **Dependency Status Icons**
    - Visual indicators for step dependencies
    - Show which steps are blocked/waiting
    - **Impact**: Less clear visualization of step dependencies

6. **Enhanced Transcripts**
    - System prompts display
    - Duration formatting
    - Better formatting for long transcripts
    - **Status**: Basic transcript display exists

7. **Work Tree Enhancements**
    - More detailed step information
    - Better status visualization
    - **Status**: Basic work tree exists, could be enhanced

8. **Connection Retry Controls**
    - Manual retry button
    - Connection status details
    - **Status**: Automatic reconnection exists, manual controls could be added

9. **Spec Download**
    - Download spec files from GUI
    - **Impact**: Users must access files directly from filesystem

### 3.3 Roadmap

**Planned Enhancements:**

1. **High Priority**
   - API key management UI
   - Conversational spec creation integration
   - Spec preview with Mermaid rendering
   - Per-agent metrics breakdown rendering
   - Settings page

2. **Medium Priority**
   - Token approval history charts
   - Enhanced project validation
   - Elapsed time calculation
   - Connection retry controls

3. **Low Priority**
   - Archive page (if daemon supports)
   - Enhanced sub-task integration
   - Dependency status icons
   - Enhanced transcripts
   - Work tree enhancements

---

## Architecture

### Directory Structure

```
src/quacking/gui_next/
├── __init__.py              # Package exports
├── main.py                  # Event handlers, connection management, app lifecycle
├── client.py                # AsyncQuackingDaemonClient (WebSocket)
├── state.py                 # AppState dataclass, global client ref, refresh/disconnect
├── components/
│   ├── __init__.py          # Re-exports panels + sidebar
│   ├── panels.py            # All @ui.refreshable panels + step detail dialog
│   └── sidebar.py           # Navigation sidebar
├── pages/
│   ├── __init__.py          # Imports all pages (registers routes)
│   ├── dashboard.py         # @ui.page("/")
│   ├── projects.py          # @ui.page("/projects")
│   ├── worktree.py          # @ui.page("/worktree")
│   ├── escalations.py       # @ui.page("/escalations")
│   ├── approvals.py         # @ui.page("/approvals")
│   ├── metrics.py           # @ui.page("/metrics")
│   └── history.py           # @ui.page("/history")
├── utils/
│   ├── __init__.py          # Re-exports dialog functions
│   └── dialogs.py           # Native file/folder picker (AppleScript/zenity)
└── visualizations/
    └── __init__.py           # DAG/graph renderers (placeholder)
```

### Key Components

#### `AsyncQuackingDaemonClient` (client.py)

Asynchronous WebSocket client for the daemon API:

```python
from quacking.gui_next.client import AsyncQuackingDaemonClient

async with AsyncQuackingDaemonClient("ws://localhost:8765") as client:
    status = await client.get_status()
    print(f"Phase: {status.phase}")

    escalations = await client.get_escalations()
    for esc in escalations:
        print(f"{esc.id}: {esc.question}")

    await client.resolve_escalation("ESC-001", "opt-0", "Approved")
```

#### `AppState` (state.py)

Centralized state management using a dataclass:

```python
@dataclass
class AppState:
    connected: bool = False
    phase: str = "idle"
    current_step: str | None = None
    steps_completed: int = 0
    steps_total: int = 0
    escalations: list[Escalation] = field(default_factory=list)
    approvals: list[ApprovalRequest] = field(default_factory=list)
    metrics: Metrics | None = None
    history: list[dict[str, Any]] = field(default_factory=list)
    # ... more fields
```

#### Event Handling (main.py)

The daemon pushes events over WebSocket. The `handle_daemon_event` function routes them:

- `step.complete` → refresh work tree panel
- `escalation.new` → refresh escalations panel + notify user
- `approval.needed` → refresh approvals panel + notify user
- `orchestration.started/complete/failed` → refresh status panel
- `phase.changed` → refresh status panel
- `rate_limit.hit` → notify user
- `connection.restored` → refresh all panels

---

## Pages

| Page | Route | Description |
|------|-------|-------------|
| **Dashboard** | `/` | Status, progress, escalations, approvals, metrics, activity timeline |
| **Projects** | `/projects` | Load existing projects, create new projects, resume recoverable projects |
| **Work Tree** | `/worktree` | Step progress with click-to-expand detail dialogs and transcripts |
| **Escalations** | `/escalations` | Pending decisions with inline resolution |
| **Approvals** | `/approvals` | Token approval queue, configuration (mode/threshold), approval history |
| **Metrics** | `/metrics` | Token usage and cost breakdown |
| **History** | `/history` | Build history DAG timeline |

### Dashboard Page

Main overview page showing:

- **Status Panel**: Phase indicator, progress bar, current step
- **Metrics Panel**: Total tokens, cost, efficiency metrics
- **Escalations Panel**: Pending escalations requiring decisions
- **Approvals Panel**: Token approval requests
- **Work Tree Panel**: Step progress overview
- **Activity Timeline Panel**: Recent agent prompts and responses

### Projects Page

Project management:

- **Load Existing**: Browse and load projects from filesystem
- **Create New**: Create new project from spec file (native file picker)
- **Resume Recoverable**: List and resume recoverable projects

### Work Tree Page

Detailed step visualization:

- **Step Cards**: Each step with status, description, commit hash
- **Click to Expand**: Opens detail dialog with:
  - Step transcripts
  - Agent invocations
  - Metrics
  - Timing information

### Escalations Page

Escalation management:

- **Pending Escalations**: List of escalations requiring decisions
- **Inline Resolution**: Resolve directly from list view
- **Context Display**: Full escalation context and options

### Approvals Page

Token approval management:

- **Approval Queue**: Pending approval requests
- **Configuration**: Set approval mode (auto/prompt/manual) and thresholds
- **Approval History**: List of past approvals (no charts yet)

### Metrics Page

Resource tracking:

- **Total Metrics**: Overall token usage and cost
- **Per-Step Breakdown**: Metrics per step
- **Note**: Per-agent breakdown data exists but not yet rendered

### History Page

Build history timeline:

- **Event Timeline**: Chronological list of events
- **Event Types**: plan_created, step_assigned, step_committed, step_reviewed, etc.
- **Event Icons**: Visual indicators for different event types
- **Summary Stats**: Counts by event category

---

## Event Handling

The daemon pushes events over the same WebSocket used for requests:

```
Daemon -> {"type": "event", "event": "step.complete", "data": {...}}
       -> {"type": "event", "event": "escalation.new", "data": {...}}
       -> {"type": "event", "event": "orchestration.complete"}
```

The `handle_daemon_event` function in `main.py` routes events to the appropriate panel refreshes and user notifications.

**Event Flow:**

1. Daemon broadcasts event to all connected clients
2. `AsyncQuackingDaemonClient` receives event in WebSocket listener
3. `handle_daemon_event` processes event and updates `AppState`
4. Relevant `@ui.refreshable` panels are refreshed
5. User notifications are shown for important events

---

## Usage

### Installation

The GUI requires the `gui-next` extras:

```bash
# Using uv (recommended)
uv sync --extra gui-next

# Using pip
pip install quacking[gui-next]
```

### Quick Start

#### 1. Start the Daemon

```bash
quacking daemon
```

#### 2. Start the GUI

```bash
quacking gui-next --port 8081
```

#### 3. Open Browser

Navigate to `http://localhost:8081`.

### Command Options

```bash
quacking gui-next [OPTIONS]

Options:
  --port INTEGER       Port for NiceGUI server [default: 8081]
  --daemon-url TEXT   Quacking daemon WebSocket URL [default: ws://localhost:8765]
  --help              Show this message and exit.
```

### Examples

```bash
# Use custom port
quacking gui-next --port 9000

# Connect to remote daemon
quacking gui-next --daemon-url ws://192.168.1.100:8765
```

---

## Development

### Adding a New Page

1. Create a page file in `pages/`:

   ```python
   # pages/my_page.py
   from nicegui import ui
   from quacking.gui_next.components.sidebar import create_sidebar

   @ui.page("/my-page")
   async def my_page():
       create_sidebar()
       with ui.column().classes("w-full p-4"):
           ui.label("My Page").classes("text-3xl font-bold mb-4")
   ```

2. Import it in `pages/__init__.py`.
3. Add a navigation button in `components/sidebar.py`.

### Adding a New Panel

1. Create a `@ui.refreshable` function in `components/panels.py`:

   ```python
   @ui.refreshable
   def my_panel():
       with ui.card():
           ui.label("My Panel")
           # Use state.xxx to access AppState
   ```

2. Call the panel from the appropriate page.
3. Update `handle_daemon_event` to refresh the panel when relevant events occur.

### Event Handling

To handle a new daemon event:

1. Add event handling in `main.py` `handle_daemon_event`:

   ```python
   elif event_name == "my.event":
       # Update AppState
       state.my_field = event.get("data", {})
       # Refresh relevant panels
       my_panel.refresh()
   ```

2. Ensure the event is properly typed in `state.py` if it affects AppState.

### Native File Dialogs

Use the utility functions from `utils/dialogs.py`:

```python
from quacking.gui_next.utils import open_file_dialog, open_folder_dialog

# Open file picker
file_path = await open_file_dialog(title="Select Spec File", extensions=[".md"])

# Open folder picker
folder_path = await open_folder_dialog(title="Select Project Directory")
```

---

## Deployment

### Docker

```dockerfile
# Dockerfile.gui-next
FROM python:3.11-slim

WORKDIR /app
COPY . .

RUN pip install -e ".[gui-next]"

EXPOSE 8081 8765

CMD ["sh", "-c", "quacking daemon & quacking gui-next --port 8081"]
```

```bash
docker build -f Dockerfile.gui-next -t quacking-gui-next .
docker run -p 8081:8081 -p 8765:8765 quacking-gui-next
```

### Standalone Application

NiceGUI apps can be packaged using PyInstaller or similar tools. See NiceGUI documentation for deployment options.

---

## Key Differences from Streamlit GUI

| Aspect | Streamlit GUI (`quacking gui`) | NiceGUI GUI (`quacking gui-next`) |
|--------|---------------------------|-------------------------------|
| Updates | Polling with configurable interval | WebSocket push (instant) |
| Client | Synchronous `QuackingDaemonClient` | Async `AsyncQuackingDaemonClient` |
| UI Updates | Full page rerender | `@ui.refreshable` partial updates |
| File Picker | Text input | Native OS dialog (AppleScript/zenity) |
| Framework | Streamlit | NiceGUI (FastAPI + Starlette) |
| Spec Creation | Conversational + file upload | File upload only (conversational planned) |
| Spec Preview | Mermaid rendering | Not implemented (planned) |
| API Key Setup | Built-in | Not implemented (planned) |
| Settings Page | Full settings view | Not implemented (planned) |
| Per-Agent Metrics | Rendered breakdown | Data exists, not rendered (planned) |

---

## Troubleshooting

### "Cannot connect to daemon"

Ensure the daemon is running:

```bash
quacking daemon
```

Check the daemon URL matches:

```bash
quacking gui-next --daemon-url ws://localhost:8765
```

The GUI will automatically attempt to reconnect if the connection is lost.

### "NiceGUI not installed"

Install GUI dependencies:

```bash
uv sync --extra gui-next
```

### GUI won't start

Check if port is already in use:

```bash
quacking gui-next --port 8082
```

### Native file dialogs not working

- **macOS**: Requires AppleScript (usually pre-installed)
- **Linux**: Requires `zenity` or `kdialog`:

  ```bash
  # Ubuntu/Debian
  sudo apt-get install zenity

  # Fedora
  sudo dnf install zenity
  ```

---

## Related Documentation

- [GUI Design](./Quacking_GUI_Design.md) - Conceptual design and shared concepts
- [Streamlit GUI](./Quacking_GUI_Streamlit.md) - Legacy GUI implementation
- [WebSocket Protocol](./websocket_protocol.md) - Full daemon API specification
- [GUI-Next README](../../src/quacking/gui_next/README.md) - Implementation details
