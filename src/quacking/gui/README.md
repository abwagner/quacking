# Quacking GUI

A web-based dashboard for monitoring and controlling the Quacking VDD orchestration process.

## Overview

The Quacking GUI provides a real-time interface for:

- **Creating** specifications through conversational AI interaction
- **Previewing** specifications with rendered Mermaid diagrams
- **Monitoring** build progress and step status
- **Managing** escalations that require human decisions
- **Tracking** token usage and costs
- **Viewing** build history and process timeline
- **Controlling** the orchestration (start, pause, resume)

The GUI is built with [Streamlit](https://streamlit.io/) and connects to the Quacking daemon via WebSocket.

## Architecture

```
┌─────────────────┐         WebSocket          ┌─────────────────┐
│   Quacking GUI      │ ◄─────────────────────────► │  Quacking Daemon    │
│   (Streamlit)   │    ws://localhost:8765      │  (CLI backend)  │
│   Port 8501     │                             │  Port 8765      │
└─────────────────┘                             └─────────────────┘
        │                                               │
        │ HTTP                                          │
        ▼                                               ▼
   Browser UI                                    Orchestrator
```

## Installation

The GUI requires the `gui` extras:

```bash
# Using uv (recommended)
uv sync --extra gui

# Using pip
pip install quacking[gui]
```

## Quick Start

### 1. Start the Daemon

The GUI requires a running Quacking daemon to connect to:

```bash
# Terminal 1: Start the daemon
quacking daemon

# Output:
# Starting Quacking daemon on ws://localhost:8765
# Daemon running on ws://localhost:8765
```

### 2. Launch the GUI

```bash
# Terminal 2: Start the GUI
quacking gui

# Output:
# Starting Quacking GUI on http://localhost:8501
# Connecting to daemon at ws://localhost:8765
```

The GUI will open automatically in your browser at `http://localhost:8501`.

## Command Options

```bash
quacking gui [OPTIONS]

Options:
  -p, --port INTEGER       Port for Streamlit server [default: 8501]
  --daemon-url TEXT        Quacking daemon WebSocket URL [default: ws://localhost:8765]
  --browser / --no-browser Open browser automatically [default: browser]
  --help                   Show this message and exit.
```

### Examples

```bash
# Use custom port
quacking gui --port 9000

# Connect to remote daemon
quacking gui --daemon-url ws://192.168.1.100:8765

# Don't open browser automatically
quacking gui --no-browser
```

## Dashboard Views

### Dashboard (Home)

The main dashboard shows:

- **Phase indicator**: Current orchestration phase (idle, planning, building, reviewing, paused, complete, failed)
- **Progress**: Steps completed vs total
- **Current step**: What the builder is working on
- **Escalations count**: Pending human decisions
- **Control buttons**: Start, Pause, Resume, Refresh

When no project is active, the dashboard shows quick start options:

- Create new spec through conversation
- Load existing spec file
- Continue draft if one exists

### Create Spec

Interactive specification creation through conversation:

- **Conversation Panel**: Describe your project in natural language
- **AI Processing**: The system asks clarifying questions and processes input
- **Quick Prompts**: Pre-defined prompts for common requirements
- **Preview Panel**: Real-time specification preview with:
  - Rendered Markdown with Mermaid diagrams
  - Raw Markdown view
  - Progress indicators (requirements, components, constraints)
- **Actions**:
  - Generate Spec: Create structured specification from conversation
  - Save Spec: Save to `.quacking/specs/canonical.md`
  - Download: Download as `.md` file
  - Approve & Start: Save spec and begin VDD build

### Work Tree

Visualizes the build process:

- **Step cards**: Each step with status icon and details
- **Status**: pending, in_progress, review, completed, failed
- **Commit hash**: Git commit for completed steps
- **Timing**: When steps started and completed

### Escalations

Manage decisions requiring human input:

- **Question**: What needs to be decided
- **Context**: Background information
- **Options**: Available choices with descriptions
- **Resolution**: Select an option and provide rationale

### Metrics

Track resource usage:

- **Total tokens**: Input and output tokens used
- **Estimated cost**: Based on Anthropic pricing
- **Per-agent breakdown**: Usage by Builder, Code Reviewer, Spec Reviewer, Spec Manager

### History

View the process timeline:

- **Event types**: plan_created, step_assigned, step_committed, etc.
- **Timestamps**: When events occurred
- **Step association**: Which step each event relates to

### Settings

View current configuration:

- **Project info**: ID and name
- **Models**: Which Claude models are configured
- **CI/CD**: Hooks and runners configuration
- **Batching**: Review batching settings

## Auto-Refresh

The GUI automatically refreshes to show real-time updates:

- **Toggle**: Enable/disable in sidebar
- **Interval**: Adjustable from 1-30 seconds
- Default: 5 seconds

## Troubleshooting

### "Cannot connect to daemon"

Ensure the daemon is running:

```bash
quacking daemon
```

Check the daemon URL matches:

```bash
quacking gui --daemon-url ws://localhost:8765
```

### "Streamlit not installed"

Install GUI dependencies:

```bash
uv sync --extra gui
```

### GUI won't start

Check if port is already in use:

```bash
quacking gui --port 8502
```

### Browser doesn't open

Try opening manually or use:

```bash
quacking gui --no-browser
# Then open http://localhost:8501
```

## Development

### Running Locally

For development, you can run Streamlit directly:

```bash
cd src/quacking
streamlit run gui/app.py
```

### Project Structure

```
src/quacking/gui/
├── __init__.py      # Package init, exports QuackingDaemonClient
├── app.py           # Main Streamlit application
├── client.py        # WebSocket client for daemon communication
└── README.md        # This file
```

### Key Components

#### `QuackingDaemonClient` (client.py)

Synchronous WebSocket client for the daemon API:

```python
from quacking.gui import QuackingDaemonClient

client = QuackingDaemonClient("ws://localhost:8765")
status = client.get_status()
print(f"Phase: {status.phase}")

escalations = client.get_escalations()
for esc in escalations:
    print(f"{esc.id}: {esc.question}")

client.resolve_escalation("ESC-001", "opt-0", "Approved after review")
```

#### Views (app.py)

Each view is a separate function:

- `render_dashboard()` - Main overview
- `render_work_tree()` - Step progress
- `render_escalations()` - Human decisions
- `render_metrics()` - Resource tracking
- `render_history()` - Event timeline
- `render_settings()` - Configuration

## Future Enhancements

Planned features (see `docs/Quacking_GUI_Design.md`):

- **Real-time WebSocket events**: Push updates without polling
- **D3.js visualization**: Interactive work tree DAG
- **Spec editing**: Inline specification modifications
- **Diff viewer**: Code changes for each step
- **Export reports**: PDF/HTML build reports

## Related Documentation

- [Streamlit GUI Documentation](../../docs/Quacking_GUI_Streamlit.md) - Complete Streamlit GUI documentation
- [GUI Design](../../docs/Quacking_GUI_Design.md) - Conceptual design and shared concepts
- [NiceGUI GUI](../../docs/Quacking_GUI_NiceGUI.md) - Next-generation GUI implementation
- [WebSocket Protocol](../../docs/websocket_protocol.md) - Full daemon API specification
- [Main README](../../README.md) - Project overview
