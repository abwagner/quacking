# VDD GUI Design

**Parent Document:** [Quacking_TDD.md](./Quacking_TDD.md)
**Version:** 0.7
**Last Updated:** February 6, 2026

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

### 3.4 Building Mode Detail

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

## 5. Orchestrator API Interface

The GUI communicates with the orchestrator through a WebSocket interface. All communication is WebSocket-based; there is no REST API.

### 5.1 WebSocket Events (Real-time)

The daemon broadcasts events to all connected clients. Events follow this format:

```json
{
  "type": "event",
  "event": "<event_name>",
  "data": { ... },
  "timestamp": "ISO 8601 timestamp"
}
```

**Event Types:**

| Event | Description | Payload |
|-------|-------------|---------|
| `step.complete` | A build step has completed | `step_id`, `status`, `commit_hash`, `metrics` |
| `escalation.new` | A new escalation requires human decision | `escalation_id`, `question`, `context`, `options` |
| `approval.needed` | Token budget approval required | `request_id`, `tokens_requested`, `reason` |
| `orchestration.started` | Orchestration has begun | `project_id`, `phase` |
| `orchestration.complete` | Orchestration finished successfully | `status`, `steps_completed` |
| `orchestration.failed` | Orchestration failed | `error`, `phase` |
| `phase.changed` | Orchestration phase changed | `phase`, `previous_phase` |
| `rate_limit.hit` | API rate limit encountered | `retry_after`, `limit_type` |
| `connection.restored` | WebSocket connection restored after disconnect | (no payload) |

See `docs/websocket_protocol.md` for the complete protocol specification.

### 5.2 Communication Protocol

**WebSocket-Only Communication:**

- All daemon communication goes through `ws://localhost:8765` (default)
- Request/response pattern with `action` field
- Server broadcasts events to all connected clients
- No REST endpoints exist

**Request Format:**

```json
{
  "action": "status|start|pause|resume|progress|metrics|escalations|history|...",
  "request_id": "optional-client-id",
  ... // action-specific fields
}
```

**Response Format:**

```json
{
  "type": "ack|status|progress|metrics|error|...",
  "request_id": "echoed-from-request",
  ... // response-specific fields
}
```

See `docs/websocket_protocol.md` for full protocol specification including all actions and their request/response formats.

### 5.3 Data Models

**Metrics:**

See `pseudocode/metrics.py` for:

- `StepMetrics` - Per-step metrics (timing, tokens, cost, quality indicators)
- `ProjectMetrics` - Aggregate project metrics
- `AgentMetrics` - Per-agent tracking (Builder, Code Reviewer, Spec Reviewer, Spec Manager)

**History:**

See `pseudocode/history_manager.py` for:

- `HistoryNode` - Process history DAG nodes
- `NodeType` - Event types in the history (plan_created, step_assigned, step_committed, step_reviewed, spec_eval, code_eval, spec_update, feedback_gen, human_decision, context_reset)

**Escalations:**

- `Escalation` - Human decision points with question, context, and options
- Escalation types: spec_change_request, finding_dispute, approval_request

**Approvals:**

- `ApprovalRequest` - Token budget approval requests with thresholds and modes
- Approval modes: auto, prompt, manual

---

## 6. GUI Implementations

Quacking provides two GUI implementations:

### 6.1 Streamlit GUI (`gui`)

**Status:** Legacy/Current Implementation

The Streamlit GUI is the initial implementation, using polling for updates.

**Documentation:** See [Quacking_GUI_Streamlit.md](./Quacking_GUI_Streamlit.md) for complete documentation.

**Key Characteristics:**

- Framework: Streamlit
- Update Model: Polling (configurable interval)
- Client: Synchronous `QuackingDaemonClient`
- UI Updates: Full page rerender

### 6.2 NiceGUI GUI (`gui_next`)

**Status:** Primary/Future Implementation

The NiceGUI GUI is the next-generation implementation, using WebSocket push updates for real-time responsiveness.

**Documentation:** See [Quacking_GUI_NiceGUI.md](./Quacking_GUI_NiceGUI.md) for complete documentation.

**Key Characteristics:**

- Framework: NiceGUI (FastAPI + Starlette)
- Update Model: WebSocket push (instant updates)
- Client: Async `AsyncQuackingDaemonClient`
- UI Updates: `@ui.refreshable` partial updates

---

## Related Documentation

- [Quacking_GUI_Streamlit.md](./Quacking_GUI_Streamlit.md) - Streamlit GUI implementation details
- [Quacking_GUI_NiceGUI.md](./Quacking_GUI_NiceGUI.md) - NiceGUI GUI implementation details
- [websocket_protocol.md](./websocket_protocol.md) - Complete WebSocket API specification
- [Quacking_TDD.md](./Quacking_TDD.md) - Technical Design Document
