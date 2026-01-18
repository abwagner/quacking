# VDD GUI Design

**Parent Document:** [Feud_TDD.md](./Feud_TDD.md)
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
        Canon["📋 Canonical Spec (v1.0)"]

        subgraph Planning["Planning Phase"]
            Planner["🗺️ Planning Agent"]
            BuilderSpecInit["📄 Builder Spec (derived)"]
            Plan["📊 Build Plan (12 steps)"]
        end

        Canon --> Planner
        Planner --> BuilderSpecInit
        Planner --> Plan

        subgraph Step001["Step 001: User Model ✅ Reviewed"]
            S1_In["IN: Builder Spec v1.0<br/>Feedback: none"]
            S1_Out["OUT: Commit abc123<br/>Spec Changes: 2/2 approved"]
            S1_Metrics["METRICS: 2,340 tokens | $0.04 | 94% cov"]
        end

        subgraph Step002["Step 002: Password Hashing 🔄 In Review"]
            S2_In["IN: Builder Spec v1.1<br/>Feedback: from step 001"]
            S2_Out["OUT: Commit def456"]
            S2_Metrics["METRICS: 1,890 tokens | $0.03 | 91% cov"]
        end

        subgraph Step003["Step 003: JWT Generation 🔨 Building"]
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
- **Token usage**: Per-agent input/output tokens (Builder, Spec Adversary, Code Adversary, Spec Manager)
- **Cost**: builder_cost, adversary_cost, total_cost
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
        Planning["📝 Planning"]
        Building["🔨 Building"]
        Paused["⏸️ Paused"]
    end

    subgraph PlanningMode["Planning Mode"]
        SpecUpload["Upload Canonical Spec<br/>(.md file or paste)"]
        Context["Project Context<br/>Language | Framework | Codebase"]
        GeneratePlan["[Generate Build Plan]"]

        SpecUpload --> Context --> GeneratePlan
    end

    subgraph BuildingMode["Building Mode"]
        CurrentStep["Current Step Display<br/>step-003 (JWT Generation)"]
        BuilderStatus["Builder Status<br/>🔨 Working (1,200 tokens)"]

        subgraph EscalationQueue["Escalation Queue"]
            Esc1["1. Spec Change Request<br/>[Approve] [Reject] [Modify]"]
            Esc2["2. Finding Dispute<br/>[Side with Builder] [Side with Adversary]"]
        end

        Controls["[Pause] [Skip to Step] [Abort]"]

        CurrentStep --> BuilderStatus
        BuilderStatus --> EscalationQueue
        EscalationQueue --> Controls
    end

    Planning --> PlanningMode
    Building --> BuildingMode
```

### 3.2 Planning Mode Detail

```mermaid
flowchart LR
    subgraph Inputs["Planning Inputs"]
        Spec["📋 Canonical Spec"]
        Lang["Language: Python"]
        Framework["Framework: FastAPI"]
        Existing["Existing Code: None"]
    end

    subgraph Process["Planning Process"]
        Agent["🗺️ Planning Agent"]
    end

    subgraph Outputs["Planning Outputs"]
        Plan["📊 Build Plan<br/>(12 steps)"]
        BuilderSpec["📄 Builder Spec<br/>(derived)"]
        CI["⚙️ CI/CD Config"]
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
            AdvClaim["Adversary: Security violation"]
            FindActions["[Builder] [Adversary] [Discuss]"]
        end
    end

    subgraph ControlBar["Control Bar"]
        Pause["⏸️ Pause"]
        Skip["⏭️ Skip to..."]
        Abort["🛑 Abort"]
    end

    StatusBar --> EscalationPanel --> ControlBar
```

---

## 4. Agent Activity Panel

Real-time visibility into agent activity and resource consumption.

```mermaid
flowchart TB
    subgraph ActivityPanel["Agent Activity Panel 🔴 Live"]
        subgraph ActiveAgents["Active Agents"]
            Builder["🔨 Builder Agent<br/>Step 003: JWT module<br/>45s elapsed<br/>1,200 in / 340 out tokens"]
            CodeAdv["⚔️ Code Adversary [Batch #7]<br/>Reviewing steps 001, 002<br/>120s elapsed<br/>8,400 in / 1,200 out tokens"]
            SpecMgr["📝 Spec Manager<br/>Idle (waiting)"]
        end

        subgraph SessionTotals["Session Totals"]
            subgraph TokensUsed["Tokens Used"]
                BuilderTokens["Builder: 57,570"]
                AdvTokens["Adversary: 41,000"]
                MgrTokens["Spec Mgr: 7,300"]
                TotalTokens["TOTAL: 105,870"]
            end

            subgraph Costs["Estimated Cost"]
                BuilderCost["Builder: $0.86"]
                AdvCost["Adversary: $0.62"]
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
| `agent.status` | Server → Client | Agent ID, status, current task, tokens |
| `step.progress` | Server → Client | Step ID, phase, metrics |
| `escalation.new` | Server → Client | Escalation details, options |
| `metrics.update` | Server → Client | Updated session metrics |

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
