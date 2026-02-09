# VDD GUI Design

**Parent Document:** [Quacking_TDD.md](./Quacking_TDD.md)
**Version:** 0.6
**Last Updated:** January 18, 2026

---

## 1. Overview

The VDD GUI provides visibility into the build process, document flow, and resource usage. It serves both as an operational dashboard and a data collection tool for framework refinement.

```mermaid
flowchart TB
    subgraph GUI["VDD Control Interface"]
        subgraph WorkTree["Work Tree Panel"]
            DocFlow["Document Flow View"]
            StepMetrics["Per-Step Metrics"]
            GitView["Git Branch View"]
        end

        subgraph InputPane["Input/Control Pane"]
            ModeSwitch["Mode Selector"]
            PlanMode["Planning Mode"]
            BuildMode["Building Mode"]
            HumanInput["Human Intervention"]
        end

        subgraph AgentTracker["Agent Activity Panel"]
            ActiveAgents["Active Agents"]
            TokenUsage["Token Usage"]
            CostTracker["Cost Summary"]
        end
    end

    WorkTree --> InputPane
    InputPane --> AgentTracker
```

---

## 2. Work Tree Panel

The Work Tree visualizes documents flowing through the VDD pipeline, with per-step metrics critical for tool refinement.

### 2.1 Document Flow View

```mermaid
flowchart TB
    subgraph WorkTree["Work Tree"]
        Canon["Canonical Spec (v1.0)"]

        subgraph Planning["Planning Phase"]
            Planner["Planning Agent"]
            BuilderSpecInit["Builder Spec (derived)"]
            Plan["Build Plan (12 steps)"]
        end

        Canon --> Planner
        Planner --> BuilderSpecInit
        Planner --> Plan

        subgraph Step001["Step 001: User Model Reviewed"]
            S1_In["IN: Builder Spec v1.0<br/>Feedback: none"]
            S1_Out["OUT: Commit abc123<br/>Spec Changes: 2/2 approved"]
            S1_Metrics["METRICS: 2,340 tokens | $0.04 | 94% cov"]
        end

        subgraph Step002["Step 002: Password Hashing In Review"]
            S2_In["IN: Builder Spec v1.1<br/>Feedback: from step 001"]
            S2_Out["OUT: Commit def456"]
            S2_Metrics["METRICS: 1,890 tokens | $0.03 | 91% cov"]
        end

        subgraph Step003["Step 003: JWT Generation Building"]
            S3_In["IN: Builder Spec v1.1<br/>Feedback: pending"]
            S3_Metrics["METRICS: 1,200 tokens (in progress)"]
        end

        Plan --> Step001
        Step001 --> Step002
        Step002 --> Step003
    end
```

### 2.2 Per-Step Metrics Schema

See `pseudocode/metrics.py` for the `StepMetrics` dataclass definition.

Key metrics tracked per step:

- **Timing**: started_at, build_completed_at, review_completed_at, total_duration_seconds
- **Token usage**: Per-agent input/output tokens (Builder, Spec Reviewer, Code Reviewer, Spec Manager)
- **Cost**: builder_cost, reviewer_cost, total_cost
- **Quality indicators**: ci_pass_first_attempt, findings_count, blocking_findings_count, spec_changes_proposed/approved/rejected
- **Code metrics**: lines_added, lines_modified, test_coverage_percent, tests_written/passed/failed
- **Batch info**: was_batched, batch_id, batch_size

### 2.3 Git-Based Tracking

VDD can leverage git branches to track document versions and metrics, enabling version control of the entire process state.

**Branch Strategy:**

```
main
├── vdd/project-{id}/canonical          # Canonical spec versions
├── vdd/project-{id}/builder-spec       # Builder spec evolution
├── vdd/project-{id}/metrics            # JSON metrics per step
└── vdd/project-{id}/history            # Process history snapshots
```

See `pseudocode/metrics.py` for the `GitMetricsStore` implementation.

---

## 3. Input/Control Pane

The Input Pane manages mode switching and human intervention points.

### 3.1 Mode Selector

```mermaid
flowchart TB
    subgraph ModeSelector["Mode Selector"]
        direction LR
        Planning["Planning"]
        Building["Building"]
        Paused["Paused"]
    end

    subgraph PlanningMode["Planning Mode"]
        SpecUpload["Upload Canonical Spec<br/>(.md file or paste)"]
        Context["Project Context<br/>Language | Framework | Codebase"]
        GeneratePlan["[Generate Build Plan]"]

        SpecUpload --> Context --> GeneratePlan
    end

    subgraph BuildingMode["Building Mode"]
        CurrentStep["Current Step Display<br/>step-003 (JWT Generation)"]
        BuilderStatus["Builder Status<br/>Working (1,200 tokens)"]

        subgraph EscalationQueue["Escalation Queue"]
            Esc1["1. Spec Change Request<br/>[Approve] [Reject] [Modify]"]
            Esc2["2. Finding Dispute<br/>[Side with Builder] [Side with Reviewer]"]
        end

        Controls["[Pause] [Skip to Step] [Abort]"]

        CurrentStep --> BuilderStatus
        BuilderStatus --> EscalationQueue
        EscalationQueue --> Controls
    end

    Planning --> PlanningMode
    Building --> BuildingMode
```

### 3.2 Conversational Spec Creation

The GUI supports creating specifications through natural language conversation:

```mermaid
flowchart TB
    subgraph ConversationPanel["Conversation Panel"]
        UserInput["User describes project"]
        AssistantResponse["AI asks clarifying questions"]
        Iteration["Iterative refinement"]
    end

    subgraph SpecPreview["Spec Preview Panel"]
        Rendered["Rendered Markdown"]
        MermaidDiagrams["Mermaid Diagrams"]
        RawMarkdown["Raw Markdown Tab"]
    end

    subgraph Actions["Actions"]
        Generate["Generate Spec"]
        Save["Save Spec"]
        Approve["Approve & Start"]
    end

    UserInput --> AssistantResponse --> Iteration
    Iteration --> Generate --> SpecPreview
    SpecPreview --> Save
    SpecPreview --> Approve
```

**Conversation Flow:**

1. User enters project name to start session
2. User describes project requirements in natural language
3. AI processes input and asks clarifying questions
4. User provides additional details (features, constraints, edge cases)
5. User clicks "Generate Spec" to create structured specification
6. Preview panel shows rendered markdown with mermaid diagrams
7. User can iterate or approve to start VDD build

**Quick Prompts:**

- Pre-defined prompts help users add common requirements
- Examples: rate limiting, authentication, database components, error handling

### 3.3 Planning Mode Detail (Legacy)

For users with existing specifications:

```mermaid
flowchart LR
    subgraph Inputs["Planning Inputs"]
        Spec["Canonical Spec"]
        Lang["Language: Python"]
        Framework["Framework: FastAPI"]
        Existing["Existing Code: None"]
    end

    subgraph Process["Planning Process"]
        Agent["Planning Agent"]
    end

    subgraph Outputs["Planning Outputs"]
        Plan["Build Plan<br/>(12 steps)"]
        BuilderSpec["Builder Spec<br/>(derived)"]
        CI["CI/CD Config"]
    end

    Inputs --> Agent --> Outputs
```

### 3.3 Building Mode Detail

```mermaid
flowchart TB
    subgraph StatusBar["Status Bar"]
        Step["Step: 3/12"]
        Progress["Progress: 25%"]
        Time["Elapsed: 1h 23m"]
    end

    subgraph EscalationPanel["Escalation Panel"]
        direction TB

        subgraph SpecEsc["Spec Change Escalation"]
            SpecItem["Add rate limiting to endpoint"]
            SpecRec["Recommendation: APPROVE"]
            SpecActions["[Approve] [Reject] [Modify]"]
        end

        subgraph FindingEsc["Finding Dispute"]
            FindItem["Error message reveals user exists"]
            BuilderClaim["Builder: Intentional for UX"]
            AdvClaim["Reviewer: Security violation"]
            FindActions["[Builder] [Reviewer] [Discuss]"]
        end
    end

    subgraph ControlBar["Control Bar"]
        Pause["Pause"]
        Skip["Skip to..."]
        Abort["Abort"]
    end

    StatusBar --> EscalationPanel --> ControlBar
```

---

## 4. Agent Activity Panel

Real-time visibility into agent activity and resource consumption.

```mermaid
flowchart TB
    subgraph ActivityPanel["Agent Activity Panel Live"]
        subgraph ActiveAgents["Active Agents"]
            Builder["Builder Agent<br/>Step 003: JWT module<br/>45s elapsed<br/>1,200 in / 340 out tokens"]
            CodeAdv["Code Reviewer [Batch #7]<br/>Reviewing steps 001, 002<br/>120s elapsed<br/>8,400 in / 1,200 out tokens"]
            SpecMgr["Spec Manager<br/>Idle (waiting)"]
        end

        subgraph SessionTotals["Session Totals"]
            subgraph TokensUsed["Tokens Used"]
                BuilderTokens["Builder: 57,570"]
                AdvTokens["Reviewer: 41,000"]
                MgrTokens["Spec Mgr: 7,300"]
                TotalTokens["TOTAL: 105,870"]
            end

            subgraph Costs["Estimated Cost"]
                BuilderCost["Builder: $0.86"]
                AdvCost["Reviewer: $0.62"]
                MgrCost["Spec Mgr: $0.02"]
                TotalCost["TOTAL: $1.50"]
            end

            subgraph Efficiency["Efficiency Metrics"]
                Progress["Steps: 2/12 (16.7%)"]
                AvgTokens["Avg Tokens/Step: 52,935"]
                AvgCost["Avg Cost/Step: $0.75"]
                Savings["Batching Savings: ~35%"]
            end
        end
    end
```

### 4.1 Agent Status States

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Working: task_assigned
    Working --> Waiting: api_call_pending
    Waiting --> Working: response_received
    Working --> Complete: task_finished
    Complete --> Idle: next_task
    Working --> Error: failure
    Error --> Idle: retry_or_skip
```

---

## 5. Technology Stack

### 5.1 Initial Implementation (Streamlit)

The first implementation uses Streamlit for rapid development:

| Component | Technology | Rationale |
|-----------|-----------|-----------|
| Framework | Streamlit | Python-native, rapid development, built-in widgets |
| Real-time Updates | WebSocket (polling) | Connects to existing daemon |
| State | Streamlit session_state | Built-in state management |
| Styling | Streamlit + Custom CSS | Quick theming |

**Advantages:**

- Single language (Python) - matches rest of codebase
- No build step required
- Easy deployment
- Built-in widgets for common UI patterns

**Launch:** `quacking gui` or `streamlit run src/quacking/gui/app.py`

### 5.2 Future Implementation (React)

For a more sophisticated UI, consider React:

| Component | Recommended Technology | Rationale |
|-----------|----------------------|-----------|
| Framework | React + TypeScript | Rich component ecosystem, type safety |
| State Management | Zustand or Redux | Handle complex agent state |
| Real-time Updates | WebSocket | Live agent activity feed |
| Visualization | D3.js or React Flow | Work tree, DAG visualization |
| Git Integration | isomorphic-git | Browser-based git operations |
| Styling | Tailwind CSS | Rapid UI development |
| Backend | FastAPI (Python) | Matches orchestrator language |

---

## 6. Orchestrator API Interface

The GUI communicates with the orchestrator through the following interface:

### 6.1 WebSocket Events (Real-time)

| Event | Direction | Payload |
|-------|-----------|---------|
| `agent.status` | Server -> Client | Agent ID, status, current task, tokens |
| `step.progress` | Server -> Client | Step ID, phase, metrics |
| `escalation.new` | Server -> Client | Escalation details, options |
| `metrics.update` | Server -> Client | Updated session metrics |

### 6.2 REST Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/projects` | GET | List all projects |
| `/api/projects/{id}` | GET | Get project details |
| `/api/projects/{id}/start` | POST | Start build process |
| `/api/projects/{id}/pause` | POST | Pause build process |
| `/api/projects/{id}/escalations` | GET | Get pending escalations |
| `/api/projects/{id}/escalations/{eid}` | POST | Resolve escalation |
| `/api/projects/{id}/metrics` | GET | Get project metrics |
| `/api/projects/{id}/history` | GET | Get process history DAG |

### 6.3 Data Models

See `pseudocode/metrics.py` for:

- `StepMetrics` - Per-step metrics
- `ProjectMetrics` - Aggregate project metrics
- `AgentMetrics` - Per-agent tracking

See `pseudocode/history_manager.py` for:

- `HistoryNode` - Process history DAG nodes
- `NodeType` - Event types in the history

---

## 7. Implementation Status

### 7.1 Current Implementation (Streamlit)

The initial GUI is implemented using Streamlit and provides:

**Features Implemented:**

- Dashboard with phase indicator and progress
- **Conversational spec creation** with natural language input
- **Markdown/Mermaid rendering** for spec preview
- Work tree view with step details
- Escalation management (view, resolve)
- Metrics display (tokens, cost, per-agent)
- History timeline
- Settings/configuration view
- Control buttons (start, pause, resume)
- Auto-refresh with configurable interval
- Connection status indicator
- Spec download and save functionality

**File Structure:**

```
src/quacking/gui/
├── __init__.py      # Package exports
├── app.py           # Main Streamlit application
├── client.py        # WebSocket client for daemon
└── README.md        # GUI documentation
```

**Spec Writing Integration:**

```
src/quacking/skills/
└── spec_writing.py   # SpecWriterSkill for conversational spec generation
```

**Launch Commands:**

```bash
# Start daemon first
quacking daemon

# Then start GUI
quacking gui

# Or run directly with Streamlit
streamlit run src/quacking/gui/app.py
```

### 7.2 API Implementation Notes

The current implementation uses **WebSocket-only** communication (no REST):

- All daemon communication goes through `ws://localhost:8765`
- Request/response pattern with `action` field
- See `docs/websocket_protocol.md` for full protocol specification

### 7.3 Future Enhancements

Planned improvements for subsequent versions:

1. **Real-time Push Updates**: Replace polling with WebSocket event subscriptions
2. **Interactive Work Tree**: D3.js-based DAG visualization
3. **Code Diff Viewer**: Show changes for each step
4. **Spec Editor**: Inline canonical/builder spec editing
5. **Export Reports**: PDF/HTML build reports
6. **Multi-project Support**: Dashboard for multiple concurrent projects
7. **Authentication**: Token-based auth for network deployments

### 7.4 Building a Standalone Application

The GUI can be packaged as a standalone desktop application using PyInstaller or similar tools:

**Option 1: PyInstaller (Desktop App)**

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

**Option 2: Docker (Containerized)**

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

**Option 3: Electron Wrapper (Native Desktop)**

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

**Option 4: Stlite (WebAssembly)**

For browser-only deployment without a backend:

```bash
pip install stlite
stlite hello src/quacking/gui/app.py
```

Note: Stlite requires modifications to work without WebSocket (offline mode).

### 7.5 Deployment Options

| Method | Use Case | Pros | Cons |
|--------|----------|------|------|
| `quacking gui` | Local development | Simple, integrated | Requires terminal |
| Docker | Server deployment | Isolated, reproducible | Container overhead |
| Electron | Desktop app | Native feel, offline | Larger bundle |
| Streamlit Cloud | Public sharing | Free hosting | Limited customization |

---

## 8. NiceGUI Implementation (`gui_next`)

A next-generation GUI built with [NiceGUI](https://nicegui.io/), providing real-time push updates via WebSocket instead of polling.

### 8.1 Running

Both GUIs can run simultaneously against the same daemon:

```bash
quacking daemon                    # WebSocket API on port 8765
quacking gui                       # Streamlit GUI on port 8501
quacking gui-next --port 8081      # NiceGUI GUI on port 8081
```

### 8.2 Architecture

- **`src/quacking/gui_next/client.py`** -- `AsyncQuackingDaemonClient` using `websockets.asyncio`
- **`src/quacking/gui_next/state.py`** -- Centralized `AppState` dataclass
- **`src/quacking/gui_next/main.py`** -- NiceGUI app with pages, panels, and event handlers

### 8.3 Key Differences from Streamlit

| Aspect | Streamlit (`gui`) | NiceGUI (`gui_next`) |
|--------|-------------------|----------------------|
| Update model | Polling (configurable interval) | WebSocket push (instant) |
| Client | Sync `QuackingDaemonClient` | Async `AsyncQuackingDaemonClient` |
| UI updates | Full page rerender | `@ui.refreshable` partial updates |
| Event handling | Poll-based queue drain | Push-based `on_event()` handlers |
| Framework | Streamlit | NiceGUI (FastAPI + Starlette) |

### 8.4 Event Handling

The daemon pushes events to the GUI over the same WebSocket used for requests:

```
Daemon -> {"type": "event", "event": "step.complete", "data": {...}}
       -> {"type": "event", "event": "escalation.new", "data": {...}}
       -> {"type": "event", "event": "orchestration.complete"}
```

The `handle_daemon_event` function in `main.py` routes events to the appropriate panel refreshes and user notifications.

See `src/quacking/gui_next/README.md` for full documentation.
