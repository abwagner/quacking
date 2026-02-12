# Quacking GUI Next

A real-time dashboard for monitoring and controlling the Quacking VDD orchestration process, built with [NiceGUI](https://nicegui.io/).

## Overview

The Quacking GUI Next provides a real-time interface for:

- **Monitoring** build progress and step status with WebSocket push updates
- **Managing** projects — load existing, create new, resume recoverable
- **Reviewing** escalations that require human decisions
- **Approving** token budget requests with configurable thresholds
- **Tracking** token usage, costs, and build history
- **Controlling** orchestration (start, pause, resume)

Unlike the Streamlit-based GUI (`quacking gui`), this version uses **WebSocket push updates** instead of polling, providing instant UI updates when the daemon state changes.

## Architecture

```
┌─────────────────┐         WebSocket          ┌─────────────────┐
│  Quacking GUI Next  │ ◄─────────────────────────► │  Quacking Daemon    │
│  (NiceGUI)      │    ws://localhost:8765      │  (CLI backend)  │
│  Port 8081      │                             │  Port 8765      │
└─────────────────┘                             └─────────────────┘
        │                                               │
        │ HTTP                                          │
        ▼                                               ▼
   Browser UI                                    Orchestrator
```

## Installation

The GUI requires the `gui-next` extras:

```bash
# Using uv (recommended)
uv sync --extra gui-next

# Using pip
pip install quacking[gui-next]
```

## Quick Start

### 1. Start the Daemon

```bash
quacking daemon
```

### 2. Start the GUI

```bash
quacking gui-next --port 8081
```

### 3. Open Browser

Navigate to `http://localhost:8081`.

## Pages

| Page | Description |
|------|-------------|
| **Dashboard** | Status, progress, escalations, approvals, metrics, activity timeline |
| **Projects** | Load existing projects, create new projects, resume recoverable projects |
| **Work Tree** | Step progress with click-to-expand detail dialogs and transcripts |
| **Escalations** | Pending decisions with inline resolution |
| **Approvals** | Token approval queue, configuration (mode/threshold), approval history |
| **Metrics** | Token usage and cost breakdown |
| **History** | Build history DAG timeline |

## Key Differences from Streamlit GUI

| Aspect | Streamlit GUI (`quacking gui`) | NiceGUI GUI (`quacking gui-next`) |
|--------|---------------------------|-------------------------------|
| Updates | Polling with configurable interval | WebSocket push (instant) |
| Client | Synchronous `QuackingDaemonClient` | Async `AsyncQuackingDaemonClient` |
| UI Updates | Full page rerender | `@ui.refreshable` partial updates |
| File Picker | Text input | Native OS dialog (AppleScript/zenity) |
| Framework | Streamlit | NiceGUI (FastAPI + Starlette) |

## Related Documentation

- [NiceGUI GUI Documentation](../../docs/Quacking_GUI_NiceGUI.md) - Complete NiceGUI GUI documentation
- [GUI Design](../../docs/Quacking_GUI_Design.md) - Conceptual design and shared concepts
- [Streamlit GUI](../../docs/Quacking_GUI_Streamlit.md) - Legacy GUI implementation
- [WebSocket Protocol](../../docs/websocket_protocol.md) - Full daemon API specification

## Development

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

### Event Handling

The daemon pushes events over WebSocket. The `handle_daemon_event` function routes them:

- `step.complete` → refresh work tree
- `escalation.new` → refresh escalations + notify
- `approval.needed` → refresh approvals + notify
- `orchestration.started/complete/failed` → refresh status
