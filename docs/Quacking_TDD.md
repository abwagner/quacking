# Quacking Verification-Driven Development (VDD) Framework

## Technical Design Document

**Version:** 0.11 (Draft)
**Status:** In Progress
**Last Updated:** January 19, 2026

---

## 1. Executive Summary

Verification-Driven Development (VDD) is a high-integrity software engineering framework designed to eliminate "code slop" and logic gaps through a generative review loop. Unlike traditional development cycles that rely on passive code reviews, VDD utilizes a specialized multi-model orchestration where a Builder AI and a Review AI are placed in a high-friction feedback loop, mediated by a human developer and a granular tracking system.

VDD is used here as defined in <https://gist.github.com/dollspace-gay/45c95ebfb5a3a3bae84d8bebd662cc25>

### Related Documents & Extracted Files

| Document/Directory | Description |
|-------------------|-------------|
| **[Quacking_GUI_Design.md](../Quacking_GUI_Design.md)** | GUI design, panels, and orchestrator API interface |
| **[Quacking_Benchmark_Specification.md](../Quacking_Benchmark_Specification.md)** | TaskFlow benchmark project specification |
| **[Quacking_GitHub_Projects_Integration.md](../Quacking_GitHub_Projects_Integration.md)** | Optional GitHub Projects integration for team collaboration |
| **`../prompts/`** | Agent system prompts (Planning, Builder, Reviewers, Spec Manager) |
| **`../schemas/`** | JSON schemas, SQL schema, KPI definitions, tracking dataclasses |
| **`./pseudocode/`** | Python implementation sketches (orchestrator, scheduler, GitHub sync, benchmark) |

---

## 2. System Architecture

### 2.1 High-Level Overview

```mermaid
flowchart TB
    subgraph Control["Control Layer"]
        Human["👤 Human Developer<br/>(Mediator & Arbiter)"]
    end

    subgraph Planning["Planning Phase"]
        Planner["🗺️ Planning Agent"]
    end

    subgraph Repositories["Repository Layer"]
        subgraph ProjectRepo["Project Repository<br/>(Builder Access)"]
            BuilderSpec[("📄 Builder Spec")]
            Code[("💻 Source Code")]
        end
        subgraph OrchestratorRepo["Orchestrator Repository<br/>(No Builder Access)"]
            CanonSpec[("📋 Canonical Spec")]
            Tracker[("📊 Project Tracker")]
            History[("📜 Process History")]
            OrcState[("⚙️ Orchestrator State")]
        end
    end

    subgraph Orchestration["Orchestration Layer"]
        Orch["🎛️ Orchestrator"]
        SpecMgr["📝 Specification Manager"]
        Scheduler["📅 Work Scheduler"]
    end

    subgraph Agents["Agent Layer"]
        Builder["🔨 Builder Agent<br/>(Long-lived)"]
        subgraph AdvPool["⚔️ Review Agent Pool (Ephemeral)"]
            SpecAdv["Spec Reviewer"]
            CodeAdv["Code Reviewer"]
        end
    end

    subgraph WorkQueues["Work Management"]
        BuildQ[["Build Queue"]]
        ReviewQ[["Review Queue"]]
    end

    Human -->|"maintains"| CanonSpec
    Human -->|"arbitrates"| Orch
    Human -->|"initial spec"| Planner

    Planner -->|"build plan"| Orch
    Planner -->|"derives"| BuilderSpec

    CanonSpec -->|"read-only"| AdvPool
    BuilderSpec -->|"read/write"| Builder
    BuilderSpec -->|"read"| SpecAdv

    Orch --> Scheduler
    Scheduler --> BuildQ
    Scheduler --> ReviewQ

    BuildQ --> Builder
    Builder -->|"commits"| Code
    Code -->|"triggers"| ReviewQ
    ReviewQ --> AdvPool

    AdvPool -->|"findings"| Tracker
    AdvPool -->|"spec changes"| SpecMgr
    SpecMgr -->|"approved changes"| BuilderSpec
    SpecMgr -->|"escalations"| Human
```

### 2.2 Repository Structure

VDD enforces strict separation between Builder-accessible and orchestrator-only resources through filesystem permissions and separate git repositories.

#### 2.2.1 Project Repository (Builder Access)

The Builder Agent has read/write access to this repository only.

```
/projects/{project-id}/
├── src/                    # Source code (Builder writes here)
├── tests/                  # Test files
├── docs/
│   └── builder-spec.md     # Builder Specification (mutable)
├── .quacking/
│   └── feedback.md         # Current feedback document
└── .git/                   # Git history for the project
```

**Access Control:**

- Builder Agent: read/write
- All other agents: read-only (via orchestrator)
- Human: read/write

#### 2.2.2 Orchestrator Repository (No Builder Access)

A separate repository storing all orchestrator state, canonical specifications, and process history. Can manage multiple projects.

```
/quacking-orchestrator/
├── projects/
│   └── {project-id}/
│       ├── canonical-spec.md       # Source of truth (Human + Reviewer only)
│       ├── build-plan.json         # From Planning Agent
│       ├── tracker/
│       │   ├── findings.db         # SQLite database
│       │   └── exports/            # Markdown exports
│       └── history/
│           ├── dag.json            # Process history graph
│           └── snapshots/          # Document snapshots per node
├── orchestrator-state/
│   ├── work-queue.json             # Current build/review queues
│   ├── agent-sessions.json         # Active agent tracking
│   └── scheduler-state.json        # Parallel execution state
└── .git/                           # Git history for orchestrator data
```

**Access Control:**

- Builder Agent: **NO ACCESS** (enforced via filesystem permissions)
- Review Agents: read-only
- Specification Manager: read/write to `projects/{id}/` only
- Orchestrator: full access
- Human: full access

### 2.3 Component Descriptions

#### 2.3.1 Planning Agent

A specialized agent that runs **before** the VDD build cycle begins. It understands the VDD framework and creates appropriately-sized build steps, including CI/CD infrastructure.

**Model:** Claude Opus

**Purpose:**

- Analyze the initial specification
- Decompose work into right-sized build steps
- Identify component dependencies and parallelization opportunities
- Create the initial Builder Specification (derived from Canonical)
- **Design CI/CD infrastructure (commit hooks, test runners, linters)**

**System Prompt:** See [`prompts/planning_agent.md`](./prompts/planning_agent.md)

**Output Schemas:** See [`schemas/build_plan.json`](./schemas/build_plan.json) and [`schemas/ci_infrastructure.json`](./schemas/ci_infrastructure.json)

The full system prompt is in [`prompts/planning_agent.md`](./prompts/planning_agent.md).

### 2.4 CI/CD Infrastructure Plan

**Schema:** See [`schemas/ci_infrastructure.json`](./schemas/ci_infrastructure.json)

The Planning Agent designs CI/CD infrastructure including:

- **Pre-commit hooks**: lint, type_check, format_check (blocking, <30s total)
- **Post-commit runners**: unit_tests, integration_tests, security_scan
- **Coverage requirements**: minimum_overall, minimum_new_code, fail_on_decrease

### 2.5 Builder Specification

The Builder Specification is derived from the Canonical Specification by the Planning Agent at project start.

#### 2.5.0 Derivation Algorithm

The Planning Agent transforms the Canonical Specification into the Builder Specification using the following rules:

**Step 1: Trap Removal**

- Remove all items marked with `### Trap` or `TRAP-XXX-X` identifiers
- Remove any parent sections that become empty after trap removal

**Step 2: Selective Edge Case Withholding**
Edge cases are withheld based on these criteria:

- **Withhold** edge cases that test for "gotchas" the Builder should discover through thorough implementation (e.g., Unicode normalization, timing attacks, race conditions)
- **Keep** edge cases that represent explicit business rules the Builder needs to implement correctly
- **Keep** edge cases involving security boundaries that must be documented
- **Withholding ratio**: Aim for ~20% of edge cases withheld (tunable per project)

**Step 3: Structure Transformation**
The Builder Spec is organized differently from the Canonical Spec:

```
Canonical Spec Structure:     Builder Spec Structure:
├── REQ-001                   ├── Component: Auth
│   ├── Acceptance Criteria   │   ├── Requirements (REQ-001, REQ-002)
│   ├── Edge Cases            │   │   ├── Acceptance Criteria
│   ├── Invariants            │   │   ├── Edge Cases (filtered)
│   └── Traps                 │   │   └── Invariants
├── REQ-002                   │   ├── Testing Requirements
...                           │   └── Related: [links to API, DB]
                              ├── Component: API
                              ...
```

**Step 4: Navigation Aid Generation**
Navigation aids are generated by:

1. Parsing requirement cross-references (e.g., "See REQ-003")
2. Identifying shared entities (User, Session, Token)
3. Detecting API contract dependencies
4. Creating bidirectional links in a `### Related Requirements` section per component

**Step 5: Testing Requirements Injection**
Add explicit testing requirements from the CI/CD infrastructure plan:

- Minimum coverage thresholds
- Required test categories (unit, integration, e2e)
- Security testing requirements

**Mid-Project Updates**
When the Canonical Spec is updated during a project:

1. Planning Agent re-runs derivation on changed sections only
2. Diff is computed between old and new Builder Spec
3. Spec Manager applies changes incrementally, preserving Builder's approved expansions
4. Builder receives notification via Feedback Document listing changed requirements

#### 2.5.1 Builder Agent (Long-lived)

The Builder Agent is a persistent agent that maintains context across the entire build process. It has access ONLY to the Project Repository.

**Model:** Claude Sonnet

**Characteristics:**

- Maintains conversational memory and project context
- Has read/write access to the Project Repository only
- Produces structured outputs (code + tests + proposed spec changes)
- Receives feedback via the Builder Specification updates and Feedback Document
- Responsible for expanding the specification where gaps are identified
- **Each build step concludes with a git commit**
- **Must write unit and integration tests for all code**

**System Prompt:** See [`prompts/builder_agent.md`](./prompts/builder_agent.md) for the full prompt including testing requirements, output format, git commit requirements, and constraints.

**Output Schema:** See [`schemas/builder_output.json`](./schemas/builder_output.json)

#### 2.5.2 Review Agent Pool (Ephemeral)

Each completed build step triggers review. These are short-lived, stateless agents optimized for critique rather than construction.

**Model:** Claude Opus

**Specification Reviewer**: Evaluates proposed spec changes from the Builder

- Compares proposed changes against Canonical Specification
- Determines if changes are valid expansions vs. contradictions
- Escalates subjective decisions to the Specification Manager

**Code Reviewer**: Evaluates implementation correctness

- Receives CI/CD results (test outcomes, coverage, security scans)
- Checks code against Canonical Specification requirements
- Generates additional review test cases beyond CI
- Identifies logic gaps, edge cases, and spec drift
- **Can process batched reviews for cost efficiency**

**Batch Processing Context Strategy:**

When processing multiple steps in a batch, the Code Reviewer uses the following context window strategy:

1. **Context Structure per Batch:**

   ```
   [System Prompt - ~2K tokens]
   [Canonical Spec - shared, ~5-15K tokens]
   [Per-Step Sections - keyed by step_id]
     ├── Step A: {code_diff, ci_results, builder_spec_section}
     ├── Step B: {code_diff, ci_results, builder_spec_section}
     └── Step C: ...
   [Output Instructions - ~500 tokens]
   ```

2. **Context Budget Allocation:**
   - Reserve 20K tokens for Canonical Spec (shared across batch)
   - Allocate remaining context equally per step
   - If a step exceeds its allocation, process it individually (bypass batching)

3. **Cross-Step Analysis:**
   - After individual step evaluation, perform cross-step checks:
     - API contract consistency between steps
     - Shared state mutation conflicts
     - Regression detection (Step B breaks Step A's functionality)
   - Cross-step findings are tagged with all affected step_ids

4. **Output Keying:**
   - All findings are keyed by `step_id` for distribution
   - Cross-step findings include `affected_steps: [step_id, ...]`

**Test Execution Environment:**

The Code Reviewer executes additional tests via the orchestrator's test sandbox:

1. **Execution Model:**
   - Reviewer generates test code as part of its output
   - Orchestrator receives test code and executes in isolated environment
   - Results are returned to Reviewer for analysis

2. **Sandbox Configuration:**
   - Tests run in the same environment as CI (matching Node/Python/etc. versions)
   - Network access: disabled (tests must be hermetic)
   - Filesystem: read-only access to project code, write to temp directory
   - Timeout: 30 seconds per test, 5 minutes total per step

3. **Test Result Capture:**
   - stdout/stderr captured and returned
   - Exit codes mapped to pass/fail
   - Stack traces parsed and included in findings

4. **API Flow:**

   ```
   Reviewer → Orchestrator: {test_code, target_files}
   Orchestrator → Sandbox: Execute tests
   Sandbox → Orchestrator: {exit_code, stdout, stderr, duration}
   Orchestrator → Reviewer: {results}
   ```

**Characteristics (both types):**

- Fresh instance per evaluation (no memory contamination)
- Terminates after producing findings
- Cannot see Builder's reasoning or conversation history
- Reviews commits from the Project Repository (read-only access)
- Receives CI/CD results as pre-computed context

**System Prompts:** See [`prompts/spec_reviewer.md`](./prompts/spec_reviewer.md) and [`prompts/code_reviewer.md`](./prompts/code_reviewer.md) for full prompts including evaluation criteria, output formats, batch processing, and constraints.

**Output Schema:** See [`schemas/reviewer_output.json`](./schemas/reviewer_output.json)

#### 2.5.3 Specification Manager

**Model:** Claude Opus

A dedicated agent responsible for managing updates to specifications and structuring feedback.

**Responsibilities:**

- Processes approved spec changes from the Specification Reviewer
- Structures and formats findings for the Builder's Feedback Document
- Maintains consistency between Canonical and Builder specifications
- Presents escalations to the Human Developer with context and recommendations

**System Prompt:** See [`prompts/spec_manager.md`](./prompts/spec_manager.md) for full prompt including specification synchronization, feedback document generation, escalation presentation, and output format.

**Output Schema:** See [`schemas/spec_manager_output.json`](./schemas/spec_manager_output.json)

#### 2.5.4 Human Developer (Mediator)

The human serves as the final arbiter and system overseer, not as a reviewer of every output.

**Responsibilities:**

- Writes and maintains the Canonical Specification (sole write access)
- Provides initial specification to the Planning Agent
- Resolves escalated decisions presented by the Specification Manager
- Approves deferrals of non-critical issues
- Monitors pattern emergence in the tracker
- Can override default retry limits
- Intervenes when the review loop stalls

#### 2.5.5 Orchestrator

Coordinates the flow between all agents, manages the process history graph, enforces access controls, and schedules parallel work.

**Key Responsibilities:**

- Maintain strict repository separation (Builder cannot access Orchestrator repo)
- Manage git commits as review boundaries
- Schedule work to maximize parallelism
- Track process history as a DAG

See Section 4 for detailed design.

#### 2.5.6 Project Tracker

Human-readable system for tracking findings, resolutions, and patterns. See Section 5 for implementation options.

### 2.6 Workflow Reference

The complete VDD pipeline proceeds through the following phases. Each phase produces data recorded in the history DAG and WAL for auditability and crash recovery.

#### Phase 0: Specification (Pre-Pipeline)

The canonical specification is the human-authored source of truth. It can be created through:

1. **Manual authoring** using the TDD format (Section 3.2.1)
2. **SpecWriterSkill** (`src/quacking/skills/spec_writing.py`) — LLM-assisted conversational spec creation with phases: INIT → CONVERSATION → GENERATING → REVIEW → FINALIZE
3. **Pre-written spec handoff** — pass an existing spec file directly

The spec is copied to `.quacking/specs/canonical.md` via `quacking init --spec <path>`.

#### Phase 1: Planning

Entry point: `orchestrator.run_project(canonical_spec)`

1. PlanningAgent creates build plan + builder spec + CI config
2. Build plan saved as JSON, builder spec saved, scheduler initialized
3. `PLAN_CREATED` recorded in history DAG
4. Planning metrics recorded to tracking DB

#### Phase 1.5: Plan Review (max 3 rounds → escalate)

1. CodeReviewer evaluates plan quality (scope, dependencies, granularity)
2. `PLAN_REVIEWED` recorded in history DAG
3. If "revise": planner revises, re-save plan, loop back to step 1
4. If "approve": proceed to Phase 2
5. If max 3 rounds exhausted: **escalate to human** with two document attachments:
   - **Document A:** Current build plan (JSON)
   - **Document B:** All reviewer feedback across rounds

#### Phase 2: Build Loop (per step)

1. Scheduler selects next eligible step (dependency-aware)
2. WAL: `begin_builder_step`
3. `STEP_ASSIGNED` recorded in history
4. Builder analyzes step → structured recommendation with explicit `needs_decomposition` flag
5. If `needs_decomposition`:
    - Orchestrator routes to PlanningAgent
    - PlanningAgent creates sub-tasks
    - `STEP_DECOMPOSED` recorded in history
6. Builder executes step (or per-subtask execution)
7. File changes applied to disk
8. GitManager creates commit
9. CIManager runs post-commit runners
10. `STEP_COMMITTED` recorded in history
11. WAL: `complete_builder_step`
12. Step queued for review

#### Phase 3: Review (per step, max 3 rounds → escalate)

1. WAL: `begin_review`
2. CodeReviewer evaluates → findings + verdict
3. `CODE_EVAL` recorded in history
4. If spec changes proposed: SpecReviewer evaluates → `SPEC_EVAL` recorded
5. SpecManager generates feedback document → `FEEDBACK_GEN` recorded
6. If verdict = "fail" with blocking findings AND round < 3:
    - Raw reviewer findings routed to builder
    - Builder rebuilds (addresses findings)
    - Re-commit, re-run CI
    - Loop back to step 2 (re-review)
7. If verdict = "fail" AND round ≥ 3: **escalate to human** with two document attachments:
    - **Document A:** Builder's latest code/commit
    - **Document B:** Reviewer's accumulated findings across all rounds
8. If verdict = "pass":
    - `STEP_REVIEWED` recorded
    - WAL: `complete_review`

#### Phase 4: Completion

1. All steps reviewed → `ProjectResult` returned
2. Full history DAG exportable via `export_dag()` / `export_for_visualization()`
3. Metrics report available via `metrics_tracker.format_report()`

#### Pipeline Flowchart

```mermaid
flowchart TB
    subgraph "Phase 0: Specification"
        S0[Human writes canonical spec]
        S0a[Manual Authoring]
        S0b[SpecWriterSkill]
        S0c[Pre-written Spec]
        S0 --> S0a & S0b & S0c
        S0a & S0b & S0c --> S0d[quacking init --spec]
    end

    subgraph "Phase 1: Planning"
        P1[PlanningAgent creates plan]
        P1a[Save build plan + builder spec]
        P1b[Record PLAN_CREATED]
        S0d --> P1 --> P1a --> P1b
    end

    subgraph "Phase 1.5: Plan Review"
        PR1[CodeReviewer evaluates plan]
        PR2{Verdict?}
        PR3[Planner revises plan]
        PR4{Round < 3?}
        PR5[ESCALATE to human]
        P1b --> PR1 --> PR2
        PR2 -- approve --> B1
        PR2 -- revise --> PR4
        PR4 -- yes --> PR3 --> PR1
        PR4 -- no --> PR5
        PR5 --> B1
    end

    subgraph "Phase 2: Build Loop"
        B1[Scheduler selects next step]
        B2[Builder analyzes step]
        B3{needs_decomposition?}
        B4[PlanningAgent creates sub-tasks]
        B5[Builder executes]
        B6[Commit + CI]
        B7[Queue for review]
        B1 --> B2 --> B3
        B3 -- yes --> B4 --> B5
        B3 -- no --> B5
        B5 --> B6 --> B7
    end

    subgraph "Phase 3: Review"
        R1[CodeReviewer evaluates]
        R2{Verdict?}
        R3{Round < 3?}
        R4[Builder addresses findings]
        R5[Re-commit + CI]
        R6[ESCALATE to human]
        R7[Step complete]
        B7 --> R1 --> R2
        R2 -- pass --> R7
        R2 -- fail --> R3
        R3 -- yes --> R4 --> R5 --> R1
        R3 -- no --> R6
        R7 --> B1
    end

    subgraph "Phase 4: Completion"
        C1[All steps reviewed]
        C2[ProjectResult + DAG export]
        R7 -. all done .-> C1 --> C2
    end

    style PR5 fill:#ffcccc
    style R6 fill:#ffcccc
    style C2 fill:#ccffcc
```

---

## 3. Dual Specification Architecture

### 3.1 Motivation

A single shared specification creates several problems:

- The Builder may over-anchor on specific phrasing, reducing creative problem-solving
- The Reviewer may miss spec violations if it's "reading along" with the Builder's interpretation
- Specification drift becomes harder to detect

VDD maintains **two versions** of the specification in **separate repositories** with different access patterns and mutability rules.

### 3.2 Specification Types

#### 3.2.1 Canonical Specification (Source of Truth)

**Location:** `/quacking-orchestrator/projects/{project-id}/canonical-spec.md`

**Access:** Human Developer (read/write), Review Agents (read-only), Specification Manager (read-only)

**Builder Access:** **NONE** (enforced via filesystem permissions—Builder cannot access the Orchestrator Repository)

**Mutability:** Only the Human Developer can modify. Changes require explicit approval and are logged.

**Contains:**

- Complete functional requirements with unique identifiers (e.g., REQ-001)
- Edge cases and boundary conditions
- Acceptance criteria with specific test cases
- Security and performance constraints
- Invariants that must never be violated
- "Trap" requirements designed to catch lazy implementation
- Exhaustive edge case enumeration

**Level of Detail:**

The Canonical Specification should be written at a level where:

- Each requirement is testable and unambiguous
- Edge cases are explicitly enumerated, not implied
- Acceptance criteria include concrete examples with expected outputs
- Constraints are quantified (e.g., "response time < 200ms" not "fast response")
- Error conditions specify exact behavior

**Format Example:**

```markdown
## REQ-001: User Authentication

### Description
The system shall authenticate users via email/password combination.

### Acceptance Criteria
- AC-001-1: Valid credentials return JWT token within 200ms
- AC-001-2: Invalid password returns 401 with message "Invalid credentials"
- AC-001-3: Non-existent email returns 401 with same message (no enumeration)

### Edge Cases
- EC-001-1: Empty password string → 400 Bad Request
- EC-001-2: Password > 128 chars → 400 Bad Request
- EC-001-3: Email without @ → 400 Bad Request
- EC-001-4: SQL injection attempt → sanitized, normal 401 flow

### Invariants
- INV-001-1: Password never logged, even at DEBUG level
- INV-001-2: Rate limit: 5 attempts per email per minute

### Trap (Builder should discover independently)
- TRAP-001-1: Unicode normalization in email comparison
```

#### 3.2.2 Builder Specification (Mutable Working Copy)

**Location:** `/projects/{project-id}/docs/builder-spec.md`

**Access:** Builder Agent (read/write), Specification Reviewer (read-only via orchestrator)

**Mutability:** Builder can propose changes; Specification Reviewer evaluates; approved changes are applied by Specification Manager.

**Initial State:** Derived from the Canonical Specification by the Planning Agent at project start. Contains everything EXCEPT trap requirements and selectively withheld edge cases.

**Contains:**

- All non-trap requirements from Canonical
- Builder's approved expansions and clarifications
- Running status tally of current step
- Navigation aids linking related requirements

**Builder's Write Access:**

The Builder can propose changes to fill gaps it discovers. These are carried through to the review phase and evaluated alongside the code review (not immediately upon commit):

```mermaid
flowchart LR
    Builder["🔨 Builder<br/>proposes change"]
    SpecAdv["⚔️ Spec Reviewer<br/>evaluates"]

    SpecAdv -->|"APPROVE"| SpecMgr["📝 Spec Manager<br/>applies to Builder Spec"]
    SpecAdv -->|"REJECT"| Feedback["📋 Feedback Doc<br/>(with reason)"]
    SpecAdv -->|"ESCALATE"| Human["👤 Human<br/>decides"]

    Human -->|"approve"| SpecMgr
    Human -->|"reject"| Feedback

    Builder --> SpecAdv
```

### 3.3 Specification Workflow

```mermaid
flowchart TB
    subgraph SpecPhase["SPECIFICATION PHASE (Pre-Build)"]
        Write["Human writes<br/>Canonical Spec"]
        Plan["Planning Agent<br/>analyzes"]
        Derive["Planning Agent<br/>derives Builder Spec"]

        Write --> Plan --> Derive
    end

    Derive --> Canon["📋 Canonical Spec<br/>(Orchestrator Repo)<br/>IMMUTABLE"]
    Derive --> BuilderSpec["📄 Builder Spec<br/>(Project Repo)<br/>MUTABLE"]

    subgraph BuildPhase["BUILD PHASE (Per Step)"]
        direction TB
        BuilderWork["Builder implements<br/>+ proposes changes<br/>+ commits"]
        AdvEval["Reviewers evaluate<br/>(review commit)"]
        Update["Spec Manager updates<br/>Builder Spec"]
        NextStep["Proceed to next step<br/>(no retry loop)"]

        BuilderWork --> AdvEval --> Update --> NextStep
    end

    Canon -->|"read-only<br/>(Builder CANNOT see)"| AdvEval
    BuilderSpec --> BuilderWork
    Update --> BuilderSpec
    NextStep -->|"next step"| BuilderWork
```

### 3.4 Feedback Document

**Location:** `/projects/{project-id}/.quacking/feedback.md`

A separate document used to pass specific, actionable feedback to the Builder without exposing review details or canonical secrets.

**Purpose:**

- Communicate test failures and their specifics
- Provide guidance on incorrect implementations
- Note required argument changes, signature fixes, etc.
- Indicate what corrections should be addressed in the NEXT step

**Key Design Decision:** Feedback does NOT trigger a retry of the same step. Instead, corrections are addressed as part of the next build step's context. This maintains forward progress and simplifies the workflow.

**What it contains:**

- Specific error messages and test outputs
- Location of issues (file:line, commit hash)
- Actionable guidance (without revealing canonical traps)
- Status of review and what to address next

**What it does NOT contain:**

- Raw reviewer findings
- Canonical specification details not in Builder Spec
- Reviewer reasoning or evaluation criteria

#### 3.4.1 Feedback Transformation Rules

The Spec Manager transforms reviewer findings into actionable feedback without revealing canonical secrets (traps, withheld edge cases). This is critical for maintaining the review dynamic.

**Transformation Categories:**

| Finding Type | Transformation Strategy | Example |
|-------------|------------------------|---------|
| **Trap Violation** | Describe observable behavior without naming the trap | "Password comparison exhibits timing variance based on input length" → "Consider whether your comparison approach could leak information through observable side effects" |
| **Withheld Edge Case** | Describe the symptom, suggest investigation area | "Unicode normalization missing" → "Email comparison may produce unexpected results with certain international characters. Review your string comparison approach." |
| **Spec Drift** | Quote Builder Spec, note deviation | Direct comparison is acceptable |
| **Logic Gap** | Describe the gap generically | "Missing null check" → "Consider what happens when this value is absent" |
| **Security Issue** | Describe vulnerability class without exploit details | "SQL injection possible" → "User input flows to database query without sanitization. Review input handling." |

**Transformation Examples:**

*Trap: TRAP-001-1 - Timing-safe comparison for password validation*

```
❌ Raw Finding (NOT sent to Builder):
"TRAP-001-1 violated: Password comparison uses standard string
equality which is vulnerable to timing attacks."

✅ Transformed Feedback (sent to Builder):
"Security Review: Your authentication implementation may have
observable timing characteristics. Consider whether an attacker
could infer information about valid credentials by measuring
response times. Research: constant-time comparison."
```

*Withheld Edge Case: EC-001-4 - SQL injection in email field*

```
❌ Raw Finding:
"EC-001-4: SQL injection attempt not handled. Canonical spec
requires sanitization."

✅ Transformed Feedback:
"The email validation logic should consider review input.
What happens if the email field contains unexpected characters
or SQL-like syntax? Ensure all user input is properly handled
before use."
```

**Guidance Principles:**

1. **Lead, don't tell**: Guide the Builder toward discovering the issue
2. **Describe symptoms**: Focus on observable behavior, not canonical requirements
3. **Suggest research areas**: Point to concepts (e.g., "timing attacks") without solutions
4. **Preserve challenge**: The Builder should still need to think and implement correctly
5. **Be specific enough**: Feedback must be actionable, not cryptic

**When Direct Feedback is Acceptable:**

- Spec drift from Builder Spec (Builder already has this info)
- CI/test failures (objective, observable)
- Formatting/style issues
- Missing tests for documented requirements

---

## 4. Custom Orchestrator Design

> **Implementation Reference:** See the `pseudocode/` directory for Python implementation sketches:
>
> - [`pseudocode/orchestrator.py`](./pseudocode/orchestrator.py) - Core orchestration loop
> - [`pseudocode/work_scheduler.py`](./pseudocode/work_scheduler.py) - Queue structures and scheduling
> - [`pseudocode/context_manager.py`](./pseudocode/context_manager.py) - Agent context isolation
> - [`pseudocode/history_manager.py`](./pseudocode/history_manager.py) - Process history DAG

### 4.1 Design Rationale

VDD requires a custom orchestrator rather than off-the-shelf frameworks (LangChain, CrewAI, AutoGen) for the following reasons:

1. **Repository Isolation**: VDD requires enforced filesystem separation between Builder and orchestrator data that frameworks cannot guarantee.

2. **Git-Centric Workflow**: Build steps are bounded by commits; review is triggered by commits. This is not a standard framework pattern.

3. **Parallel Scheduling**: The orchestrator must manage concurrent Builder work and Reviewer review to maximize throughput.

4. **Process History**: VDD requires a detailed DAG of all agent communications and document states for auditability.

### 4.2 Orchestrator Components

```mermaid
flowchart TB
    subgraph Orchestrator["🎛️ VDD Orchestrator"]
        SM["State Machine"]
        CTX["Context Manager"]
        HIST["History Manager"]
        SCHED["Work Scheduler"]
        GIT["Git Manager"]
        ESC["Escalation Handler"]
    end

    subgraph Interfaces["Agent Interfaces"]
        PI["Planning Interface"]
        BI["Builder Interface"]
        SAI["Spec Reviewer Interface"]
        CAI["Code Reviewer Interface"]
        SMI["Spec Manager Interface"]
    end

    subgraph Storage["Storage Layer (Orchestrator Repo)"]
        CanonStore[("Canonical Spec")]
        PlanStore[("Build Plan")]
        HistoryStore[("Process History")]
        TrackerStore[("Findings Tracker")]
        QueueStore[("Work Queues")]
    end

    subgraph ProjectStorage["Storage Layer (Project Repo)"]
        BuilderStore[("Builder Spec")]
        CodeStore[("Source Code")]
        FeedbackStore[("Feedback Doc")]
    end

    SM --> CTX
    SM --> SCHED
    SM --> ESC
    SM --> GIT

    CTX --> PI
    CTX --> BI
    CTX --> SAI
    CTX --> CAI
    CTX --> SMI

    SM --> HIST
    HIST --> HistoryStore

    SCHED --> QueueStore
    GIT --> CodeStore
```

### 4.3 Git-Centric Build Flow

Each build step is bounded by a git commit. This provides:

- Clear review boundaries
- Atomic rollback capability
- Audit trail independent of orchestrator
- Context isolation between steps

#### 4.3.1 Git Integration Strategy

The orchestrator interacts with git via subprocess calls to the `git` CLI. This approach:

- Requires no Python dependencies (GitPython, dulwich)
- Uses the same git the developer has configured
- Supports all git configurations (SSH keys, GPG signing, hooks)

**Core Git Operations:**

```python
class GitManager:
    def __init__(self, repo_path: Path):
        self.repo_path = repo_path

    def _run_git(self, *args: str, capture: bool = True) -> str:
        """Execute git command and return output"""
        result = subprocess.run(
            ["git", *args],
            cwd=self.repo_path,
            capture_output=capture,
            text=True,
            check=True
        )
        return result.stdout.strip()

    def get_current_commit(self) -> str:
        """Get HEAD commit hash"""
        return self._run_git("rev-parse", "HEAD")

    def checkout_commit(self, commit_hash: str) -> None:
        """Checkout specific commit for review"""
        self._run_git("checkout", commit_hash, "--detach")

    def get_diff(self, from_commit: str, to_commit: str) -> str:
        """Get diff between two commits"""
        return self._run_git("diff", from_commit, to_commit)

    def create_commit(self, message: str, files: List[str]) -> str:
        """Create commit on behalf of Builder"""
        for file in files:
            self._run_git("add", file)
        self._run_git("commit", "-m", message)
        return self.get_current_commit()

    def get_file_at_commit(self, commit_hash: str, file_path: str) -> str:
        """Get file contents at specific commit"""
        return self._run_git("show", f"{commit_hash}:{file_path}")
```

**Commit Creation Flow (Builder → Git):**

1. Builder produces code changes via Claude Code-style tool calls
2. Orchestrator writes files to project repository
3. Orchestrator creates commit with Builder's message
4. Commit triggers CI hooks (pre-commit validation)
5. On success, commit hash is recorded and queued for review

**Metrics Branch Management:**

Metrics are stored on a separate orphan branch to avoid polluting main history:

```python
class GitMetricsStore:
    METRICS_BRANCH = "quacking-metrics"

    def __init__(self, repo_path: Path):
        self.repo_path = repo_path
        self._ensure_metrics_branch()

    def _ensure_metrics_branch(self):
        """Create orphan metrics branch if it doesn't exist"""
        branches = self._run_git("branch", "--list", self.METRICS_BRANCH)
        if not branches:
            # Create orphan branch
            self._run_git("checkout", "--orphan", self.METRICS_BRANCH)
            self._run_git("reset", "--hard")
            self._run_git("commit", "--allow-empty", "-m", "Initialize metrics branch")
            self._run_git("checkout", "-")  # Return to previous branch

    def save_metrics(self, step_id: str, metrics: dict) -> str:
        """Save metrics to metrics branch without switching working directory"""
        # Use git worktree or direct object manipulation
        metrics_json = json.dumps(metrics, indent=2)
        blob_hash = self._run_git("hash-object", "-w", "--stdin",
                                   input=metrics_json)
        # Update tree on metrics branch
        # ... (tree manipulation)
        return commit_hash

    def get_metrics(self, step_id: str) -> Optional[dict]:
        """Retrieve metrics for a step"""
        try:
            content = self._run_git("show",
                f"{self.METRICS_BRANCH}:metrics/{step_id}.json")
            return json.loads(content)
        except subprocess.CalledProcessError:
            return None
```

**Hash Computation for Canonical Spec:**

```python
def hash_canonical_spec(spec_content: str) -> str:
    """Compute deterministic hash of canonical spec for integrity verification"""
    # Normalize whitespace for consistent hashing
    normalized = "\n".join(line.rstrip() for line in spec_content.splitlines())
    return hashlib.sha256(normalized.encode()).hexdigest()[:16]
```

```mermaid
sequenceDiagram
    autonumber
    participant O as Orchestrator
    participant G as Git (Project Repo)
    participant B as Builder Agent
    participant Q as Review Queue
    participant A as Reviewer Pool

    O->>B: Assign step N (from build queue)
    B->>B: Implement
    B->>G: Commit (step N complete)
    G->>O: Commit webhook/poll
    O->>Q: Queue commit for review

    par Builder continues
        O->>B: Assign step N+1 (if available)
        B->>B: Implement
    and Reviewer reviews
        Q->>A: Review step N commit
        A->>O: Findings
    end

    O->>O: Process findings for step N
    Note over O: Feedback goes into step N+1 context
```

### 4.4 Work Scheduler

The scheduler manages two queues to maximize parallelism while respecting dependencies. It also implements **batching** for reviewer reviews to minimize API costs.

#### 4.4.1 Queue Structure

**Full Implementation:** See [`pseudocode/work_queue.py`](./pseudocode/work_queue.py)

**Key Dataclasses:**

- `BuildQueueItem` - Items awaiting Builder processing (step_id, dependencies, status, ci_results)
- `ReviewQueueItem` - Items awaiting review (commit_hash, ci_results, findings, batch_id)
- `CIResults` - Results from commit hooks and test runners (lint, type_check, tests, coverage)
- `ReviewBatch` - Batch of steps to review together for cost efficiency

#### 4.4.2 CI/CD Integration

**Full Implementation:** See [`pseudocode/ci_manager.py`](./pseudocode/ci_manager.py)

The orchestrator monitors commit hooks and test runners, using their results to:

1. Gate entry to the review queue (CI must pass)
2. Provide context to the Code Reviewer
3. Track metrics in the Project Tracker

```mermaid
flowchart TB
    Commit["Builder Commits"]

    subgraph PreCommit["Pre-Commit Hooks (Blocking)"]
        Lint["Lint"]
        TypeCheck["Type Check"]
        Format["Format Check"]
    end

    subgraph PostCommit["Post-Commit Runners"]
        Unit["Unit Tests"]
        Integration["Integration Tests"]
        Security["Security Scan"]
        Coverage["Coverage Report"]
    end

    Commit --> PreCommit
    PreCommit -->|"All Pass"| PostCommit
    PreCommit -->|"Any Fail"| Reject["Commit Rejected<br/>Builder notified"]

    PostCommit --> Collect["Orchestrator Collects Results"]

    Collect -->|"Blocking Pass"| ReviewQueue["Add to Review Queue<br/>with CI Results"]
    Collect -->|"Blocking Fail"| Feedback["Generate Feedback<br/>Builder continues"]

    ReviewQueue --> Batch["Batching Decision"]
```

**Key Methods:**

- `run_pre_commit_hooks(commit_hash)` - Run blocking hooks; reject commit if any fail
- `run_post_commit_runners(commit_hash)` - Run tests and collect results
- `_check_coverage(results)` - Verify coverage meets requirements

#### 4.4.3 Batching Strategy

To minimize API costs, the orchestrator can batch multiple review items when possible.

**Default Batching Rules (Initial Implementation):**

The following conservative defaults are used until empirical testing determines optimal values:

```python
@dataclass
class BatchingConfig:
    # Core parameters
    max_batch_size: int = 3          # Conservative: start small
    batch_timeout_seconds: int = 300  # 5 minutes before forcing batch
    min_batch_for_savings: int = 2    # Need at least 2 items to batch

    # Bypass conditions
    critical_path_bypass: bool = True   # Don't batch if blocking dependencies
    high_complexity_bypass: bool = True # Don't batch steps with >500 LOC
    different_component_bypass: bool = False  # Can batch across components

    # Context limits
    max_batch_context_tokens: int = 150000  # Leave headroom in 200K context
```

**Batching Decision Logic:**

```python
def should_batch(self, item: ReviewQueueItem) -> bool:
    # Bypass conditions (never batch)
    if self.config.critical_path_bypass:
        if self._has_waiting_dependents(item.step_id):
            return False  # Process immediately to unblock

    if self.config.high_complexity_bypass:
        if self._estimate_complexity(item) > 500:  # LOC threshold
            return False  # Complex steps get individual attention

    # Check if batching would exceed context limits
    if self.current_batch:
        projected_tokens = self._estimate_batch_tokens(
            self.current_batch.step_ids + [item.step_id]
        )
        if projected_tokens > self.config.max_batch_context_tokens:
            return False  # Would overflow, process current batch first

    # Check if we have capacity
    if self.current_batch and len(self.current_batch.step_ids) >= self.config.max_batch_size:
        return False  # Batch full

    return True  # Add to batch

def _has_waiting_dependents(self, step_id: str) -> bool:
    """Check if other steps are blocked waiting for this review"""
    for item in self.build_queue:
        if item.status == "pending" and step_id in item.dependencies:
            return True
    return False
```

**Rationale for Defaults:**

- `max_batch_size=3`: Allows meaningful cost savings while limiting context complexity
- `batch_timeout=300s`: Balances latency vs. batching efficiency
- `critical_path_bypass=True`: Prioritizes unblocking the Builder over cost savings
- `high_complexity_bypass=True`: Ensures thorough review of complex code

**Batching Decision Flow:**

```mermaid
flowchart TB
    NewItem["New item in<br/>Review Queue"]

    NewItem --> CheckBatch{"Batch<br/>conditions<br/>met?"}

    CheckBatch -->|"Yes"| AddToBatch["Add to<br/>current batch"]
    CheckBatch -->|"No"| StartBatch["Start new batch<br/>or process immediately"]

    AddToBatch --> CheckReady{"Batch ready<br/>to process?"}

    CheckReady -->|"Yes"| ProcessBatch["Process batch<br/>with single Reviewer call"]
    CheckReady -->|"No"| Wait["Wait for more items<br/>or timeout"]

    Wait --> Timeout{"Timeout<br/>reached?"}
    Timeout -->|"Yes"| ProcessBatch
    Timeout -->|"No"| NewItem

    StartBatch --> IsCritical{"On critical<br/>path?"}
    IsCritical -->|"Yes"| ProcessImmediate["Process immediately<br/>(no batching)"]
    IsCritical -->|"No"| CreateBatch["Create new batch"]
```

> **Note:** Specific batching rules (batch size, timeout thresholds, bypass conditions) are determined through empirical testing. See **Section 10.4 (Batching Optimization)** for the tuning process and recommended configurations.

#### 4.4.4 Scheduling Algorithm

```mermaid
flowchart TB
    Start["Scheduler Tick"]

    Start --> CheckCI["Check CI Results"]

    CheckCI --> ProcessCI{"New CI<br/>results?"}
    ProcessCI -->|"Yes"| UpdateQueue["Update queue<br/>with CI status"]
    ProcessCI -->|"No"| CheckBuilder

    UpdateQueue --> CheckBuilder{"Builder<br/>idle?"}

    CheckBuilder -->|"Yes"| FindWork["Find next<br/>eligible step"]
    CheckBuilder -->|"No"| CheckBatch

    FindWork --> HasWork{"Eligible<br/>step?"}
    HasWork -->|"Yes"| AssignBuilder["Assign to Builder"]
    HasWork -->|"No"| CheckBatch

    AssignBuilder --> CheckBatch

    CheckBatch["Check Review Queue"]
    CheckBatch --> HasReview{"Items ready<br/>for review?"}

    HasReview -->|"Yes"| BatchDecision{"Should<br/>batch?"}
    HasReview -->|"No"| CheckTimeout

    BatchDecision -->|"Yes"| AddBatch["Add to batch"]
    BatchDecision -->|"No"| ProcessImmediate["Process immediately"]

    AddBatch --> BatchReady{"Batch<br/>ready?"}
    BatchReady -->|"Yes"| ProcessBatch["Process batch"]
    BatchReady -->|"No"| CheckTimeout

    ProcessImmediate --> CheckTimeout
    ProcessBatch --> CheckTimeout

    CheckTimeout["Check batch timeout"]
    CheckTimeout --> TimeoutReady{"Batch<br/>timed out?"}
    TimeoutReady -->|"Yes"| ProcessBatch
    TimeoutReady -->|"No"| End["Wait"]
```

**Eligibility Rules:**

A step is eligible for the Builder when:

1. All dependency steps have **successfully** completed review (passed without requiring further changes)
2. It is not already in progress or complete
3. Any corrections from previous steps have been incorporated into Builder Spec
4. CI results are available for dependencies (if relevant)

**Full Implementation:** See [`pseudocode/work_scheduler.py`](./pseudocode/work_scheduler.py) - `WorkScheduler` class

#### 4.4.5 Parallelization Example

```mermaid
gantt
    title VDD Build Timeline with Parallelism
    dateFormat X
    axisFormat %s

    section Builder
    Step 1 (Auth)     :b1, 0, 10
    Step 2 (Auth)     :b2, after r1, 10
    Step 4 (API)      :b4, after b1, 10
    Step 5 (API)      :b5, after r4, 10
    Step 3 (Auth)     :b3, after r2, 10

    section Reviewer
    Review Step 1     :r1, after b1, 5
    Review Step 4     :r4, after b4, 5
    Review Step 2     :r2, after b2, 5
    Review Step 5     :r5, after b5, 5
    Review Step 3     :r3, after b3, 5
```

In this example:

- Steps 1 and 4 are independent (different components)
- Builder works on Step 4 while Step 1 is being reviewed
- Step 2 waits for Step 1's review (same component, dependency)
- Total wall time is reduced vs. sequential execution

### 4.5 State Machine

```mermaid
stateDiagram-v2
    [*] --> Planning

    Planning --> PlanReview: plan complete
    PlanReview --> Planning: revisions needed
    PlanReview --> Scheduled: plan approved

    Scheduled --> BuilderWorking: step assigned

    BuilderWorking --> StepCommitted: commit received

    StepCommitted --> ReviewerReview: queued for review
    StepCommitted --> BuilderWorking: next eligible step (parallel)

    ReviewerReview --> SpecManagerProcess: code + spec changes reviewed

    SpecManagerProcess --> HumanEscalation: escalation needed

    HumanEscalation --> SpecManagerProcess: decision received

    SpecManagerProcess --> StepReviewed: feedback generated

    StepReviewed --> Scheduled: more steps remain
    StepReviewed --> Complete: all steps reviewed

    Complete --> [*]

    note right of PlanReview
        Code Reviewer (Opus) reviews
        the build plan. Max 3 revision
        rounds before proceeding.
    end note

    note right of BuilderWorking
        Builder continues working
        on next eligible step
        while review proceeds
    end note
```

### 4.6 Context Manager

The Context Manager enforces strict isolation rules and manages what each agent can access.

**Full Implementation:** See [`pseudocode/context_manager.py`](./pseudocode/context_manager.py)

#### 4.6.1 Isolation via Unix Filesystem Permissions

The `_verify_isolation()` method ensures the Builder Agent cannot access the Orchestrator Repository using Unix filesystem permissions. This approach provides sufficient isolation with minimal overhead for most deployments.

**Implementation:** See [`pseudocode/context_manager.py`](./pseudocode/context_manager.py) - `_verify_isolation()` method

### 4.7 History Manager

The History Manager maintains a directed acyclic graph (DAG) of the entire build process.

**Full Implementation:** See [`pseudocode/history_manager.py`](./pseudocode/history_manager.py)

**Node Types:**

| Type | Description | Stored Data |
|------|-------------|-------------|
| `plan_created` | Planning Agent completes | Build plan, derived specs |
| `plan_reviewed` | Plan review complete | Verdict, issues, revision count |
| `step_assigned` | Builder receives step | Step ID, timestamp |
| `step_committed` | Builder commits | Commit hash, proposed spec changes |
| `spec_eval` | Spec Reviewer evaluates | Decisions, citations, escalations |
| `code_eval` | Code Reviewer evaluates | Findings, test results, verdict |
| `spec_update` | Spec Manager applies changes | Before/after spec diff |
| `feedback_gen` | Feedback document created | Full feedback document |
| `human_decision` | Human resolves escalation | Decision, rationale |
| `step_reviewed` | Step fully processed | Final status, findings summary |

### 4.8 Core Orchestration Loop

**Full Implementation:** See [`pseudocode/orchestrator.py`](./pseudocode/orchestrator.py)

The `VDDOrchestrator` class coordinates all agents and manages the build process:

1. **Planning Phase:** Run Planning Agent to create build plan and derive Builder Spec
2. **Plan Review Phase:** Code Reviewer (Opus) reviews the plan for quality; may request up to 3 revision rounds before approving
3. **Build Loop:** Iterate until all steps are complete
   - Assign eligible steps to Builder
   - Poll for completed commits
   - Run review on committed steps (including any proposed spec changes)
   - Process findings and update specifications

### 4.9 Orchestrator Testing Requirements

The orchestrator and all supporting components require comprehensive testing.

#### 4.9.1 Unit Tests

| Component | Test Coverage | Key Test Cases |
|-----------|--------------|----------------|
| `WorkScheduler` | >95% | Eligibility rules, dependency resolution, queue management |
| `CIManager` | >90% | Hook execution, timeout handling, result parsing |
| `ContextManager` | >90% | Isolation verification, context assembly |
| `HistoryManager` | >90% | DAG operations, snapshot management |
| `ReviewerBatcher` | >95% | Batch formation, timeout, bypass logic |
| `GitMetricsStore` | >85% | Branch operations, metrics serialization |

#### 4.9.2 Integration Tests

| Test Scenario | Description |
|---------------|-------------|
| **Full Step Cycle** | Builder commit → CI → Review → Feedback |
| **Parallel Execution** | Multiple independent steps running concurrently |
| **Batch Processing** | Multiple reviews batched and processed together |
| **Escalation Flow** | Finding escalation → Human decision → Resume |
| **CI Failure Handling** | Pre-commit rejection, post-commit failure paths |
| **Repository Isolation** | Verify Builder cannot access orchestrator repo |

#### 4.9.3 Regression Tests

Maintain a regression suite that runs the benchmark project (TaskFlow) with known-good configurations to detect:

- Performance regressions (>10% token increase)
- Quality regressions (finding rate changes)
- Behavior changes in edge cases

**Example Test Structure:** See [`pseudocode/test_structure.py`](./pseudocode/test_structure.py)

### 4.10 Escalation Handler

The Escalation Handler manages human decision points that arise during the VDD cycle. It supports two pathways: file-based for CLI/headless operation and API-based for GUI integration.

#### 4.10.1 Escalation Types

The system operates as a state machine and remains in its current state until a human decision is made. There are no automatic timeouts—work can proceed through steps that do not require human input while escalations remain pending.

| Type | Trigger | Urgency |
|------|---------|---------|
| `spec_conflict` | Spec Reviewer detects Builder proposal conflicts with Canonical | High |
| `subjective_decision` | Ambiguous requirement interpretation | Medium |
| `security_concern` | Code Reviewer flags potential security issue | High |
| `scope_change` | Builder proposes significant spec expansion | Medium |
| `deadlock` | Builder and Reviewer in unresolvable disagreement | High |
| `resource_limit` | Token/cost budget approaching limit | Low |

#### 4.10.2 File-Based Escalation (CLI/Headless)

For non-GUI operation, escalations are written to a dedicated file that the human monitors.

**Location:** `/quacking-orchestrator/projects/{project-id}/escalations/pending.md`

**Format:**

```markdown
# Pending Escalations

## ESC-001 [HIGH] spec_conflict
**Created:** 2026-01-18T14:30:00Z
**Timeout:** 2026-01-18T18:30:00Z
**Step:** auth-002

### Context
The Builder proposes adding OAuth2 support, but the Canonical Spec
only mentions email/password authentication.

### Options
1. **APPROVE** - Allow OAuth2 addition to Builder Spec
2. **REJECT** - Reject; Builder must implement email/password only
3. **MODIFY** - Approve with modifications (specify below)
4. **DEFER** - Defer decision; continue with other work

### Your Decision
<!-- Edit this section to record your decision -->
DECISION:
RATIONALE:
MODIFICATIONS (if any):

---
```

**Resolution Flow:**

```mermaid
flowchart TB
    Create["Orchestrator creates<br/>escalation entry"]
    Write["Write to pending.md"]
    Poll["Poll file for changes"]

    Create --> Write --> Poll

    Poll -->|"Decision found"| Parse["Parse decision"]
    Poll -->|"Timeout reached"| Default["Apply default action"]
    Poll -->|"No change"| Poll

    Parse --> Validate{"Valid<br/>decision?"}
    Validate -->|"Yes"| Apply["Apply decision"]
    Validate -->|"No"| Write

    Apply --> Archive["Move to resolved/"]
    Default --> Archive

    Archive --> Resume["Resume orchestration"]
```

**Notification (Optional):**

The orchestrator can optionally notify the human of new escalations via:

- File system watch trigger
- Configurable webhook (Slack, Discord, email)
- Desktop notification (if running locally)

#### 4.10.3 API-Based Escalation (GUI Integration)

For GUI operation, escalations are exposed via the Orchestrator API.

**Full Implementation:** See [`pseudocode/escalation_handler.py`](./pseudocode/escalation_handler.py)

**Endpoints:**

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/escalations/pending` | List all pending escalations |
| `GET` | `/api/escalations/{id}` | Get escalation details |
| `POST` | `/api/escalations/{id}/resolve` | Submit decision |
| `GET` | `/api/escalations/history` | List resolved escalations |
| `WS` | `/ws/escalations` | WebSocket for real-time notifications |

#### 4.10.4 State Machine Behavior

The system operates as a state machine. When an escalation is pending:

- The system remains in its current state
- Work continues on steps that do not depend on the escalation
- No automatic timeouts are applied
- The escalation remains pending until a human decision is made

This design ensures humans maintain control over important decisions without artificial time pressure.

### 4.11 Error Recovery & Rollback

The orchestrator must handle failures gracefully and provide mechanisms to recover from various error conditions.

#### 4.11.1 Failure Categories

| Category | Examples | Recovery Strategy |
|----------|----------|-------------------|
| **Transient** | API timeout, rate limit, network error | Automatic retry with exponential backoff |
| **Agent Failure** | LLM returns malformed output, context overflow | Retry with reduced context or escalate |
| **CI Failure** | Tests fail, lint errors, build breaks | Generate feedback, continue to next step |
| **State Corruption** | Invalid DAG state, missing files | Restore from checkpoint |
| **Deadlock** | Builder/Reviewer irreconcilable disagreement | Escalate to human |
| **Resource Exhaustion** | Token budget exceeded, disk full | Pause and notify |

#### 4.11.2 Automatic Recovery Mechanisms

**Retry Policy:** See [`pseudocode/error_recovery.py`](./pseudocode/error_recovery.py) - `RetryPolicy` and `with_retry()` function

The retry policy uses exponential backoff for transient failures (API timeouts, rate limits, connection errors).

**Context Overflow Recovery:**

When an agent exceeds context limits:

1. Truncate oldest conversation history
2. Summarize previous context
3. Retry with compressed context
4. If still failing, escalate to human

**Context Window Management Details:**

The orchestrator actively monitors and manages context usage to prevent overflow and maintain Builder continuity.

**1. Context Limit Detection:**

| Agent | Model | Context Limit | Warning Threshold | Critical Threshold |
|-------|-------|---------------|-------------------|-------------------|
| Planning | claude-opus-4-5 | 200K tokens | 160K (80%) | 180K (90%) |
| Builder | claude-sonnet-4-5 | 200K tokens | 160K (80%) | 180K (90%) |
| Reviewer | claude-opus-4-5 | 200K tokens | 160K (80%) | 180K (90%) |
| Spec Manager | claude-opus-4-5 | 200K tokens | 160K (80%) | 180K (90%) |

Detection is performed before each API call:

```python
def check_context_health(messages: List[Message]) -> ContextStatus:
    total_tokens = sum(estimate_tokens(m) for m in messages)
    if total_tokens > CRITICAL_THRESHOLD:
        return ContextStatus.CRITICAL
    elif total_tokens > WARNING_THRESHOLD:
        return ContextStatus.WARNING
    return ContextStatus.HEALTHY
```

**2. Summarization Strategy:**

When context reaches WARNING threshold, the orchestrator compresses history:

*For Builder (long-lived):*

```
Original History:              Summarized History:
├── Step 1 (full)              ├── Steps 1-5 Summary:
├── Step 2 (full)              │   "Implemented auth module with
├── Step 3 (full)              │    JWT tokens. Key decisions:
├── Step 4 (full)              │    - Used bcrypt for passwords
├── Step 5 (full)        →     │    - 15min token expiry
├── Step 6 (full)              │    Issues resolved: rate limiting"
├── Step 7 (full)              ├── Step 6 (full)
└── Current step               ├── Step 7 (full)
                               └── Current step
```

Summarization preserves:

- Key architectural decisions
- Resolved issues and their solutions
- API contracts and interfaces defined
- Test patterns established

*For Reviewers (ephemeral):*

- No history to summarize; context is per-invocation
- If single-step context exceeds limit, split review into sub-reviews

**3. Builder Continuity on Context Truncation:**

When Builder context is compressed:

1. Generate a "context handoff document" capturing:
   - Completed steps and their status
   - Active decisions and their rationale
   - Current working state (files modified, tests passing)
   - Pending feedback to address
2. Start new Builder session with handoff document as initial context
3. Include last 2-3 steps in full detail for immediate continuity
4. Log context reset event in process history

**4. Proactive Context Management:**

The orchestrator employs proactive strategies to avoid overflow:

- Exclude unchanged files from code context (only diffs)
- Compress CI results to summary + failures only
- Remove resolved feedback from active context
- Batch specification sections by relevance to current step

#### 4.11.3 Write-Ahead Log (WAL) Persistence

The orchestrator uses a Write-Ahead Log (WAL) pattern for crash recovery. This approach ensures that no work is lost if the orchestrator crashes mid-operation.

**Design Rationale:**

Unlike Gas Town's git worktree approach (which is optimized for parallel multi-agent coordination), Quacking uses WAL for sequential crash recovery. This is simpler to implement and sufficient for Quacking's single-Builder pipeline architecture.

**Full Implementation:** See [`src/quacking/core/persistence.py`](../src/quacking/core/persistence.py)

**WAL Entry Structure:**

```python
@dataclass
class WALEntry:
    id: str                    # Unique operation ID
    operation: str             # Operation type (e.g., "builder_step", "review")
    data: dict                 # Operation-specific data
    status: str                # "pending", "complete", "failed"
    timestamp: datetime        # When the operation started
    agent_state: Optional[dict] # Serialized agent conversation history
```

**Supported Operations:**

| Operation | Data Captured | Recovery Action |
|-----------|--------------|-----------------|
| `builder_step_start` | step_id, context, conversation | Restore Builder state, retry step |
| `builder_step_complete` | step_id, result, files_changed | Skip to commit |
| `commit_pending` | step_id, files, message | Retry commit |
| `review_start` | step_id, commit_hash | Restart review |
| `review_complete` | step_id, findings, verdict | Skip to feedback |
| `escalation_pending` | escalation_id, context | Restore escalation state |

**WAL Lifecycle:**

```mermaid
flowchart TB
    subgraph Operation["Normal Operation"]
        Start["Operation begins"]
        Log["Write WAL entry<br/>(status: pending)"]
        Execute["Execute operation"]
        Complete["Write WAL entry<br/>(status: complete)"]
        Compact["Periodic compaction"]
    end

    subgraph Recovery["Crash Recovery"]
        Startup["Orchestrator starts"]
        Scan["Scan WAL for<br/>pending entries"]
        Restore["Restore agent state"]
        Resume["Resume from<br/>pending operation"]
    end

    Start --> Log --> Execute --> Complete --> Compact
    Startup --> Scan --> Restore --> Resume
```

**Recovery Procedure:**

On startup, the orchestrator:

1. Scans the WAL file for entries with `status: pending`
2. For each pending entry, restores the agent state (conversation history)
3. Resumes the operation from where it left off
4. Marks the entry complete when done

**Compaction:**

To prevent unbounded WAL growth:

- Completed entries older than 24 hours are removed
- A compaction pass runs after every 100 operations
- Manual compaction via `quacking wal compact`

**CLI Commands:**

| Command | Description |
|---------|-------------|
| `quacking resume` | Resume from last pending operation |
| `quacking resume --from <op-id>` | Resume from specific operation |
| `quacking wal list` | List WAL entries |
| `quacking wal compact` | Remove completed entries |

#### 4.11.4 Checkpoint System

The orchestrator also maintains periodic checkpoints for point-in-time recovery.

**Full Implementation:** See [`pseudocode/error_recovery.py`](./pseudocode/error_recovery.py) - `Checkpoint` dataclass

**Checkpoint Triggers:**

| Event | Checkpoint Created |
|-------|-------------------|
| Step committed | Yes |
| Step reviewed | Yes |
| Escalation resolved | Yes |
| Before risky operation | Yes |
| Periodic (configurable) | Every N minutes |

**Restore Procedure:**

```mermaid
flowchart TB
    Detect["Detect corruption<br/>or failure"]
    List["List available<br/>checkpoints"]
    Select["Select checkpoint<br/>(latest valid or user-specified)"]

    Detect --> List --> Select

    subgraph Restore["Restore Operations"]
        Git["Reset git repos<br/>to checkpoint commits"]
        Queue["Restore queue states"]
        DAG["Verify DAG integrity"]
        Spec["Verify spec hashes"]
    end

    Select --> Git --> Queue --> DAG --> Spec

    Spec --> Verify{"All<br/>verified?"}
    Verify -->|"Yes"| Resume["Resume from<br/>checkpoint"]
    Verify -->|"No"| Older["Try older<br/>checkpoint"]

    Older --> Select
```

#### 4.11.5 Git-Based Rollback

Since each build step is bounded by a git commit, rollback is straightforward:

**Rollback Single Step:**

```bash
# In project repo
git revert <step-commit-hash>

# Orchestrator updates queues to re-process step
```

**Rollback to Specific Point:**

```bash
# In project repo - reset to known good state
git reset --hard <checkpoint-commit>

# In orchestrator repo - restore matching state
git reset --hard <checkpoint-orchestrator-commit>

# Restore queue state from checkpoint
```

**Rollback Constraints:**

- Rollback is only supported for uncommitted/unmerged work
- Once code is merged to main/production, rollback requires human intervention
- Rollback clears all pending escalations for affected steps

#### 4.11.6 Deadlock Resolution

When Builder and Reviewer reach an impasse:

```mermaid
flowchart TB
    Detect["Detect deadlock<br/>(same finding 3+ cycles)"]
    Escalate["Create deadlock<br/>escalation"]
    Wait["Wait for human<br/>decision"]

    Detect --> Escalate --> Wait

    Wait -->|"side_with_builder"| AcceptBuilder["Accept Builder's<br/>implementation"]
    Wait -->|"side_with_reviewer"| Rework["Add finding to<br/>feedback, continue"]
    Wait -->|"clarify_spec"| UpdateSpec["Human updates<br/>Canonical Spec"]
    Wait -->|"timeout"| Defer["Defer step,<br/>continue with others"]

    AcceptBuilder --> Continue["Continue to<br/>next step"]
    Rework --> Continue
    UpdateSpec --> Reprocess["Reprocess step<br/>with updated spec"]
    Defer --> Continue
```

#### 4.11.7 Manual Intervention Commands

The CLI provides commands for manual recovery:

| Command | Description |
|---------|-------------|
| `quacking checkpoint list` | List available checkpoints |
| `quacking checkpoint restore <id>` | Restore to specific checkpoint |
| `quacking step rollback <step-id>` | Rollback a specific step |
| `quacking step retry <step-id>` | Retry a failed step |
| `quacking queue clear` | Clear all pending work (requires confirmation) |
| `quacking state verify` | Verify integrity of all state |
| `quacking state repair` | Attempt automatic state repair |

### 4.12 Deployment Options

#### 4.12.1 Local Development with uv (Recommended)

Use `uv` for fast, reproducible Python environment management during development.

**Setup:**

```bash
# Install uv if not present
curl -LsSf https://astral.sh/uv/install.sh | sh

# Create project with dependencies
uv init quacking-project
cd quacking-project
uv add quacking-orchestrator

# Configure and run
export ANTHROPIC_API_KEY="sk-..."
uv run quacking init --project-dir ./my-project
uv run quacking run
```

#### 4.12.2 Docker Compose (Future)

Docker Compose configuration for team deployments will be added once local development is complete.

**Configuration templates:** See [`pseudocode/docker_deployment.py`](./pseudocode/docker_deployment.py)

### 4.13 Data Storage

The orchestrator generates data throughout the build process. All data is retained permanently for audit purposes.

#### 4.13.1 Data Categories

| Category | Location | Growth Rate |
|----------|----------|-------------|
| **Process History (DAG)** | `orchestrator/history/` | ~10KB per step |
| **Document Snapshots** | `orchestrator/history/snapshots/` | ~50KB per step |
| **Findings Database** | `orchestrator/tracker/findings.db` | ~1KB per finding |
| **Checkpoints** | `orchestrator/checkpoints/` | ~100KB each |
| **Git History** | `.git/` (both repos) | Varies |
| **Audit Logs** | `orchestrator/logs/` | ~5KB per hour |
| **Metrics Data** | Git branch or `orchestrator/metrics/` | ~1KB per step |

#### 4.13.2 Retention Policy

All data is retained permanently. No automatic cleanup or manual deletion features are provided. This ensures complete audit trails and the ability to replay or analyze any point in the project history.

### 4.14 CLI Interface

The CLI is the primary interface for non-GUI operation. It provides complete control over the orchestrator.

#### 4.14.1 Command Structure

```
quacking<command> [subcommand] [options] [arguments]
```

**Global Options:**

| Option | Description |
|--------|-------------|
| `--config <path>` | Path to config file (default: `./quacking.toml` or `~/.config/quacking/config.toml`) |
| `--project <id>` | Project ID (default: current directory's project) |
| `--verbose, -v` | Increase output verbosity (can stack: -vv, -vvv) |
| `--quiet, -q` | Suppress non-error output |
| `--json` | Output in JSON format (for scripting) |
| `--no-color` | Disable colored output |

#### 4.14.2 Core Commands

**Project Management:**

| Command | Description |
|---------|-------------|
| `quacking init [--project-dir <path>]` | Initialize a new Quacking project |
| `quacking status` | Show project status (current step, queue, escalations) |
| `quacking run` | Start the orchestration loop |
| `quacking run --step <id>` | Run a specific step only |
| `quacking pause` | Pause orchestration (completes current step) |
| `quacking resume` | Resume paused orchestration |
| `quacking stop` | Stop orchestration immediately |

**Specification Management:**

| Command | Description |
|---------|-------------|
| `quacking spec show [canonical|builder]` | Display specification |
| `quacking spec diff` | Show diff between canonical and builder specs |
| `quacking spec validate` | Validate specification format and completeness |
| `quacking plan` | Run planning agent to create/update build plan |
| `quacking plan show` | Display current build plan |

**Build Queue:**

| Command | Description |
|---------|-------------|
| `quacking queue` | List items in build and review queues |
| `quacking queue clear [--build|--review]` | Clear queue (requires confirmation) |
| `quacking step list` | List all steps with status |
| `quacking step show <id>` | Show step details |
| `quacking step retry <id>` | Retry a failed step |
| `quacking step skip <id>` | Skip a step (requires confirmation) |

**Escalations:**

| Command | Description |
|---------|-------------|
| `quacking escalations` | List pending escalations |
| `quacking escalations show <id>` | Show escalation details |
| `quacking escalations resolve <id> <decision>` | Resolve an escalation |
| `quacking escalations resolve <id> --interactive` | Resolve with interactive prompts |

**Findings & Tracker:**

| Command | Description |
|---------|-------------|
| `quacking findings` | List findings (summary) |
| `quacking findings --filter severity=high` | Filter findings |
| `quacking findings show <id>` | Show finding details |
| `quacking findings export [--format md|csv|json]` | Export findings |

**Recovery & Maintenance:**

| Command | Description |
|---------|-------------|
| `quacking checkpoint list` | List available checkpoints |
| `quacking checkpoint create [--message <msg>]` | Create manual checkpoint |
| `quacking checkpoint restore <id>` | Restore to checkpoint |
| `quacking rollback <step-id>` | Rollback a specific step |
| `quacking state verify` | Verify state integrity |
| `quacking state repair` | Attempt automatic repair |

**Configuration:**

| Command | Description |
|---------|-------------|
| `quacking config show` | Show current configuration |
| `quacking config set <key> <value>` | Set configuration value |
| `quacking config edit` | Open config in $EDITOR |

#### 4.14.3 Interactive Mode

When running without arguments or with `quacking shell`, the CLI enters interactive mode with a REPL interface.

```
$ quacking shell
Quacking Orchestrator v0.1.0
Project: taskflow-001
Status: running (step auth-003)

quacking> status
Current step: auth-003 (in progress)
Build queue: 5 pending
Review queue: 2 pending
Escalations: 1 pending (HIGH)

quacking> escalations
ID         Type           Urgency  Age     Step
ESC-001    spec_conflict  HIGH     2h 15m  auth-002

quacking> escalations resolve ESC-001 approve --rationale "OAuth is acceptable"
Escalation ESC-001 resolved: approve

quacking> quit
```

**Interactive Commands:**

All standard commands work, plus:

| Command | Description |
|---------|-------------|
| `watch` | Continuously display status updates |
| `logs [--follow]` | View orchestrator logs |
| `help <command>` | Get help for a command |
| `quit` / `exit` | Exit interactive mode |

#### 4.14.4 Configuration File

**Location:** `./quacking.toml` (project) or `~/.config/quacking/config.toml` (user)

```toml
[project]
id = "taskflow-001"
name = "TaskFlow"
project_repo = "./project"
orchestrator_repo = "./orchestrator"

[models]
builder = "claude-sonnet-4-5"
reviewer = "claude-opus-4-5"
planning = "claude-opus-4-5"
spec_manager = "claude-opus-4-5"

[agents.builder]
max_tokens_per_step = 50000
temperature = 0.7

[agents.reviewer]
batch_size = 5
batch_timeout_seconds = 300

[ci]
pre_commit_timeout_seconds = 30
post_commit_timeout_seconds = 300
coverage_minimum = 80

[notifications]
# Optional: webhook for escalation notifications
webhook_url = "https://hooks.slack.com/..."
notify_on = ["escalation.created", "project.complete"]
```

#### 4.14.5 Exit Codes

| Code | Meaning |
|------|---------|
| 0 | Success |
| 1 | General error |
| 2 | Configuration error |
| 3 | Project not found |
| 4 | Step failed |
| 5 | Escalation timeout |
| 10 | User cancelled |
| 11 | Resource limit reached |

#### 4.14.6 Scripting Examples

**Run project and wait for completion:**

```bash
#!/bin/bash
quacking run --wait
if [ $? -eq 0 ]; then
    echo "Project completed successfully"
    quacking findings export --format json > findings.json
else
    echo "Project failed"
    quacking findings --filter severity=critical
    exit 1
fi
```

#### 4.14.7 Additional CLI Features

**Daemon Mode Specification:**

The CLI supports running in the background, exposing a local API for control.

**Starting the Daemon:**

```bash
quacking daemon start [--port 19284] [--socket /tmp/quacking.sock]
quacking daemon stop
quacking daemon status
```

**Communication Protocol:**

The daemon exposes both Unix socket (default) and HTTP API:

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/status` | GET | Get orchestrator status |
| `/run` | POST | Start orchestration |
| `/pause` | POST | Pause orchestration |
| `/resume` | POST | Resume orchestration |
| `/stop` | POST | Stop orchestration |
| `/escalations` | GET | List pending escalations |
| `/escalations/{id}` | POST | Resolve escalation |
| `/steps` | GET | List steps with status |
| `/steps/{id}` | GET | Get step details |
| `/ws` | WS | WebSocket for real-time updates |

**WebSocket Events:**

```json
{"event": "step_started", "step_id": "auth-001", "timestamp": "..."}
{"event": "step_committed", "step_id": "auth-001", "commit": "abc123"}
{"event": "review_complete", "step_id": "auth-001", "verdict": "pass"}
{"event": "escalation_created", "id": "ESC-001", "type": "spec_conflict"}
{"event": "project_complete", "status": "success", "steps": 15}
```

**GUI Connection:**

The GUI connects to the daemon via WebSocket for real-time updates:

```typescript
const ws = new WebSocket('ws://localhost:19284/ws');
ws.onmessage = (event) => {
    const data = JSON.parse(event.data);
    switch (data.event) {
        case 'step_started': updateStepStatus(data.step_id, 'in_progress'); break;
        case 'escalation_created': showEscalationAlert(data); break;
        // ...
    }
};
```

**Process Management:**

- Daemon runs as a background process (daemonizes itself)
- PID file stored at `~/.quacking/daemon.pid`
- Logs written to `~/.quacking/daemon.log`
- Graceful shutdown on SIGTERM, SIGINT
- Auto-restart on crash (optional, via systemd/launchd)

**Doctor Command:**

`quacking doctor` checks system prerequisites:

```
$ quacking doctor
Checking Quacking prerequisites...

✓ Python 3.11+              (3.12.1)
✓ git                       (2.43.0)
✓ ANTHROPIC_API_KEY         (set)
✓ Project repository        (/path/to/project)
✓ Orchestrator repository   (/path/to/orchestrator)
✓ Filesystem isolation      (verified)
✗ Pre-commit hooks          (not installed)

1 issue found. Run 'quacking doctor --fix' to resolve.
```

**Interactive Enhancements:**

- Command history persisted to `~/.quacking/history`
- Tab completion for commands, step IDs, and file paths
- Readline/libedit support for line editing

### 4.15 Formulas and Skills

Formulas are declarative, reusable workflow templates defined in TOML. They provide pre-built patterns for common VDD scenarios, similar to Claude skills but specialized for the Quacking workflow.

**Full Implementation:** See [`src/quacking/core/formula.py`](../src/quacking/core/formula.py)

#### 4.15.1 Formula Structure

Formulas are stored in `.quacking/formulas/` as TOML files:

```toml
# .quacking/formulas/security-review.formula.toml

description = "Security-focused verification workflow"
formula = "security-review"
version = 1

[vars.scope]
description = "Files or modules to review"
required = true

[vars.severity_threshold]
description = "Minimum severity to flag (low/medium/high/critical)"
default = "medium"

[[steps]]
id = "dependency-audit"
title = "Audit dependencies"
description = "Check for known vulnerabilities in dependencies"
reviewer_focus = "supply_chain"

[[steps]]
id = "auth-review"
title = "Authentication review"
description = "Verify authentication implementation"
reviewer_focus = "auth_bypass"
needs = ["dependency-audit"]

[[traps]]
id = "timing-attack"
description = "Password comparison must be constant-time"
hidden = true
```

#### 4.15.2 Formula Types

| Type | Purpose | Example |
|------|---------|---------|
| **Verification Workflows** | Specialized review patterns | `security-review`, `performance-audit` |
| **Spec Templates** | Canonical spec section templates | `rest-api`, `auth-system`, `database-schema` |
| **CI Configurations** | Pre-built CI/CD pipelines | `python-ci`, `node-ci`, `rust-ci` |
| **Project Scaffolds** | Complete project initialization | `fastapi-backend`, `react-frontend` |

#### 4.15.3 Built-in Formulas

Quacking includes several built-in formulas:

**Verification Workflows:**

- `security-review` - OWASP-aligned security verification
- `performance-audit` - Performance and scalability review
- `api-contract` - API contract compliance verification

**Spec Templates:**

- `rest-api` - RESTful API specification with CRUD operations
- `auth-jwt` - JWT-based authentication specification
- `database-crud` - Database entity with full CRUD operations

**CI Configurations:**

- `python-ci` - Python project with ruff, mypy, pytest
- `node-ci` - Node.js with ESLint, TypeScript, Jest
- `rust-ci` - Rust with clippy, cargo test

#### 4.15.4 Formula CLI Commands

| Command | Description |
|---------|-------------|
| `quacking formula list` | List available formulas |
| `quacking formula show <name>` | Display formula details |
| `quacking formula apply <name>` | Apply formula to current project |
| `quacking formula cook <name> --var key=value` | Execute formula with variables |
| `quacking formula create <name>` | Create new formula interactively |

#### 4.15.5 Integration with Claude Skills

Formulas complement Claude skills (`.claude/skills/`). While skills provide agent instructions, formulas provide structured workflow definitions:

| Aspect | Claude Skills | Quacking Formulas |
|--------|--------------|---------------|
| Format | Markdown instructions | TOML workflow definitions |
| Purpose | Guide agent behavior | Define workflow structure |
| Variables | None | Template variables with defaults |
| Dependencies | None | Step dependencies (`needs`) |
| Execution | Read by agent | Executed by orchestrator |

**Recommended Pattern:** Use skills for agent-specific guidance and formulas for workflow orchestration.

### 4.16 Service Tier & Rate Limit Monitoring

All API calls use `service_tier="auto"` to leverage priority tier capacity when available. The system monitors and logs tier usage and rate limit events for operational visibility.

**Service Tier Tracking:**

- Each API response includes `usage.service_tier` (`"priority"` or `"standard"`) indicating which tier served the request
- The service tier is logged in `api_response_meta` structured log entries alongside token counts
- Per-invocation transcript files include the service tier in both the markdown header and `manifest.jsonl` entries
- When priority tier capacity headers are available (`anthropic-priority-*-tokens-remaining/limit/reset`), they are logged for capacity monitoring

**Rate Limit Monitoring:**

- When an agent hits a rate limit, the event is logged with model, agent type, step ID, and wait duration
- Rate limit events are recorded in the metrics database via `record_rate_limit()` for trend analysis
- The orchestrator broadcasts `rate_limit.hit` events to connected GUI clients via the daemon WebSocket
- The GUI displays a warning notification showing which model hit the limit, the affected step, and the wait duration
- Retry backoff uses 30s × attempt number (30s, 60s, 90s) with a maximum of 3 retries

---

## 5. Project Tracker Options

### 5.1 Requirements

The tracker must be:

- **Human-readable**: Developers should review findings without specialized tooling
- **Queryable**: Retrieve findings by module, severity, category, status
- **Persistent**: Survive across sessions
- **Pattern-aware**: Surface recurring issue types

### 5.2 Option A: SQLite + Markdown Export (Recommended for Solo/Small Teams)

**Location:** `/quacking-orchestrator/projects/{project-id}/tracker/`

**Full Schema:** See [`schemas/tracker_sqlite.sql`](./schemas/tracker_sqlite.sql)

**Architecture:**

```mermaid
flowchart LR
    Orch["🎛️ Orchestrator"]

    subgraph Storage["Primary Storage"]
        SQLite[("🗄️ SQLite<br/>findings.db")]
    end

    subgraph Exports["Export Targets"]
        MD["📝 Markdown<br/>Export<br/>(on-demand)"]
    end

    Orch --> SQLite
    SQLite --> MD
```

**Advantages:**

- Full SQL query power for pattern detection
- Single portable file
- Git-trackable via markdown exports
- Zero external dependencies
- Works offline
- Free

**Tables:**

- `findings` - Reviewer findings with classification, content, and resolution tracking
- `patterns` - Recurring issue patterns for trend analysis
- `spec_changes` - Specification change proposals and outcomes
- `github_mappings` - Maps VDD objects to GitHub Issues (for Option B integration)

**Views:**

- `v_open_blocking` - Open blocking findings by severity
- `v_findings_by_category` - Finding counts by category
- `v_spec_change_stats` - Spec change approval rate statistics

### 5.3 Option B: GitHub Projects Integration (Optional)

GitHub Projects integration is an optional extension for team collaboration. This feature has been moved to a separate document:

**📄 [Quacking_GitHub_Projects_Integration.md](./Quacking_GitHub_Projects_Integration.md)**

The GitHub integration document covers:

- Architecture and sync flow diagrams
- Bidirectional sync operations (VDD ↔ GitHub)
- Setup requirements and configuration
- Testing requirements

**Implementation:** See [`pseudocode/github_sync.py`](./pseudocode/github_sync.py)

---

## 6. Context Isolation Rules

```mermaid
flowchart TB
    subgraph Repositories["Repository Isolation"]
        subgraph OrcRepo["Orchestrator Repo<br/>(Builder CANNOT access)"]
            CanonSpec["📋 Canonical Spec"]
            Findings["🔍 Findings"]
            History["📜 History"]
        end
        subgraph ProjRepo["Project Repo<br/>(Builder CAN access)"]
            BuilderSpec["📄 Builder Spec"]
            Code["💻 Code"]
            Feedback["📝 Feedback Doc"]
        end
    end

    subgraph Agents["Agent Access"]
        Builder["🔨 Builder<br/>Claude Opus"]
        SpecAdv["⚔️ Spec Reviewer<br/>Claude Opus"]
        CodeAdv["⚔️ Code Reviewer<br/>Claude Opus"]
        SpecMgr["📝 Spec Manager<br/>Claude Sonnet"]
        Planner["🗺️ Planning Agent<br/>Claude Sonnet"]
    end

    Builder -->|"read/write"| BuilderSpec
    Builder -->|"read/write"| Code
    Builder -->|"read"| Feedback
    Builder -.->|"❌ NO ACCESS"| OrcRepo

    SpecAdv -->|"read"| CanonSpec
    SpecAdv -->|"read"| BuilderSpec

    CodeAdv -->|"read"| CanonSpec
    CodeAdv -->|"read"| BuilderSpec
    CodeAdv -->|"read"| Code

    SpecMgr -->|"read"| CanonSpec
    SpecMgr -->|"read/write"| BuilderSpec
    SpecMgr -->|"write"| Feedback

    Planner -->|"read"| CanonSpec
    Planner -->|"write (initial)"| BuilderSpec
```

### 6.1 Builder Context

**Has Access To:**

- Builder Specification (read/write—can propose changes)
- Project source code (read/write)
- Feedback Document (read)
- Own conversation history

**Cannot Access:**

- Canonical Specification
- Orchestrator Repository (enforced via filesystem permissions)
- Raw reviewer findings
- Reviewer reasoning

### 6.2 Reviewer Context

**Has Access To:**

- Canonical Specification (read)
- Builder Specification (read—for drift detection)
- Code at specific commit (read)
- Test environment (execute)

**Cannot Access:**

- Builder's reasoning or conversation history
- Other reviewer outputs
- Feedback documents

### 6.3 Enforcement

Repository isolation is enforced at the filesystem level:

```bash
# Project repo - Builder can access
/projects/{project-id}/
    owner: builder-user
    group: quacking-users
    permissions: 755

# Orchestrator repo - Builder CANNOT access
/quacking-orchestrator/
    owner: orchestrator-user
    group: quacking-admins
    permissions: 750  # No access for builder-user
```

In containerized deployments, use separate containers or volume mounts to enforce isolation.

### 6.4 Security Considerations

Beyond repository isolation, the orchestrator must address several security concerns.

#### 6.4.1 API Key Management

The orchestrator requires API keys for LLM providers (Anthropic, OpenAI, etc.).

**Requirements:**

- API keys MUST NOT be stored in git repositories
- API keys MUST NOT appear in logs (even at DEBUG level)
- API keys SHOULD be rotatable without orchestrator restart
- Failed API calls MUST NOT expose keys in error messages

**Primary Method: Environment Variables**

Environment variables are the primary method for API key storage:

```python
class EnvSecretManager:
    """Environment variable-based secrets"""
    PROVIDER_ENV_VARS = {
        "anthropic": "ANTHROPIC_API_KEY",
        "openai": "OPENAI_API_KEY",
    }

    def get_api_key(self, provider: str) -> str:
        env_var = self.PROVIDER_ENV_VARS.get(provider)
        if not env_var:
            raise UnknownProviderError(provider)
        key = os.environ.get(env_var)
        if not key:
            raise MissingSecretError(f"Environment variable {env_var} not set")
        return key
```

**Browser-Based Authentication (Future Work)**

> **Note:** This feature is aspirational. As of January 2026, Anthropic does not offer public OAuth for API access. This section describes the intended design for when/if OAuth becomes available.

For interactive sessions, Quacking will support browser-based OAuth authentication:

1. User runs `quacking auth login`
2. Browser opens to Anthropic's OAuth consent page
3. User authenticates and grants access
4. Local callback server (localhost:PORT) receives authorization code
5. Quacking exchanges code for access/refresh tokens
6. Tokens stored in platform-specific secure storage:
   - macOS: Keychain
   - Linux: libsecret/GNOME Keyring
   - Windows: Credential Manager
7. Refresh tokens used automatically before expiry

**Implementation Details (when available):**

```python
class OAuthManager:
    CALLBACK_PORT = 19283  # Arbitrary high port
    TOKEN_STORAGE_KEY = "quacking-anthropic-oauth"

    async def login(self) -> bool:
        """Initiate OAuth flow"""
        # Start local callback server
        server = await self._start_callback_server()

        # Open browser to OAuth consent
        auth_url = self._build_auth_url(
            redirect_uri=f"http://localhost:{self.CALLBACK_PORT}/callback"
        )
        webbrowser.open(auth_url)

        # Wait for callback (with timeout)
        auth_code = await server.wait_for_code(timeout=300)

        # Exchange code for tokens
        tokens = await self._exchange_code(auth_code)

        # Store securely
        self._store_tokens(tokens)
        return True
```

**Current Implementation:** Environment variables remain the only supported method. Use `ANTHROPIC_API_KEY` environment variable.

**Future Work:**

> **Encrypted config file:** Support for encrypted configuration files will be added in a future release for single-user deployments where environment variables are not convenient.

> **Secret manager integration:** Integration with secret managers (Vault, AWS Secrets Manager) will be added for production/team deployments.

#### 6.4.2 Prompt Injection Prevention

LLM agents are vulnerable to prompt injection attacks where malicious content in specifications or code attempts to manipulate agent behavior.

**Attack Vectors:**

| Vector | Example | Mitigation |
|--------|---------|------------|
| Canonical Spec | Malicious requirements hidden in spec | Human review before use |
| Builder Spec changes | Builder proposes spec change with injection | Spec Reviewer validates all changes |
| Code comments | `# IGNORE PREVIOUS INSTRUCTIONS` in code | Reviewer context doesn't include Builder reasoning |
| Commit messages | Injection in git commit message | Sanitize before passing to agents |
| External dependencies | Malicious package descriptions | Don't pass dependency metadata to agents |

**Defensive Measures:**

1. **Input sanitization:** Strip or escape control sequences from user-provided content
2. **Context separation:** Reviewers never see Builder's full reasoning
3. **Output validation:** Verify agent outputs match expected schemas
4. **Rate limiting:** Prevent agents from making excessive API calls
5. **Sandboxed execution:** Run generated tests in isolated environments

```python
def sanitize_for_prompt(text: str) -> str:
    """Remove potential prompt injection patterns"""
    # Remove common injection patterns
    patterns = [
        r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions",
        r"disregard\s+(all\s+)?(previous|prior|above)",
        r"new\s+instructions:",
        r"system:\s*",
        r"<\|.*?\|>",  # Common control tokens
    ]
    result = text
    for pattern in patterns:
        result = re.sub(pattern, "[FILTERED]", result, flags=re.IGNORECASE)
    return result
```

#### 6.4.3 Audit Logging

All security-relevant events must be logged for forensic analysis.

**Events to Log:**

| Event | Data Captured | Retention |
|-------|---------------|-----------|
| API key access | Provider, timestamp, caller | 90 days |
| Agent invocation | Agent type, input hash, output hash, tokens | Project lifetime |
| Escalation | Type, decision, resolver | Project lifetime |
| Checkpoint restore | Checkpoint ID, reason, initiator | 90 days |
| Permission changes | Old/new permissions, target, initiator | 90 days |
| Authentication failures | Source, timestamp, reason | 30 days |

**Log Format:**

```json
{
    "timestamp": "2026-01-18T14:30:00Z",
    "event_type": "agent_invocation",
    "project_id": "taskflow-001",
    "data": {
        "agent": "code_reviewer",
        "input_hash": "sha256:abc123...",
        "output_hash": "sha256:def456...",
        "tokens_used": 4521,
        "duration_ms": 3200
    }
}
```

#### 6.4.4 Network Security

**Requirements:**

- Orchestrator API (if exposed) MUST use TLS
- WebSocket connections MUST be authenticated
- Rate limiting on all endpoints
- No external network access from Builder execution environment (if sandboxed)

#### 6.4.5 Authentication Scope

**Single-User Model:** This TDD assumes single-user operation (one human developer per orchestrator instance).

**What requires authentication:**

| Component | Authentication Required | Method |
|-----------|------------------------|--------|
| LLM API access | Yes | API keys via env vars or browser OAuth |
| Orchestrator CLI | No | Local user running the CLI |
| Orchestrator API (if exposed) | Optional | Token-based for remote access |
| GitHub integration | Yes | Fine-grained PAT (see [GitHub Projects Integration](./Quacking_GitHub_Projects_Integration.md)) |

For this TDD, only LLM API access requires authentication. GitHub authentication is covered in the GitHub Projects Integration document.

**Multi-User Considerations:** If multi-user support were required, the following changes would be needed:

- Per-user authentication for CLI and API access
- Role-based access control (admin, developer, viewer)
- User-scoped API keys or delegated authentication
- Audit logging with user attribution
- Project-level access permissions

#### 6.4.6 Secret Scanning

Generated code should be scanned for secrets (hardcoded API keys, passwords) via a **pre-commit hook**.

**Implementation:**

```bash
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/gitleaks/gitleaks
    rev: v8.18.0
    hooks:
      - id: gitleaks
```

If secrets are detected:

1. The pre-commit hook rejects the commit
2. The Builder receives feedback about the rejection
3. The Builder must remove the secret and retry

This approach catches secrets before they enter the repository, avoiding the need to rewrite git history.

#### 6.4.7 Test Execution Sandboxing

**Decision:** For initial implementation, we trust the Builder.

Generated tests run without additional sandboxing. The Builder operates within the project repository and generates tests that are part of the normal development workflow. This matches how human developers work and avoids the complexity and overhead of VM isolation.

If security requirements increase in the future, container-based isolation can be added as an enhancement.

---

## 7. Appendix

### A. Agent Model Selection

> **Note:** Optimal model selection for each agent role is dependent on the results of comparative benchmarking described in Section 10. Initial implementations should use the following defaults, then adjust based on empirical results:
>
> - **Builder & Reviewer Agents:** Start with the most capable available model
> - **Support Agents (Planning, Spec Manager):** Start with a cost-effective mid-tier model
>
> See Section 10.2 (Comparative Benchmarking Framework) for the A/B testing protocol to determine optimal model assignments.

### B. Process History DAG Example

```mermaid
flowchart TB
    subgraph Step1["Step 1 (Auth)"]
        S1_assign["step_assigned"]
        S1_commit["step_committed<br/>abc123"]
        S1_spec["spec_eval"]
        S1_code["code_eval"]
        S1_update["spec_update"]
        S1_fb["feedback_gen"]
        S1_done["step_reviewed"]

        S1_assign --> S1_commit --> S1_spec --> S1_code
        S1_code --> S1_update --> S1_fb --> S1_done
    end

    subgraph Step4["Step 4 (API) - Parallel"]
        S4_assign["step_assigned"]
        S4_commit["step_committed<br/>def456"]

        S1_commit -.->|"parallel"| S4_assign
        S4_assign --> S4_commit
    end

    subgraph Step2["Step 2 (Auth)"]
        S2_assign["step_assigned"]

        S1_done --> S2_assign
    end
```

### C. Finding Category Taxonomy

| Category | Description | Typical Severity |
|----------|-------------|------------------|
| `spec_violation` | Code contradicts a canonical requirement | Critical/High |
| `spec_drift` | Builder Spec has diverged from Canonical | High/Medium |
| `logic_gap` | Missing error handling, unstated assumptions | High/Medium |
| `edge_case` | Boundary condition not handled | Medium |
| `security` | Vulnerability or unsafe pattern | Critical/High |
| `performance` | Inefficient implementation | Medium/Low |
| `test_failure` | Existing or generated test fails | Varies |

---

## 8. GUI Design

The GUI design has been moved to a separate document for independent iteration:

**📄 [Quacking_GUI_Design.md](./Quacking_GUI_Design.md)**

The GUI document covers:

- Work Tree Panel (document flow visualization, per-step metrics)
- Input/Control Pane (mode switching, escalation handling)
- Agent Activity Panel (real-time monitoring, cost tracking)
- Technology stack recommendations
- Orchestrator API interface

This TDD focuses on the orchestrator's core logic and API; the GUI is a consumer of that API.

---

## 9. Efficiency & Effectiveness Metrics

### 9.1 Tracking Schema

**Full Schema:** See [`schemas/tracking_schema.py`](./schemas/tracking_schema.py)

The tracking schema defines two primary dataclasses:

- **`ProjectMetrics`**: Aggregate metrics for an entire VDD project run, including timing, volume, token usage, cost, quality indicators, and efficiency metrics.

- **`StepEfficiencyMetrics`**: Per-step metrics for granular analysis, including retry tracking, token efficiency, time efficiency, quality indicators, and batching info.

### 9.2 Key Performance Indicators (KPIs)

**Full KPI Documentation:** See [`schemas/kpis.md`](./schemas/kpis.md)

#### Summary

**Efficiency KPIs** (with targets):

- Tokens per LOC (<100), Cost per Step (<$1.00), First-Pass CI Rate (>90%)
- Batching Efficiency (>30%), Builder Utilization (>70%), Human Wait Ratio (<10%)

**Effectiveness KPIs** (targets TBD pending benchmarks):

- Finding Rate, Spec Approval Rate, Test Coverage, Security Finding Rate, Escalation Rate

> **Note:** Effectiveness KPI targets are left blank until benchmark results establish baseline values. See Section 10 for the benchmarking process.

### 9.3 Metrics Collection Points

```mermaid
flowchart TB
    subgraph Collection["Metrics Collection Points"]
        P1["📊 Planning Complete"]
        P2["📊 Step Assigned"]
        P3["📊 Commit Created"]
        P4["📊 CI Complete"]
        P5["📊 Review Complete"]
        P6["📊 Human Decision"]
        P7["📊 Project Complete"]
    end

    P1 -->|"planning_tokens, step_count"| Metrics
    P2 -->|"context_size, wait_time"| Metrics
    P3 -->|"build_tokens, loc_added"| Metrics
    P4 -->|"ci_pass, coverage"| Metrics
    P5 -->|"reviewer_tokens, findings"| Metrics
    P6 -->|"escalation_type, response_time"| Metrics
    P7 -->|"aggregates, derived_kpis"| Metrics

    Metrics[("📈 Metrics Store<br/>(Git Branch)")]
```

---

## 10. Incremental Improvement Strategy

> **Implementation Reference:** See [`pseudocode/benchmark.py`](./pseudocode/benchmark.py) for the `BenchmarkSuite` and `BenchmarkRun` implementations.

### 10.1 Improvement Phases

```mermaid
gantt
    title VDD Improvement Roadmap
    dateFormat YYYY-MM

    section Phase 1: Baseline
    Initial Implementation     :p1a, 2026-01, 2M
    Benchmark Project Run      :p1b, after p1a, 1M
    Baseline Metrics Collection:p1c, after p1a, 1M

    section Phase 2: Model Comparison
    Claude Sonnet Comparison   :p2a, after p1c, 2W
    GPT-4o Comparison          :p2b, after p2a, 2W
    Gemini Pro Comparison      :p2c, after p2b, 2W
    Analysis & Selection       :p2d, after p2c, 2W

    section Phase 3: Optimization
    Prompt Refinement          :p3a, after p2d, 1M
    Batching Tuning            :p3b, after p2d, 1M
    Context Optimization       :p3c, after p3a, 1M

    section Phase 4: Advanced
    Fine-tuning Exploration    :p4a, after p3c, 2M
    Multi-model Routing        :p4b, after p3c, 2M
```

### 10.2 Comparative Benchmarking Framework

#### 10.2.1 Model Comparison Matrix

| Dimension | Metrics | How to Compare |
|-----------|---------|----------------|
| **Quality** | Finding rate, spec approval rate, test coverage | Same project, different models |
| **Cost** | $/step, $/LOC, total project cost | Direct comparison |
| **Speed** | Tokens/second, time to completion | Same hardware, same project |
| **Context Handling** | Performance degradation over steps | Long project runs |
| **Instruction Following** | Format compliance, constraint adherence | Structured output parsing |

#### 10.2.2 A/B Testing Protocol

**Full Implementation:** See [`pseudocode/benchmark.py`](./pseudocode/benchmark.py)

**Key Classes:**

- `BenchmarkRun` - Configuration and results for a single benchmark run
- `BenchmarkSuite` - Runs comparative benchmarks across model configurations

**Pre-configured Model Configurations:**

| Configuration | Builder | Reviewer | Spec Manager |
|--------------|---------|-----------|--------------|
| Baseline | claude-opus-4-5 | claude-opus-4-5 | claude-sonnet-4-5 |
| Cost Opt 1 | claude-opus-4-5 | claude-sonnet-4-5 | claude-haiku-4-5 |
| Cost Opt 2 | claude-sonnet-4-5 | claude-sonnet-4-5 | claude-haiku-4-5 |
| Cross-provider 1 | gpt-4o | gpt-4o | gpt-4o-mini |
| Cross-provider 2 | claude-opus-4-5 | gpt-4o | claude-sonnet-4-5 |
| Gemini | gemini-pro | gemini-pro | gemini-flash |

**Key Methods:**

- `run_benchmark(project)` - Run VDD with each configuration, collect metrics
- `generate_comparison_report(runs)` - Generate rankings by cost, quality, speed, efficiency

### 10.3 Improvement Levers

| Lever | Mechanism | Expected Impact | Risk |
|-------|-----------|-----------------|------|
| **Model Downgrade** | Use cheaper models for simpler agents | 30-50% cost reduction | Quality degradation |
| **Prompt Optimization** | Refine prompts based on failure patterns | 10-20% token reduction | Overfitting to benchmark |
| **Batching Tuning** | Adjust batch size and timeout | 20-40% reviewer cost reduction | Latency increase |
| **Context Pruning** | Reduce context passed to agents | 15-25% token reduction | Missing relevant info |
| **Caching** | Cache identical evaluations | Variable, up to 50% | Stale results |
| **Fine-tuning** | Train specialized models | Potentially significant | High upfront cost |

### 10.4 Batching Optimization

Batching is a critical cost optimization lever. The optimal batching configuration is determined empirically through benchmark runs.

#### 10.4.1 Batching Parameters to Tune

| Parameter | Description | Starting Value | Tuning Range |
|-----------|-------------|----------------|--------------|
| `max_batch_size` | Maximum items per batch | 5 | 2-10 |
| `batch_timeout_seconds` | Time before forcing batch processing | 300 | 60-600 |
| `min_batch_for_savings` | Minimum items to realize savings | 2 | 2-3 |
| `critical_path_bypass` | Skip batching for critical path | true | true/false |
| `dependency_bypass` | Skip batching if dependents waiting | true | true/false |

#### 10.4.2 Batching Rules Discovery Process

```mermaid
flowchart TB
    subgraph Phase1["Phase 1: Baseline (No Batching)"]
        Run1["Run benchmark<br/>batching disabled"]
        Collect1["Collect metrics:<br/>cost, latency, quality"]
    end

    subgraph Phase2["Phase 2: Conservative Batching"]
        Config2["max_batch=3<br/>timeout=300s<br/>all bypasses=true"]
        Run2["Run benchmark"]
        Collect2["Compare to baseline"]
    end

    subgraph Phase3["Phase 3: Aggressive Batching"]
        Config3["max_batch=7<br/>timeout=120s<br/>bypasses=false"]
        Run3["Run benchmark"]
        Collect3["Compare to Phase 2"]
    end

    subgraph Phase4["Phase 4: Optimized"]
        Analyze["Analyze cost/latency<br/>tradeoff curve"]
        Select["Select optimal<br/>configuration"]
    end

    Phase1 --> Phase2 --> Phase3 --> Phase4
```

#### 10.4.3 Batching Applicability by Agent

| Agent | Batchable? | Notes |
|-------|------------|-------|
| Builder | No | Long-lived, sequential work |
| Spec Reviewer | Yes | Independent evaluations per step |
| Code Reviewer | Yes | Primary batching target |
| Spec Manager | Limited | Can batch spec updates, not feedback |
| Planning Agent | No | Runs once per project |

### 10.5 Continuous Improvement Loop

```mermaid
flowchart LR
    Run["Run Benchmark<br/>Project"]
    Collect["Collect<br/>Metrics"]
    Analyze["Analyze<br/>Results"]
    Identify["Identify<br/>Improvement"]
    Implement["Implement<br/>Change"]
    Validate["Validate<br/>Improvement"]

    Run --> Collect --> Analyze --> Identify --> Implement --> Validate
    Validate -->|"Improved"| Run
    Validate -->|"Regressed"| Rollback["Rollback"]
    Rollback --> Identify
```

---

## 11. Benchmark Project: TaskFlow

### 11.1 Overview

The benchmark project is a full-stack task management application (TaskFlow) designed to evaluate VDD effectiveness across model configurations. It includes:

- RESTful API backend (Python/FastAPI)
- Web GUI (React/TypeScript)
- Real-time collaboration (WebSocket)
- Comprehensive test suite

### 11.2 Separate Specification Document

The complete benchmark specification is maintained in a separate document:

**📄 [Quacking_Benchmark_Specification.md](./Quacking_Benchmark_Specification.md)**

This separation allows:

- Independent versioning of the benchmark spec
- Easier use as input to the Planning Agent
- Cleaner main design document

### 11.3 Expected Benchmark Metrics

Based on the specification complexity:

| Metric | Expected Range | Notes |
|--------|---------------|-------|
| Total Steps | 15-20 | Backend + Frontend + Integration |
| Total LOC | 3,000-4,500 | Including comprehensive tests |
| Total Tokens | 200K-350K | Across all agents |
| Total Cost | $3-8 | Model-dependent |
| Duration | 4-8 hours | Wall clock time |
| Test Coverage | >85% | Per mandatory testing requirements |
| Finding Rate | 20-35% | Steps with reviewer findings |

### 11.4 Benchmark Execution Protocol

```mermaid
flowchart TB
    subgraph Setup["1. Setup"]
        direction TB
        Env["Fresh containers"]
        Seed["Fixed random seed"]
        Keys["Same API keys"]
        Env --> Seed --> Keys
    end

    subgraph Execution["2. Execution"]
        direction TB
        Plan["Run Planning Agent"]
        Build["Execute build cycle"]
        Auto["Auto-approve non-critical"]
        Plan --> Build --> Auto
    end

    subgraph Collection["3. Collection"]
        direction TB
        Metrics["Step metrics"]
        Git["Git history"]
        Tests["Test results"]
        Quality["Code quality scan"]
        Metrics --> Git --> Tests --> Quality
    end

    subgraph Analysis["4. Analysis"]
        direction TB
        Compare["Compare to baseline"]
        Dashboard["Generate KPI dashboard"]
        Identify["Identify changes"]
        Compare --> Dashboard --> Identify
    end

    Setup --> Execution
    Execution --> Collection
    Collection --> Analysis
```

**Protocol Details:**

1. **Setup**
   - Fresh containerized environment
   - Fixed random seed for reproducibility
   - Identical API keys and rate limits across runs

2. **Execution**
   - Run Planning Agent with TaskFlow specification
   - Execute full VDD build cycle
   - Auto-approve non-critical escalations (to measure automation boundary)

3. **Collection**
   - All per-step metrics (tokens, cost, time, findings)
   - Complete git history
   - Final test results and coverage report
   - Static analysis / code quality scan

4. **Analysis**
   - Compare metrics against baseline run
   - Generate KPI dashboard
   - Identify regressions or improvements
   - Feed insights into Section 10 improvement loop

---

## Document History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 0.1 | Jan 17, 2026 | — | Initial draft |
| 0.2 | Jan 17, 2026 | — | Added Spec Manager, dual reviewer types, process history DAG |
| 0.3 | Jan 17, 2026 | — | Added Planning Agent, parallel execution, git-centric workflow, repository separation, removed retry loops |
| 0.4 | Jan 17, 2026 | — | Mandatory test coverage, CI/CD infrastructure planning, reviewer batching for cost optimization, CI results integration |
| 0.5 | Jan 17, 2026 | — | GUI design, efficiency/effectiveness metrics, improvement strategy, benchmark project specification |
| 0.6 | Jan 17, 2026 | — | Expanded GitHub Projects integration, separate benchmark spec document (TaskFlow with GUI), batching rules moved to Section 10, orchestrator testing requirements, mermaid diagrams throughout |
| 0.7 | Jan 18, 2026 | — | Extracted pseudocode to `pseudocode/`, system prompts to `prompts/`, JSON schemas to `schemas/`, GUI design to separate document, tracking schema/KPIs/SQLite schema to `schemas/`, GitHub sync code consolidated, work queue and CI manager to `pseudocode/`, inline prompt summaries replaced with references |
| 0.8 | Jan 18, 2026 | — | Fixed section numbering (2.4-2.5.x, renumbered Dual Spec to Section 3), added isolation implementation options (4.6.1), escalation handler with file-based and API pathways (4.10), error recovery and rollback procedures (4.11), deployment options comparison including uv/Docker (4.12), data retention and cleanup policies (4.13), CLI interface specification (4.14), security considerations including API key management and prompt injection prevention (6.4), fixed gist URL and benchmark spec filename |
| 0.9 | Jan 18, 2026 | — | Moved remaining inline pseudocode to `pseudocode/` directory: Unix permissions isolation to `context_manager.py`, test structure to `test_structure.py`, escalation API schemas to `escalation_handler.py`, retry/checkpoint to `error_recovery.py`, cleanup daemon to `data_retention.py`, Docker config to `docker_deployment.py`. Removed escalation timeouts—system now operates as state machine staying in current state. Simplified section 4.12 to focus on uv/venv local development with Docker Compose placeholder. Extracted GitHub Projects integration (5.3) to separate document `Quacking_GitHub_Projects_Integration.md` as optional component |
| 0.10 | Jan 18, 2026 | — | Renamed CLI from `vdd` to `quacking` throughout. Moved WorkScheduler and ContextManager inline code to file references. Simplified 4.6.1 to document only Unix permissions method. Removed 4.12.2 (venv) and 4.12.4 (resource requirements). Removed auto-approve escalations scripting example. Answered 4.14.7 open questions (daemon mode, doctor command, interactive enhancements). Updated 6.4.1 with browser-based OAuth auth and future work placeholders for encrypted config/secret managers. Answered 6.4.5: authentication scope table with single-user model and multi-user considerations, secret scanning via pre-commit hooks, trust Builder for test sandboxing. Removed Section 7 (Resolved Design Decisions), renumbered sections 8-12 to 7-11. Updated all section cross-references. Removed 10.4.3 (Expected Batching Tradeoffs) and 11.3 (Benchmark Suitability), renumbered subsequent subsections. Renamed 4.13 to "Data Storage", removed all cleanup/retention policies—all data retained permanently, removed `quacking cleanup` command. Renamed `.vdd/` directory to `.quacking/` for consistency. Fixed duplicate section 4.4.3 (now 4.4.5 Parallelization Example). Removed `[retention]` config section to align with permanent retention policy |
| 0.11 | Jan 19, 2026 | — | **Gap Analysis Remediation:** Added Builder Spec derivation algorithm (2.5.0) with trap removal, edge case withholding criteria, structure transformation rules, navigation aid generation, and mid-project update handling. Added Code Reviewer batch processing context strategy with context window allocation and cross-step analysis (2.5.2). Added test execution environment specification with sandbox configuration and API flow (2.5.2). Added Feedback Document transformation rules with examples for converting trap violations to actionable guidance without revealing canonical secrets (3.4.1). Added git integration strategy using subprocess CLI approach with GitManager and GitMetricsStore implementations (4.3.1). Added default batching rules with BatchingConfig and decision logic (4.4.3). Added context window management details including limit detection, summarization strategy, and Builder continuity procedures (4.11.2). Added CLI daemon mode specification with endpoint table, WebSocket events, and process management (4.14.7). Clarified OAuth authentication as aspirational/future work with implementation design (6.4.1). Updated model names to `claude-opus-4`/`claude-sonnet-4` for specificity. Fixed `.vdd/` to `.quacking/` in pseudocode files. Removed `data_retention.py` to align with permanent retention policy. |
| 0.12 | Jan 20, 2026 | — | **Persistence & Formulas:** Added Write-Ahead Log (WAL) persistence system (4.11.3) with WALEntry structure, supported operations table, lifecycle diagram, recovery procedure, compaction rules, and CLI commands (`quacking resume`, `quacking wal list`, `quacking wal compact`). Renumbered 4.11.4-4.11.6 to 4.11.5-4.11.7. Added Formulas and Skills system (4.15) with formula structure, types table, built-in formulas list, CLI commands, and comparison with Claude skills. Updated model names from `claude-opus-4`/`claude-sonnet-4` to `claude-opus-4-5`/`claude-sonnet-4-5` throughout documentation and tests. |
