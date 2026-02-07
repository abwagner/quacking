# Feud GUI Next

A real-time dashboard for monitoring and controlling the Feud VDD orchestration process, built with [NiceGUI](https://nicegui.io/).

## Overview

The Feud GUI Next provides a real-time interface for:

- **Monitoring** build progress and step status with WebSocket push updates
- **Managing** projects — load existing, create new, resume recoverable
- **Reviewing** escalations that require human decisions
- **Approving** token budget requests with configurable thresholds
- **Tracking** token usage, costs, and build history
- **Controlling** orchestration (start, pause, resume)

Unlike the Streamlit-based GUI (`feud gui`), this version uses **WebSocket push updates** instead of polling, providing instant UI updates when the daemon state changes.

## Architecture

```
┌─────────────────┐         WebSocket          ┌─────────────────┐
│  Feud GUI Next  │ ◄─────────────────────────► │  Feud Daemon    │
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
pip install feud[gui-next]
```

## Quick Start

### 1. Start the Daemon

```bash
feud daemon
```

### 2. Start the GUI

```bash
feud gui-next --port 8081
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

| Aspect | Streamlit GUI (`feud gui`) | NiceGUI GUI (`feud gui-next`) |
|--------|---------------------------|-------------------------------|
| Updates | Polling with configurable interval | WebSocket push (instant) |
| Client | Synchronous `FeudDaemonClient` | Async `AsyncFeudDaemonClient` |
| UI Updates | Full page rerender | `@ui.refreshable` partial updates |
| File Picker | Text input | Native OS dialog (AppleScript/zenity) |
| Framework | Streamlit | NiceGUI (FastAPI + Starlette) |

## Development

### Directory Structure

```
src/feud/gui_next/
├── __init__.py          # Package exports
├── main.py              # NiceGUI app, pages, panels, event handlers
├── client.py            # AsyncFeudDaemonClient (WebSocket)
├── state.py             # AppState dataclass (centralized state)
├── components/          # Reusable UI components (placeholder)
├── pages/               # Page components (placeholder)
├── utils/               # Utility functions (placeholder)
└── visualizations/      # DAG/graph renderers (placeholder)
```

### Adding a New Page

1. Define a page function in `main.py`:

   ```python
   @ui.page("/my-page")
   async def my_page():
       create_sidebar()
       with ui.column().classes("w-full p-4"):
           ui.label("My Page").classes("text-3xl font-bold mb-4")
   ```

2. Add a navigation button in `create_sidebar()`.

### Event Handling

The daemon pushes events over WebSocket. The `handle_daemon_event` function routes them:

- `step.complete` → refresh work tree
- `escalation.new` → refresh escalations + notify
- `approval.needed` → refresh approvals + notify
- `orchestration.started/complete/failed` → refresh status
