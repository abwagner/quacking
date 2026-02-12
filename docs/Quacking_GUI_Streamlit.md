# Streamlit GUI Documentation

**Status:** Legacy/Current Implementation
**Version:** 1.0
**Last Updated:** February 6, 2026

---

## Overview

The Streamlit GUI (`quacking gui`) is the initial implementation of the Quacking VDD dashboard. It provides a web-based interface for monitoring and controlling the orchestration process using [Streamlit](https://streamlit.io/).

**Related Documentation:**

- [GUI Design](./Quacking_GUI_Design.md) - Conceptual design and shared concepts
- [NiceGUI GUI](./Quacking_GUI_NiceGUI.md) - Next-generation GUI implementation

---

## Technology Stack

| Component | Technology | Rationale |
|-----------|-----------|-----------|
| Framework | Streamlit | Python-native, rapid development, built-in widgets |
| Real-time Updates | WebSocket (polling) | Connects to existing daemon via polling |
| State | Streamlit session_state | Built-in state management |
| Styling | Streamlit + Custom CSS | Quick theming |

**Advantages:**

- Single language (Python) - matches rest of codebase
- No build step required
- Easy deployment
- Built-in widgets for common UI patterns

**Limitations:**

- Polling-based updates (configurable interval, not instant)
- Full page rerenders on each update
- Less responsive than push-based updates

---

## Features

### Implemented Features

- **Dashboard** with phase indicator and progress
- **Conversational spec creation** with natural language input using `SpecWriterSkill`
- **Markdown/Mermaid rendering** for spec preview
- **Work tree view** with step details and status
- **Escalation management** (view, resolve)
- **Metrics display** (tokens, cost, per-agent breakdown)
- **History timeline** showing process events
- **Settings/configuration view** with project info and models
- **Control buttons** (start, pause, resume)
- **Auto-refresh** with configurable interval (2-30 seconds)
- **Connection status indicator**
- **Spec download and save functionality**
- **API key setup and management**
- **Archive page** for viewing archived projects
- **Project validation** when loading projects

### Feature Details

#### Conversational Spec Creation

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

#### Auto-Refresh

The GUI automatically refreshes to show real-time updates:

- **Toggle**: Enable/disable in sidebar
- **Interval**: Adjustable from 2-30 seconds
- **Default**: 5 seconds
- Stored in session state

#### API Key Management

- API key validation on startup
- API key setup page with validation
- Save to user or project location
- Settings page integration
- Masked key display

---

## Architecture

### File Structure

```
src/quacking/gui/
├── __init__.py      # Package exports, QuackingDaemonClient
├── app.py           # Main Streamlit application
├── client.py        # WebSocket client for daemon communication
└── README.md        # GUI documentation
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

- `render_dashboard()` - Main overview with phase/progress
- `render_conversational_spec_creator()` - Spec creation via conversation
- `render_work_tree()` - Step progress visualization
- `render_escalations()` - Human decision management
- `render_metrics()` - Resource tracking with per-agent breakdown
- `render_history()` - Event timeline
- `render_settings()` - Configuration display
- `render_archive()` - Archived projects view
- `render_api_key_setup()` - API key configuration

### Spec Writing Integration

```
src/quacking/skills/
└── spec_writing.py   # SpecWriterSkill for conversational spec generation
```

---

## Usage

### Launch Commands

```bash
# Start daemon first
quacking daemon

# Then start GUI
quacking gui

# Or run directly with Streamlit
streamlit run src/quacking/gui/app.py
```

### Command Options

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

### Dashboard Views

#### Dashboard (Home)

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

#### Work Tree

Visualizes the build process:

- **Step cards**: Each step with status icon and details
- **Status**: pending, in_progress, review, completed, failed
- **Commit hash**: Git commit for completed steps
- **Timing**: When steps started and completed

#### Escalations

Manage decisions requiring human input:

- **Question**: What needs to be decided
- **Context**: Background information
- **Options**: Available choices with descriptions
- **Resolution**: Select an option and provide rationale

#### Metrics

Track resource usage:

- **Total tokens**: Input and output tokens used
- **Estimated cost**: Based on Anthropic pricing
- **Per-agent breakdown**: Usage by Builder, Code Reviewer, Spec Reviewer, Spec Manager
  - Expandable sections per agent
  - Input/output tokens per agent
  - Cost per agent
  - Invocation count per agent

#### History

View the process timeline:

- **Event types**: plan_created, step_assigned, step_committed, etc.
- **Timestamps**: When events occurred
- **Step association**: Which step each event relates to

#### Settings

View current configuration:

- **Project info**: ID and name
- **Models**: Which Claude models are configured
- **CI/CD**: Hooks and runners configuration
- **Batching**: Review batching settings
- **API key management**: View and update API keys

---

## Deployment

### Option 1: PyInstaller (Desktop App)

```bash
# Install PyInstaller
pip install pyinstaller

# Create spec file for Streamlit app
# Note: Streamlit apps require special handling
pyinstaller --onefile --add-data "src/quacking/gui:quacking/gui" \
    --hidden-import streamlit \
    --name "QuackingGUI" \
    src/quacking/gui/app.py
```

### Option 2: Docker (Containerized)

```dockerfile
# Dockerfile.gui
FROM python:3.11-slim

WORKDIR /app
COPY . .

RUN pip install -e ".[gui]"

EXPOSE 8501 8765

CMD ["sh", "-c", "quacking daemon & quacking gui --no-browser"]
```

```bash
docker build -f Dockerfile.gui -t quacking-gui .
docker run -p 8501:8501 -p 8765:8765 quacking-gui
```

### Option 3: Electron Wrapper (Native Desktop)

For a native desktop experience, wrap the Streamlit server with Electron:

```javascript
// main.js (Electron)
const { app, BrowserWindow } = require('electron');
const { spawn } = require('child_process');

let streamlit;

app.on('ready', () => {
  // Start Streamlit server
  streamlit = spawn('quacking', ['gui', '--no-browser']);

  // Wait for server to start
  setTimeout(() => {
    const win = new BrowserWindow({ width: 1200, height: 800 });
    win.loadURL('http://localhost:8501');
  }, 3000);
});

app.on('quit', () => {
  if (streamlit) streamlit.kill();
});
```

### Option 4: Stlite (WebAssembly)

For browser-only deployment without a backend:

```bash
pip install stlite
stlite hello src/quacking/gui/app.py
```

Note: Stlite requires modifications to work without WebSocket (offline mode).

### Deployment Options Summary

| Method | Use Case | Pros | Cons |
|--------|----------|------|------|
| `quacking gui` | Local development | Simple, integrated | Requires terminal |
| Docker | Server deployment | Isolated, reproducible | Container overhead |
| Electron | Desktop app | Native feel, offline | Larger bundle |
| Streamlit Cloud | Public sharing | Free hosting | Limited customization |

---

## Limitations

### Polling Model

- Updates require polling the daemon at configurable intervals
- Not instant - depends on refresh interval (default 5 seconds)
- Can miss rapid state changes between polls
- Higher network overhead than push-based updates

### Full Page Rerenders

- Streamlit rerenders the entire page on each update
- Less efficient than partial updates
- Can cause UI flicker during refreshes

### Synchronous Client

- Uses synchronous WebSocket client
- Blocks during network operations
- Less efficient than async client

---

## Migration Notes

If you're moving from the Streamlit GUI to the NiceGUI GUI (`gui_next`):

### Key Differences

- **Update Model**: Streamlit uses polling; NiceGUI uses WebSocket push (instant)
- **Client**: Streamlit uses sync client; NiceGUI uses async client
- **UI Updates**: Streamlit rerenders full page; NiceGUI uses partial updates
- **File Picker**: Streamlit uses text input; NiceGUI uses native OS dialogs

### Feature Parity

The NiceGUI GUI is missing some Streamlit GUI features:

- Conversational spec creation (planned)
- Spec preview with Mermaid (planned)
- API key management (planned)
- Settings page (planned)
- Archive page (planned)

See [Quacking_GUI_NiceGUI.md](./Quacking_GUI_NiceGUI.md) for current feature status and roadmap.

---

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

---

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

---

## Related Documentation

- [GUI Design](./Quacking_GUI_Design.md) - Conceptual design and shared concepts
- [NiceGUI GUI](./Quacking_GUI_NiceGUI.md) - Next-generation GUI implementation
- [WebSocket Protocol](./websocket_protocol.md) - Full daemon API specification
- [Main README](../../README.md) - Project overview
