# Verification-Driven Development (VDD)

## Technical Design Document

**Version:** 0.8 (Draft)
**Status:** In Progress
**Last Updated:** January 18, 2026

---

## 1. Executive Summary

Verification-Driven Development (VDD) is a high-integrity software engineering framework designed to eliminate "code slop" and logic gaps through a generative adversarial loop. Unlike traditional development cycles that rely on passive code reviews, VDD utilizes a specialized multi-model orchestration where a Builder AI and an Adversarial AI are placed in a high-friction feedback loop, mediated by a human developer and a granular tracking system.

VDD is used here as defined in https://gist.github.com/dollspace-gay/45c95ebfb5a3a3bae84d8bebd662cc25

### Related Documents & Extracted Files

| Document/Directory | Description |
|-------------------|-------------|
| **[Feud_GUI_Design.md](./Feud_GUI_Design.md)** | GUI design, panels, and orchestrator API interface |
| **[Feud_Benchmark_Specification.md](./Feud_Benchmark_Specification.md)** | TaskFlow benchmark project specification |
| **`prompts/`** | Agent system prompts (Planning, Builder, Adversaries, Spec Manager) |
| **`schemas/`** | JSON schemas, SQL schema, KPI definitions, tracking dataclasses |
| **`pseudocode/`** | Python implementation sketches (orchestrator, scheduler, GitHub sync, benchmark) |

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
        subgraph AdvPool["⚔️ Adversarial Agent Pool (Ephemeral)"]
            SpecAdv["Spec Adversary"]
            CodeAdv["Code Adversary"]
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
├── .vdd/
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
/vdd-orchestrator/
├── projects/
│   └── {project-id}/
│       ├── canonical-spec.md       # Source of truth (Human + Adversary only)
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
- Adversarial Agents: read-only
- Specification Manager: read/write to `projects/{id}/` only
- Orchestrator: full access
- Human: full access

### 2.3 Component Descriptions

#### 2.3.1 Planning Agent

A specialized agent that runs **before** the VDD build cycle begins. It understands the VDD framework and creates appropriately-sized build steps, including CI/CD infrastructure.

**Model:** Claude Sonnet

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

Derive from the Canonical Specification:
- Include all requirements EXCEPT designated traps
- Organize by component matching the build plan
- Add navigation aids (links between related requirements)
- Include testing requirements and coverage expectations

#### 2.5.1 Builder Agent (Long-lived)

The Builder Agent is a persistent agent that maintains context across the entire build process. It has access ONLY to the Project Repository.

**Model:** Claude Opus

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

#### 2.5.2 Adversarial Agent Pool (Ephemeral)

Each completed build step triggers adversarial review. These are short-lived, stateless agents optimized for critique rather than construction.

**Model:** Claude Opus

**Specification Adversary**: Evaluates proposed spec changes from the Builder
- Compares proposed changes against Canonical Specification
- Determines if changes are valid expansions vs. contradictions
- Escalates subjective decisions to the Specification Manager

**Code Adversary**: Evaluates implementation correctness
- Receives CI/CD results (test outcomes, coverage, security scans)
- Checks code against Canonical Specification requirements
- Generates additional adversarial test cases beyond CI
- Identifies logic gaps, edge cases, and spec drift
- **Can process batched reviews for cost efficiency**

**Characteristics (both types):**
- Fresh instance per evaluation (no memory contamination)
- Terminates after producing findings
- Cannot see Builder's reasoning or conversation history
- Reviews commits from the Project Repository (read-only access)
- Receives CI/CD results as pre-computed context

**System Prompts:** See [`prompts/spec_adversary.md`](./prompts/spec_adversary.md) and [`prompts/code_adversary.md`](./prompts/code_adversary.md) for full prompts including evaluation criteria, output formats, batch processing, and constraints.

**Output Schema:** See [`schemas/adversary_output.json`](./schemas/adversary_output.json)

#### 2.5.3 Specification Manager

**Model:** Claude Sonnet

A dedicated agent responsible for managing updates to specifications and structuring feedback.

**Responsibilities:**
- Processes approved spec changes from the Specification Adversary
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
- Intervenes when the adversarial loop stalls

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

---

## 3. Dual Specification Architecture

### 3.1 Motivation

A single shared specification creates several problems:
- The Builder may over-anchor on specific phrasing, reducing creative problem-solving
- The Adversary may miss spec violations if it's "reading along" with the Builder's interpretation
- Specification drift becomes harder to detect

VDD maintains **two versions** of the specification in **separate repositories** with different access patterns and mutability rules.

### 3.2 Specification Types

#### 3.2.1 Canonical Specification (Source of Truth)

**Location:** `/vdd-orchestrator/projects/{project-id}/canonical-spec.md`

**Access:** Human Developer (read/write), Adversarial Agents (read-only), Specification Manager (read-only)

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

**Access:** Builder Agent (read/write), Specification Adversary (read-only via orchestrator)

**Mutability:** Builder can propose changes; Specification Adversary evaluates; approved changes are applied by Specification Manager.

**Initial State:** Derived from the Canonical Specification by the Planning Agent at project start. Contains everything EXCEPT trap requirements and selectively withheld edge cases.

**Contains:**
- All non-trap requirements from Canonical
- Builder's approved expansions and clarifications
- Running status tally of current step
- Navigation aids linking related requirements

**Builder's Write Access:**

The Builder can propose changes to fill gaps it discovers. These go through adversarial evaluation:

```mermaid
flowchart LR
    Builder["🔨 Builder<br/>proposes change"]
    SpecAdv["⚔️ Spec Adversary<br/>evaluates"]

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
        AdvEval["Adversaries evaluate<br/>(review commit)"]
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

**Location:** `/projects/{project-id}/.vdd/feedback.md`

A separate document used to pass specific, actionable feedback to the Builder without exposing adversarial details or canonical secrets.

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
- Raw adversary findings
- Canonical specification details not in Builder Spec
- Adversary reasoning or evaluation criteria

---

## 4. Custom Orchestrator Design

> **Implementation Reference:** See the `pseudocode/` directory for Python implementation sketches:
> - [`pseudocode/orchestrator.py`](./pseudocode/orchestrator.py) - Core orchestration loop
> - [`pseudocode/work_scheduler.py`](./pseudocode/work_scheduler.py) - Queue structures and scheduling
> - [`pseudocode/context_manager.py`](./pseudocode/context_manager.py) - Agent context isolation
> - [`pseudocode/history_manager.py`](./pseudocode/history_manager.py) - Process history DAG

### 4.1 Design Rationale

VDD requires a custom orchestrator rather than off-the-shelf frameworks (LangChain, CrewAI, AutoGen) for the following reasons:

1. **Repository Isolation**: VDD requires enforced filesystem separation between Builder and orchestrator data that frameworks cannot guarantee.

2. **Git-Centric Workflow**: Build steps are bounded by commits; review is triggered by commits. This is not a standard framework pattern.

3. **Parallel Scheduling**: The orchestrator must manage concurrent Builder work and Adversary review to maximize throughput.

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
        SAI["Spec Adversary Interface"]
        CAI["Code Adversary Interface"]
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

```mermaid
sequenceDiagram
    autonumber
    participant O as Orchestrator
    participant G as Git (Project Repo)
    participant B as Builder Agent
    participant Q as Review Queue
    participant A as Adversary Pool

    O->>B: Assign step N (from build queue)
    B->>B: Implement
    B->>G: Commit (step N complete)
    G->>O: Commit webhook/poll
    O->>Q: Queue commit for review

    par Builder continues
        O->>B: Assign step N+1 (if available)
        B->>B: Implement
    and Adversary reviews
        Q->>A: Review step N commit
        A->>O: Findings
    end

    O->>O: Process findings for step N
    Note over O: Feedback goes into step N+1 context
```

### 4.4 Work Scheduler

The scheduler manages two queues to maximize parallelism while respecting dependencies. It also implements **batching** for adversary reviews to minimize API costs.

#### 4.4.1 Queue Structure

**Full Implementation:** See [`pseudocode/work_queue.py`](./pseudocode/work_queue.py)

**Key Dataclasses:**
- `BuildQueueItem` - Items awaiting Builder processing (step_id, dependencies, status, ci_results)
- `ReviewQueueItem` - Items awaiting adversarial review (commit_hash, ci_results, findings, batch_id)
- `CIResults` - Results from commit hooks and test runners (lint, type_check, tests, coverage)
- `ReviewBatch` - Batch of steps to review together for cost efficiency

#### 4.4.2 CI/CD Integration

**Full Implementation:** See [`pseudocode/ci_manager.py`](./pseudocode/ci_manager.py)

The orchestrator monitors commit hooks and test runners, using their results to:
1. Gate entry to the review queue (CI must pass)
2. Provide context to the Code Adversary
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

**Batching Decision Flow:**

```mermaid
flowchart TB
    NewItem["New item in<br/>Review Queue"]

    NewItem --> CheckBatch{"Batch<br/>conditions<br/>met?"}

    CheckBatch -->|"Yes"| AddToBatch["Add to<br/>current batch"]
    CheckBatch -->|"No"| StartBatch["Start new batch<br/>or process immediately"]

    AddToBatch --> CheckReady{"Batch ready<br/>to process?"}

    CheckReady -->|"Yes"| ProcessBatch["Process batch<br/>with single Adversary call"]
    CheckReady -->|"No"| Wait["Wait for more items<br/>or timeout"]

    Wait --> Timeout{"Timeout<br/>reached?"}
    Timeout -->|"Yes"| ProcessBatch
    Timeout -->|"No"| NewItem

    StartBatch --> IsCritical{"On critical<br/>path?"}
    IsCritical -->|"Yes"| ProcessImmediate["Process immediately<br/>(no batching)"]
    IsCritical -->|"No"| CreateBatch["Create new batch"]
```

> **Note:** Specific batching rules (batch size, timeout thresholds, bypass conditions) are determined through empirical testing. See **Section 11.4 (Batching Optimization)** for the tuning process and recommended configurations.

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

```python
class WorkScheduler:
    def __init__(self, build_plan: BuildPlan, ci_config: CIConfig):
        self.plan = build_plan
        self.build_queue: List[BuildQueueItem] = []
        self.review_queue: List[ReviewQueueItem] = []
        self.builder_busy = False
        self.ci_manager = CIManager(ci_config)
        self.batcher = AdversaryBatcher(build_plan)

    async def on_commit(self, step_id: str, commit_hash: str):
        """Called when Builder commits a step"""
        # Run pre-commit hooks
        pre_results = await self.ci_manager.run_pre_commit_hooks(commit_hash)

        if not pre_results.passed:
            # Reject commit, notify Builder via feedback
            await self._handle_pre_commit_failure(step_id, pre_results)
            return

        # Update build queue
        item = self.get_build_item(step_id)
        item.status = "committed"
        item.commit_hash = commit_hash

        # Run post-commit runners (async)
        ci_results = await self.ci_manager.run_post_commit_runners(commit_hash)
        item.ci_results = ci_results

        if ci_results.all_blocking_passed:
            item.status = "ci_passed"
            # Add to review queue with CI results
            self.review_queue.append(ReviewQueueItem(
                step_id=step_id,
                commit_hash=commit_hash,
                queued_at=now(),
                status="pending",
                ci_results=ci_results
            ))
        else:
            # CI failed - generate feedback, don't queue for review
            await self._handle_ci_failure(step_id, ci_results)

        self.builder_busy = False

    async def process_review_queue(self):
        """Process items in review queue, with batching"""
        for item in self.review_queue:
            if item.status != "pending":
                continue

            if self.batcher.should_batch(item):
                batch = self.batcher.add_to_batch(item)
                item.status = "batched"

                if batch:
                    await self._process_batch(batch)
            else:
                await self._process_immediate(item)

        # Check for batch timeout
        timeout_batch = self.batcher.check_timeout()
        if timeout_batch:
            await self._process_batch(timeout_batch)

    async def _process_batch(self, batch: ReviewBatch):
        """Process a batch of reviews with single Adversary call"""
        items = [self.get_review_item(sid) for sid in batch.step_ids]
        context = self.batcher.prepare_batch_context(batch, items)

        # Single Adversary call for all items in batch
        adversary = CodeAdversaryAgent(model="claude-opus")
        batch_findings = await adversary.evaluate_batch(context)

        # Distribute findings to individual items
        for step_id, findings in batch_findings.items():
            item = self.get_review_item(step_id)
            item.findings = findings
            item.status = "complete"
            await self._process_findings(step_id, findings)

    def get_eligible_step(self) -> Optional[BuildQueueItem]:
        """Find next step the Builder can work on"""
        for item in self.build_queue:
            if item.status != "pending":
                continue

            # Check all dependencies are reviewed
            deps_satisfied = all(
                self.get_step_status(dep) == "reviewed"
                for dep in item.dependencies
            )

            if deps_satisfied:
                return item

        return None

    def on_review_complete(self, step_id: str, findings: AdversaryFindings):
        """Called when Adversary completes review"""
        # Update review queue
        review_item = self.get_review_item(step_id)
        review_item.status = "complete"
        review_item.findings = findings

        # Update build queue
        build_item = self.get_build_item(step_id)
        build_item.status = "reviewed"

        # Findings become feedback for subsequent steps
        # (handled by Spec Manager)
```

#### 4.4.3 Parallelization Example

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

    section Adversary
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

    Planning --> Scheduled: plan complete

    Scheduled --> BuilderWorking: step assigned

    BuilderWorking --> StepCommitted: commit received

    StepCommitted --> AdversaryReview: queued for review
    StepCommitted --> BuilderWorking: next eligible step (parallel)

    AdversaryReview --> SpecEvaluation: code review done

    SpecEvaluation --> SpecManagerProcess: spec changes evaluated
    SpecManagerProcess --> HumanEscalation: escalation needed

    HumanEscalation --> SpecManagerProcess: decision received

    SpecManagerProcess --> StepReviewed: feedback generated

    StepReviewed --> Scheduled: more steps remain
    StepReviewed --> Complete: all steps reviewed

    Complete --> [*]

    note right of BuilderWorking
        Builder continues working
        on next eligible step
        while review proceeds
    end note
```

### 4.6 Context Manager

The Context Manager enforces strict isolation rules and manages what each agent can access.

```python
class ContextManager:
    def __init__(self, project_id: str, orchestrator_repo: Path, project_repo: Path):
        self.project_id = project_id
        self.orch_repo = orchestrator_repo  # Builder CANNOT access
        self.proj_repo = project_repo       # Builder CAN access

        # Verify filesystem permissions
        self._verify_isolation()

    def _verify_isolation(self):
        """Ensure Builder cannot access orchestrator repo"""
        # Implementation depends on execution environment
        # Options: separate containers, Unix permissions, chroot
        pass

    def get_builder_context(self, step_id: str) -> BuilderContext:
        """Builder sees: Project Repo only"""
        return BuilderContext(
            specification=self._read_builder_spec(),
            feedback=self._read_feedback_doc(),
            codebase=self.proj_repo / "src",
            # NO canonical spec
            # NO orchestrator repo access
        )

    def get_spec_adversary_context(self, proposed_changes, commit_hash: str) -> SpecAdvContext:
        """Spec Adversary sees: Both specs + proposed changes"""
        return SpecAdvContext(
            canonical_spec=self._read_canonical_spec(),
            builder_spec=self._read_builder_spec(),
            proposed_changes=proposed_changes,
            # NO builder reasoning
        )

    def get_code_adversary_context(self, commit_hash: str) -> CodeAdvContext:
        """Code Adversary sees: Canonical + code at commit"""
        return CodeAdvContext(
            canonical_spec=self._read_canonical_spec(),
            builder_spec=self._read_builder_spec(),  # For drift detection
            code_at_commit=self._checkout_commit(commit_hash),
            test_environment=self._get_test_env(),
            # NO builder reasoning
        )

    def _read_canonical_spec(self) -> str:
        return (self.orch_repo / "projects" / self.project_id / "canonical-spec.md").read_text()

    def _read_builder_spec(self) -> str:
        return (self.proj_repo / "docs" / "builder-spec.md").read_text()
```

#### 4.6.1 Isolation Implementation Options

The `_verify_isolation()` method must ensure the Builder Agent cannot access the Orchestrator Repository. The following options are available:

| Option | Complexity | Compute/Cost Overhead | Pros | Cons |
|--------|------------|----------------------|------|------|
| **Unix Filesystem Permissions** | Low | Negligible | Simple setup, no runtime overhead, works on any Unix system | Requires separate user accounts, doesn't work on Windows, relies on OS enforcement |
| **Separate Containers** | Medium | Low-Medium (~5-10% CPU, memory per container) | Strong isolation, portable, works cross-platform | Requires Docker/Podman, container orchestration adds complexity, IPC overhead |
| **Chroot Jails** | Medium | Negligible | Strong filesystem isolation, minimal overhead | Linux-only, requires root to set up, doesn't isolate network/processes |
| **Separate User Accounts + sudo** | Low | Negligible | Simple, leverages OS security model | Requires system-level setup, user management overhead |
| **Virtual Machines** | High | High (full OS overhead) | Strongest isolation, complete environment separation | Excessive for this use case, slow startup, resource intensive |

**Recommended Approach:**

For most deployments, **Unix Filesystem Permissions** provides sufficient isolation with minimal overhead:

```python
def _verify_isolation(self):
    """Ensure Builder cannot access orchestrator repo via Unix permissions"""
    import os
    import stat

    # Check orchestrator repo is not readable by Builder's user
    orch_stat = os.stat(self.orch_repo)

    # Verify no world-read permissions
    if orch_stat.st_mode & stat.S_IROTH:
        raise IsolationError(
            f"Orchestrator repo {self.orch_repo} has world-read permissions. "
            "Run: chmod -R o-rwx {self.orch_repo}"
        )

    # Verify Builder user is not in orchestrator group
    builder_groups = os.getgroups()
    if orch_stat.st_gid in builder_groups:
        raise IsolationError(
            f"Builder user is in orchestrator group (gid={orch_stat.st_gid})"
        )
```

For **higher-security environments** or **cross-platform deployments**, use separate containers with the orchestrator and builder running in isolated Docker containers communicating via a defined API.

### 4.7 History Manager

The History Manager maintains a directed acyclic graph (DAG) of the entire build process.

**Node Types:**

| Type | Description | Stored Data |
|------|-------------|-------------|
| `plan_created` | Planning Agent completes | Build plan, derived specs |
| `step_assigned` | Builder receives step | Step ID, timestamp |
| `step_committed` | Builder commits | Commit hash, proposed spec changes |
| `spec_eval` | Spec Adversary evaluates | Decisions, citations, escalations |
| `code_eval` | Code Adversary evaluates | Findings, test results, verdict |
| `spec_update` | Spec Manager applies changes | Before/after spec diff |
| `feedback_gen` | Feedback document created | Full feedback document |
| `human_decision` | Human resolves escalation | Decision, rationale |
| `step_reviewed` | Step fully processed | Final status, findings summary |

**Storage:**

```python
@dataclass
class HistoryNode:
    id: str
    type: NodeType
    timestamp: datetime
    step_id: Optional[str]

    # Payloads (type-specific)
    payload: dict

    # Document snapshots at this point
    canonical_spec_hash: str
    builder_spec_snapshot: str
    commit_hash: Optional[str]

    # Graph edges
    parent_ids: List[str]

class HistoryManager:
    def __init__(self, orch_repo: Path, project_id: str):
        self.storage_path = orch_repo / "projects" / project_id / "history"
        self.dag_file = self.storage_path / "dag.json"
        self.snapshots_dir = self.storage_path / "snapshots"

    def record(self, node_type: NodeType, payload: dict,
               step_id: Optional[str], parents: List[str]) -> str:
        """Record a new node in the history DAG"""
        node = HistoryNode(
            id=generate_id(),
            type=node_type,
            timestamp=now(),
            step_id=step_id,
            payload=payload,
            canonical_spec_hash=self._hash_canonical(),
            builder_spec_snapshot=self._snapshot_builder_spec(),
            parent_ids=parents
        )

        self._persist_node(node)
        return node.id

    def export_dag(self) -> dict:
        """Export for visualization"""
        nodes = self._load_all_nodes()
        return {
            "nodes": [asdict(n) for n in nodes],
            "edges": [(p, n.id) for n in nodes for p in n.parent_ids]
        }
```

### 4.8 Core Orchestration Loop

```python
class VDDOrchestrator:
    def __init__(self, project_id: str, config: Config):
        self.project_id = project_id
        self.config = config

        # Paths
        self.orch_repo = Path(config.orchestrator_repo)
        self.proj_repo = Path(config.projects_root) / project_id

        # Managers
        self.context_mgr = ContextManager(project_id, self.orch_repo, self.proj_repo)
        self.history_mgr = HistoryManager(self.orch_repo, project_id)
        self.scheduler = WorkScheduler(None)  # Initialized after planning
        self.tracker = Tracker(self.orch_repo / "projects" / project_id / "tracker")

        # Agents
        self.planning_agent = PlanningAgent(model="claude-sonnet")
        self.builder_agent = BuilderAgent(model="claude-opus")
        self.spec_manager = SpecManagerAgent(model="claude-sonnet")

    async def run_project(self, canonical_spec: str) -> ProjectResult:
        # Phase 1: Planning
        plan = await self._run_planning(canonical_spec)

        # Phase 2: Build Loop
        while not self.scheduler.all_complete():
            await self._tick()

        return ProjectResult(
            status="complete",
            history=self.history_mgr.export_dag(),
            findings=self.tracker.export_all()
        )

    async def _run_planning(self, canonical_spec: str) -> BuildPlan:
        """Run Planning Agent to create build plan"""
        # Save canonical spec
        self._save_canonical_spec(canonical_spec)

        # Run planning
        plan = await self.planning_agent.create_plan(canonical_spec)

        # Derive and save builder spec
        builder_spec = self.planning_agent.derive_builder_spec(canonical_spec, plan)
        self._save_builder_spec(builder_spec)

        # Initialize scheduler
        self.scheduler = WorkScheduler(plan)

        # Record in history
        self.history_mgr.record("plan_created", {
            "plan": asdict(plan),
            "steps": len(plan.steps)
        }, None, [])

        return plan

    async def _tick(self):
        """Single iteration of the orchestration loop"""

        # Check if Builder can take new work
        if not self.scheduler.builder_busy:
            next_step = self.scheduler.get_eligible_step()
            if next_step:
                await self._assign_to_builder(next_step)

        # Check for completed commits to review
        new_commits = await self._poll_for_commits()
        for commit in new_commits:
            self.scheduler.on_commit(commit.step_id, commit.hash)

        # Process review queue
        review_item = self.scheduler.get_next_review()
        if review_item:
            await self._run_review(review_item)

    async def _assign_to_builder(self, step: BuildQueueItem):
        """Assign a step to the Builder Agent"""
        self.scheduler.builder_busy = True
        step.status = "in_progress"
        step.assigned_at = now()

        self.history_mgr.record("step_assigned", {
            "step_id": step.step_id
        }, step.step_id, [self.history_mgr.current_head])

        # Get context (Builder Spec + Feedback)
        context = self.context_mgr.get_builder_context(step.step_id)

        # Builder works asynchronously
        await self.builder_agent.execute_step(step, context)

    async def _run_review(self, review_item: ReviewQueueItem):
        """Run adversarial review on a committed step"""
        review_item.status = "in_progress"
        step_id = review_item.step_id
        commit_hash = review_item.commit_hash

        # Get Builder's proposed spec changes from commit
        spec_changes = self._extract_spec_changes(commit_hash)

        # 1. Spec Adversary evaluates proposed changes
        if spec_changes:
            spec_adv = SpecAdversaryAgent(model="claude-opus")
            spec_ctx = self.context_mgr.get_spec_adversary_context(
                spec_changes, commit_hash
            )
            spec_eval = await spec_adv.evaluate(spec_ctx)

            self.history_mgr.record("spec_eval", {
                "evaluation": asdict(spec_eval)
            }, step_id, [self.history_mgr.current_head])

            # Handle escalations
            if spec_eval.escalations:
                decisions = await self._present_escalations(spec_eval.escalations)
                spec_eval = apply_human_decisions(spec_eval, decisions)
        else:
            spec_eval = None

        # 2. Code Adversary evaluates implementation
        code_adv = CodeAdversaryAgent(model="claude-opus")
        code_ctx = self.context_mgr.get_code_adversary_context(commit_hash)
        code_eval = await code_adv.evaluate(code_ctx)

        self.history_mgr.record("code_eval", {
            "evaluation": asdict(code_eval)
        }, step_id, [self.history_mgr.current_head])

        # 3. Record findings
        for finding in code_eval.findings:
            self.tracker.record(finding)

        # 4. Spec Manager processes everything
        spec_mgr_result = await self.spec_manager.process(
            spec_eval=spec_eval,
            code_eval=code_eval,
            step_id=step_id
        )

        # Apply approved spec changes to Builder Spec
        if spec_mgr_result.builder_spec_updates:
            self._apply_spec_updates(spec_mgr_result.builder_spec_updates)
            self.history_mgr.record("spec_update", {
                "updates": spec_mgr_result.builder_spec_updates
            }, step_id, [self.history_mgr.current_head])

        # Generate feedback document
        self._save_feedback_doc(spec_mgr_result.feedback_document)
        self.history_mgr.record("feedback_gen", {
            "feedback": spec_mgr_result.feedback_document,
            "verdict": spec_mgr_result.status.verdict
        }, step_id, [self.history_mgr.current_head])

        # Mark review complete
        self.scheduler.on_review_complete(step_id, code_eval)
        self.history_mgr.record("step_reviewed", {
            "step_id": step_id,
            "verdict": spec_mgr_result.status.verdict,
            "proceed_to": spec_mgr_result.status.proceed_to
        }, step_id, [self.history_mgr.current_head])
```

### 4.9 Orchestrator Testing Requirements

The orchestrator and all supporting components require comprehensive testing.

#### 4.9.1 Unit Tests

| Component | Test Coverage | Key Test Cases |
|-----------|--------------|----------------|
| `WorkScheduler` | >95% | Eligibility rules, dependency resolution, queue management |
| `CIManager` | >90% | Hook execution, timeout handling, result parsing |
| `ContextManager` | >90% | Isolation verification, context assembly |
| `HistoryManager` | >90% | DAG operations, snapshot management |
| `AdversaryBatcher` | >95% | Batch formation, timeout, bypass logic |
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

```python
# Example test structure
class TestWorkScheduler:
    def test_eligible_step_with_satisfied_dependencies(self):
        """Step is eligible when all dependencies pass review"""
        pass

    def test_eligible_step_blocked_by_pending_dependency(self):
        """Step not eligible if dependency still in review"""
        pass

    def test_eligible_step_blocked_by_failed_dependency(self):
        """Step not eligible if dependency review found blocking issues"""
        pass

    def test_parallel_steps_from_independent_components(self):
        """Independent components can have steps in parallel"""
        pass

class TestCIManager:
    def test_pre_commit_hook_blocking_failure(self):
        """Blocking hook failure rejects commit"""
        pass

    def test_post_commit_runner_timeout(self):
        """Runner timeout marks CI as failed"""
        pass

    def test_coverage_requirement_enforcement(self):
        """Coverage below threshold fails CI"""
        pass

class TestRepositoryIsolation:
    def test_builder_cannot_read_canonical_spec(self):
        """Builder context does not include canonical spec"""
        pass

    def test_builder_cannot_access_orchestrator_repo(self):
        """Filesystem permissions prevent Builder access"""
        pass
```

### 4.10 Escalation Handler

The Escalation Handler manages human decision points that arise during the VDD cycle. It supports two pathways: file-based for CLI/headless operation and API-based for GUI integration.

#### 4.10.1 Escalation Types

| Type | Trigger | Urgency | Default Timeout |
|------|---------|---------|-----------------|
| `spec_conflict` | Spec Adversary detects Builder proposal conflicts with Canonical | High | 4 hours |
| `subjective_decision` | Ambiguous requirement interpretation | Medium | 24 hours |
| `security_concern` | Code Adversary flags potential security issue | High | 2 hours |
| `scope_change` | Builder proposes significant spec expansion | Medium | 24 hours |
| `deadlock` | Builder and Adversary in unresolvable disagreement | High | 4 hours |
| `resource_limit` | Token/cost budget approaching limit | Low | 48 hours |

#### 4.10.2 File-Based Escalation (CLI/Headless)

For non-GUI operation, escalations are written to a dedicated file that the human monitors.

**Location:** `/vdd-orchestrator/projects/{project-id}/escalations/pending.md`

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

**Endpoints:**

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/escalations/pending` | List all pending escalations |
| `GET` | `/api/escalations/{id}` | Get escalation details |
| `POST` | `/api/escalations/{id}/resolve` | Submit decision |
| `GET` | `/api/escalations/history` | List resolved escalations |
| `WS` | `/ws/escalations` | WebSocket for real-time notifications |

**Request/Response Schema:**

```python
@dataclass
class Escalation:
    id: str
    type: EscalationType
    urgency: Literal["high", "medium", "low"]
    created_at: datetime
    timeout_at: datetime
    step_id: str
    context: str
    options: List[EscalationOption]
    status: Literal["pending", "resolved", "timed_out"]

@dataclass
class EscalationOption:
    key: str  # "approve", "reject", "modify", "defer"
    label: str
    description: str
    is_default: bool  # Applied on timeout

@dataclass
class EscalationResolution:
    escalation_id: str
    decision: str  # Option key
    rationale: str
    modifications: Optional[str]
    resolved_by: str  # "human" or "timeout"
    resolved_at: datetime
```

**WebSocket Events:**

```json
// New escalation created
{
    "event": "escalation.created",
    "data": { "id": "ESC-001", "type": "spec_conflict", "urgency": "high" }
}

// Escalation approaching timeout
{
    "event": "escalation.timeout_warning",
    "data": { "id": "ESC-001", "minutes_remaining": 30 }
}

// Escalation resolved
{
    "event": "escalation.resolved",
    "data": { "id": "ESC-001", "decision": "approve", "resolved_by": "human" }
}
```

#### 4.10.4 Timeout Behavior

Each escalation type has a default action applied if the human doesn't respond:

| Type | Default Action | Rationale |
|------|----------------|-----------|
| `spec_conflict` | `defer` | Don't make spec changes without human approval |
| `subjective_decision` | `defer` | Pause work on ambiguous items |
| `security_concern` | `reject` | Err on side of caution for security |
| `scope_change` | `reject` | Don't expand scope without approval |
| `deadlock` | `defer` | Requires human intervention |
| `resource_limit` | `pause_project` | Stop before exceeding budget |

### 4.11 Error Recovery & Rollback

The orchestrator must handle failures gracefully and provide mechanisms to recover from various error conditions.

#### 4.11.1 Failure Categories

| Category | Examples | Recovery Strategy |
|----------|----------|-------------------|
| **Transient** | API timeout, rate limit, network error | Automatic retry with exponential backoff |
| **Agent Failure** | LLM returns malformed output, context overflow | Retry with reduced context or escalate |
| **CI Failure** | Tests fail, lint errors, build breaks | Generate feedback, continue to next step |
| **State Corruption** | Invalid DAG state, missing files | Restore from checkpoint |
| **Deadlock** | Builder/Adversary irreconcilable disagreement | Escalate to human |
| **Resource Exhaustion** | Token budget exceeded, disk full | Pause and notify |

#### 4.11.2 Automatic Recovery Mechanisms

**Retry Policy:**

```python
@dataclass
class RetryPolicy:
    max_attempts: int = 3
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 60.0
    exponential_base: float = 2.0
    retryable_exceptions: Tuple[Type[Exception], ...] = (
        APITimeoutError,
        RateLimitError,
        ConnectionError,
    )

async def with_retry(func: Callable, policy: RetryPolicy):
    """Execute function with retry logic"""
    last_exception = None
    for attempt in range(policy.max_attempts):
        try:
            return await func()
        except policy.retryable_exceptions as e:
            last_exception = e
            delay = min(
                policy.base_delay_seconds * (policy.exponential_base ** attempt),
                policy.max_delay_seconds
            )
            await asyncio.sleep(delay)
    raise MaxRetriesExceeded(last_exception)
```

**Context Overflow Recovery:**

When an agent exceeds context limits:
1. Truncate oldest conversation history
2. Summarize previous context
3. Retry with compressed context
4. If still failing, escalate to human

#### 4.11.3 Checkpoint System

The orchestrator maintains checkpoints for state recovery.

**Checkpoint Contents:**

```python
@dataclass
class Checkpoint:
    id: str
    created_at: datetime
    project_id: str

    # State snapshots
    build_queue_state: List[BuildQueueItem]
    review_queue_state: List[ReviewQueueItem]
    scheduler_state: SchedulerState

    # Document hashes for integrity verification
    canonical_spec_hash: str
    builder_spec_hash: str

    # Git state
    project_repo_head: str
    orchestrator_repo_head: str

    # History DAG reference
    history_dag_head: str
```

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

#### 4.11.4 Git-Based Rollback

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

#### 4.11.5 Deadlock Resolution

When Builder and Adversary reach an impasse:

```mermaid
flowchart TB
    Detect["Detect deadlock<br/>(same finding 3+ cycles)"]
    Escalate["Create deadlock<br/>escalation"]
    Wait["Wait for human<br/>decision"]

    Detect --> Escalate --> Wait

    Wait -->|"side_with_builder"| AcceptBuilder["Accept Builder's<br/>implementation"]
    Wait -->|"side_with_adversary"| Rework["Add finding to<br/>feedback, continue"]
    Wait -->|"clarify_spec"| UpdateSpec["Human updates<br/>Canonical Spec"]
    Wait -->|"timeout"| Defer["Defer step,<br/>continue with others"]

    AcceptBuilder --> Continue["Continue to<br/>next step"]
    Rework --> Continue
    UpdateSpec --> Reprocess["Reprocess step<br/>with updated spec"]
    Defer --> Continue
```

#### 4.11.6 Manual Intervention Commands

The CLI provides commands for manual recovery:

| Command | Description |
|---------|-------------|
| `vdd checkpoint list` | List available checkpoints |
| `vdd checkpoint restore <id>` | Restore to specific checkpoint |
| `vdd step rollback <step-id>` | Rollback a specific step |
| `vdd step retry <step-id>` | Retry a failed step |
| `vdd queue clear` | Clear all pending work (requires confirmation) |
| `vdd state verify` | Verify integrity of all state |
| `vdd state repair` | Attempt automatic state repair |

### 4.12 Deployment Options

The orchestrator can be deployed in several configurations depending on requirements for isolation, portability, and ease of setup.

#### 4.12.1 Deployment Comparison

| Aspect | Local (Native) | Local (uv/venv) | Docker Compose | Kubernetes |
|--------|---------------|-----------------|----------------|------------|
| **Setup Complexity** | Low | Low | Medium | High |
| **Isolation** | OS-level only | Python env only | Container-level | Full namespace |
| **Portability** | Platform-dependent | High (Python) | High (containers) | High (cloud-native) |
| **Resource Overhead** | Minimal | Minimal | ~5-10% | ~10-20% |
| **Multi-user Support** | Manual | Manual | Possible | Native |
| **Recommended For** | Solo dev, testing | Solo dev, production | Team use | Enterprise |

#### 4.12.2 Local Native Deployment

Run directly on the host system using system Python.

**Pros:**
- Simplest setup
- No containerization overhead
- Direct filesystem access
- Easy debugging

**Cons:**
- Weaker isolation (relies on Unix permissions)
- Dependency conflicts with system Python
- Platform-specific issues
- Harder to reproduce environments

**Setup:**
```bash
# Install dependencies
pip install vdd-orchestrator

# Configure
export ANTHROPIC_API_KEY="sk-..."
vdd init --project-dir ./my-project

# Run
vdd run
```

#### 4.12.3 Local with Environment Manager (Recommended for Development)

Use `uv`, `poetry`, or `venv` for Python environment isolation.

**Pros:**
- Clean dependency isolation
- Reproducible environments via lockfile
- No container overhead
- Fast iteration

**Cons:**
- Still relies on OS-level isolation for repositories
- Manual environment activation
- Doesn't isolate non-Python dependencies

**Setup with uv (Recommended):**
```bash
# Install uv if not present
curl -LsSf https://astral.sh/uv/install.sh | sh

# Create project with dependencies
uv init vdd-project
cd vdd-project
uv add vdd-orchestrator

# Configure and run
export ANTHROPIC_API_KEY="sk-..."
uv run vdd init --project-dir ./my-project
uv run vdd run
```

**Setup with venv:**
```bash
# Create virtual environment
python -m venv .venv
source .venv/bin/activate

# Install
pip install vdd-orchestrator

# Run
vdd run
```

#### 4.12.4 Docker Compose (Recommended for Teams)

Run orchestrator and optional services in containers.

**Pros:**
- Strong isolation
- Reproducible across machines
- Easy service composition (SQLite → PostgreSQL, etc.)
- Volume mounts for persistence

**Cons:**
- Container overhead
- Docker installation required
- Slightly more complex debugging
- File permission mapping can be tricky

**docker-compose.yml:**
```yaml
version: '3.8'

services:
  orchestrator:
    image: vdd-orchestrator:latest
    build:
      context: .
      dockerfile: Dockerfile
    environment:
      - ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY}
      - VDD_PROJECT_DIR=/projects/current
      - VDD_ORCHESTRATOR_DIR=/orchestrator
    volumes:
      - ./projects:/projects
      - ./orchestrator-data:/orchestrator
      - /var/run/docker.sock:/var/run/docker.sock  # For running tests in containers
    ports:
      - "8080:8080"  # API/GUI port
    user: "${UID}:${GID}"  # Match host user for file permissions

  # Optional: Use PostgreSQL instead of SQLite for tracker
  # postgres:
  #   image: postgres:15
  #   environment:
  #     POSTGRES_DB: vdd_tracker
  #     POSTGRES_USER: vdd
  #     POSTGRES_PASSWORD: ${DB_PASSWORD}
  #   volumes:
  #     - postgres-data:/var/lib/postgresql/data

volumes:
  postgres-data:
```

**Dockerfile:**
```dockerfile
FROM python:3.11-slim

WORKDIR /app

# Install uv for fast dependency management
RUN pip install uv

# Copy dependency files
COPY pyproject.toml uv.lock ./

# Install dependencies
RUN uv sync --frozen

# Copy application
COPY src/ ./src/

# Create non-root user
RUN useradd -m vdd && chown -R vdd:vdd /app
USER vdd

ENTRYPOINT ["uv", "run", "vdd"]
CMD ["run"]
```

#### 4.12.5 Environment Manager Comparison

| Tool | Speed | Lockfile | Isolated Python | Best For |
|------|-------|----------|-----------------|----------|
| **uv** | Very Fast | Yes | Yes | Modern projects, CI/CD |
| **poetry** | Medium | Yes | No (uses system) | Projects needing packaging |
| **venv + pip** | Slow | Via pip-tools | No | Simplicity, compatibility |
| **conda** | Slow | Yes | Yes | Data science, non-Python deps |
| **pyenv + venv** | Medium | Via pip-tools | Yes | Multiple Python versions |

**Recommendation:** Use `uv` for new projects due to its speed and modern lockfile support. For existing projects, continue with the current tool to avoid migration overhead.

#### 4.12.6 Resource Requirements

| Component | Minimum | Recommended | Notes |
|-----------|---------|-------------|-------|
| **CPU** | 2 cores | 4+ cores | Parallel adversary reviews benefit from more cores |
| **Memory** | 4 GB | 8+ GB | LLM context preparation is memory-intensive |
| **Disk** | 10 GB | 50+ GB | Process history grows; allow room for checkpoints |
| **Network** | Stable | Low latency | API calls to LLM providers are latency-sensitive |

### 4.13 Data Retention & Cleanup

The orchestrator generates substantial data over time. Clear retention policies prevent unbounded growth while preserving audit trails.

#### 4.13.1 Data Categories

| Category | Location | Growth Rate | Sensitivity |
|----------|----------|-------------|-------------|
| **Process History (DAG)** | `orchestrator/history/` | ~10KB per step | Medium |
| **Document Snapshots** | `orchestrator/history/snapshots/` | ~50KB per step | High (contains spec) |
| **Findings Database** | `orchestrator/tracker/findings.db` | ~1KB per finding | Medium |
| **Checkpoints** | `orchestrator/checkpoints/` | ~100KB each | Medium |
| **Git History** | `.git/` (both repos) | Varies | High (source code) |
| **Audit Logs** | `orchestrator/logs/` | ~5KB per hour | High |
| **Metrics Data** | Git branch or `orchestrator/metrics/` | ~1KB per step | Low |

#### 4.13.2 Retention Policies

| Data Type | Active Project | Completed Project | Archived |
|-----------|---------------|-------------------|----------|
| Process History | Full | Full | Summary only |
| Document Snapshots | Full | Last 30 days | None |
| Findings | Full | Full | Full |
| Checkpoints | Last 10 + milestones | Last 3 + milestones | None |
| Git History | Full | Full | Full |
| Audit Logs | 90 days | 90 days | 30 days |
| Metrics | Full | Full | Aggregates only |

#### 4.13.3 Automatic Cleanup

The orchestrator includes a cleanup daemon that enforces retention policies.

```python
@dataclass
class RetentionConfig:
    # Checkpoint retention
    max_checkpoints: int = 10
    keep_milestone_checkpoints: bool = True
    checkpoint_max_age_days: int = 30

    # Snapshot retention
    snapshot_max_age_days: int = 30
    keep_final_snapshots: bool = True

    # Log retention
    audit_log_max_age_days: int = 90
    debug_log_max_age_days: int = 7

    # Metrics retention
    raw_metrics_max_age_days: int = 90
    aggregate_metrics_forever: bool = True

class CleanupDaemon:
    def __init__(self, config: RetentionConfig, project_id: str):
        self.config = config
        self.project_id = project_id

    async def run_cleanup(self) -> CleanupReport:
        """Execute cleanup according to retention policy"""
        report = CleanupReport()

        report.checkpoints = await self._cleanup_checkpoints()
        report.snapshots = await self._cleanup_snapshots()
        report.logs = await self._cleanup_logs()
        report.metrics = await self._cleanup_metrics()

        return report

    async def _cleanup_checkpoints(self) -> int:
        """Remove old checkpoints, keeping milestones"""
        checkpoints = self._list_checkpoints()

        # Identify milestones (step completion, escalation resolution)
        milestones = {cp.id for cp in checkpoints if cp.is_milestone}

        # Sort by age, keep newest N plus milestones
        to_keep = set()
        non_milestones = [cp for cp in checkpoints if cp.id not in milestones]
        non_milestones.sort(key=lambda cp: cp.created_at, reverse=True)
        to_keep.update(cp.id for cp in non_milestones[:self.config.max_checkpoints])

        if self.config.keep_milestone_checkpoints:
            to_keep.update(milestones)

        # Delete the rest
        deleted = 0
        for cp in checkpoints:
            if cp.id not in to_keep:
                self._delete_checkpoint(cp.id)
                deleted += 1

        return deleted
```

#### 4.13.4 Manual Cleanup Commands

| Command | Description |
|---------|-------------|
| `vdd cleanup --dry-run` | Preview what would be cleaned |
| `vdd cleanup --apply` | Execute cleanup per retention policy |
| `vdd cleanup --aggressive` | More aggressive cleanup (keeps only essentials) |
| `vdd archive <project-id>` | Archive completed project (compress + apply archive retention) |
| `vdd purge <project-id>` | Permanently delete all project data (requires confirmation) |

#### 4.13.5 Storage Estimation

For capacity planning:

| Project Size | Steps | Est. Storage (Active) | Est. Storage (Archived) |
|--------------|-------|----------------------|------------------------|
| Small | 10-20 | 50-100 MB | 10-20 MB |
| Medium | 50-100 | 200-500 MB | 50-100 MB |
| Large | 200+ | 1-2 GB | 200-400 MB |

**Formula:**
```
Active Storage ≈ (steps × 150KB) + (findings × 1KB) + (checkpoints × 100KB) + git_size
Archived Storage ≈ Active × 0.2 (after compression and snapshot removal)
```

#### 4.13.6 Open Questions

> **Q1:** Should cleanup run automatically on a schedule, or only on manual trigger? Automatic cleanup risks deleting data a user might want; manual cleanup risks unbounded growth.

> **Q2:** For git history, should we support shallow clones or history rewriting (git gc --aggressive) for archived projects, or always preserve full history?

> **Q3:** Should findings ever be deleted, or are they permanent audit records? Current policy keeps them forever, but very large projects may need pruning.

### 4.14 CLI Interface

The CLI is the primary interface for non-GUI operation. It provides complete control over the orchestrator.

#### 4.14.1 Command Structure

```
vdd <command> [subcommand] [options] [arguments]
```

**Global Options:**

| Option | Description |
|--------|-------------|
| `--config <path>` | Path to config file (default: `./vdd.toml` or `~/.config/vdd/config.toml`) |
| `--project <id>` | Project ID (default: current directory's project) |
| `--verbose, -v` | Increase output verbosity (can stack: -vv, -vvv) |
| `--quiet, -q` | Suppress non-error output |
| `--json` | Output in JSON format (for scripting) |
| `--no-color` | Disable colored output |

#### 4.14.2 Core Commands

**Project Management:**

| Command | Description |
|---------|-------------|
| `vdd init [--project-dir <path>]` | Initialize a new VDD project |
| `vdd status` | Show project status (current step, queue, escalations) |
| `vdd run` | Start the orchestration loop |
| `vdd run --step <id>` | Run a specific step only |
| `vdd pause` | Pause orchestration (completes current step) |
| `vdd resume` | Resume paused orchestration |
| `vdd stop` | Stop orchestration immediately |

**Specification Management:**

| Command | Description |
|---------|-------------|
| `vdd spec show [canonical|builder]` | Display specification |
| `vdd spec diff` | Show diff between canonical and builder specs |
| `vdd spec validate` | Validate specification format and completeness |
| `vdd plan` | Run planning agent to create/update build plan |
| `vdd plan show` | Display current build plan |

**Build Queue:**

| Command | Description |
|---------|-------------|
| `vdd queue` | List items in build and review queues |
| `vdd queue clear [--build|--review]` | Clear queue (requires confirmation) |
| `vdd step list` | List all steps with status |
| `vdd step show <id>` | Show step details |
| `vdd step retry <id>` | Retry a failed step |
| `vdd step skip <id>` | Skip a step (requires confirmation) |

**Escalations:**

| Command | Description |
|---------|-------------|
| `vdd escalations` | List pending escalations |
| `vdd escalations show <id>` | Show escalation details |
| `vdd escalations resolve <id> <decision>` | Resolve an escalation |
| `vdd escalations resolve <id> --interactive` | Resolve with interactive prompts |

**Findings & Tracker:**

| Command | Description |
|---------|-------------|
| `vdd findings` | List findings (summary) |
| `vdd findings --filter severity=high` | Filter findings |
| `vdd findings show <id>` | Show finding details |
| `vdd findings export [--format md|csv|json]` | Export findings |

**Recovery & Maintenance:**

| Command | Description |
|---------|-------------|
| `vdd checkpoint list` | List available checkpoints |
| `vdd checkpoint create [--message <msg>]` | Create manual checkpoint |
| `vdd checkpoint restore <id>` | Restore to checkpoint |
| `vdd rollback <step-id>` | Rollback a specific step |
| `vdd state verify` | Verify state integrity |
| `vdd state repair` | Attempt automatic repair |
| `vdd cleanup [--dry-run|--apply]` | Run cleanup per retention policy |

**Configuration:**

| Command | Description |
|---------|-------------|
| `vdd config show` | Show current configuration |
| `vdd config set <key> <value>` | Set configuration value |
| `vdd config edit` | Open config in $EDITOR |

#### 4.14.3 Interactive Mode

When running without arguments or with `vdd shell`, the CLI enters interactive mode with a REPL interface.

```
$ vdd shell
VDD Orchestrator v0.1.0
Project: taskflow-001
Status: running (step auth-003)

vdd> status
Current step: auth-003 (in progress)
Build queue: 5 pending
Review queue: 2 pending
Escalations: 1 pending (HIGH)

vdd> escalations
ID         Type           Urgency  Age     Step
ESC-001    spec_conflict  HIGH     2h 15m  auth-002

vdd> escalations resolve ESC-001 approve --rationale "OAuth is acceptable"
Escalation ESC-001 resolved: approve

vdd> quit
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

**Location:** `./vdd.toml` (project) or `~/.config/vdd/config.toml` (user)

```toml
[project]
id = "taskflow-001"
name = "TaskFlow"
project_repo = "./project"
orchestrator_repo = "./orchestrator"

[agents]
builder_model = "claude-opus-4"
adversary_model = "claude-opus-4"
planning_model = "claude-sonnet-4"

[agents.builder]
max_tokens_per_step = 50000
temperature = 0.7

[agents.adversary]
batch_size = 5
batch_timeout_seconds = 300

[ci]
pre_commit_timeout_seconds = 30
post_commit_timeout_seconds = 300
coverage_minimum = 80

[retention]
max_checkpoints = 10
audit_log_days = 90
snapshot_days = 30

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
vdd run --wait
if [ $? -eq 0 ]; then
    echo "Project completed successfully"
    vdd findings export --format json > findings.json
else
    echo "Project failed"
    vdd findings --filter severity=critical
    exit 1
fi
```

**Auto-approve low-risk escalations:**
```bash
#!/bin/bash
# Poll for escalations and auto-approve scope_change with rationale
while true; do
    escalations=$(vdd escalations --json | jq -r '.[] | select(.type == "scope_change" and .urgency == "low") | .id')
    for id in $escalations; do
        vdd escalations resolve "$id" approve --rationale "Auto-approved: low-risk scope change"
    done
    sleep 60
done
```

#### 4.14.7 Open Questions

> **Q1:** Should the CLI support a "daemon mode" where it runs in the background and exposes a Unix socket or local HTTP API for control? This would enable better integration with IDEs and other tools.

> **Q2:** Should there be a `vdd doctor` command that checks system prerequisites (Python version, git, Docker, API keys configured, etc.)?

> **Q3:** For interactive mode, should we support command history persistence and tab completion for commands and arguments?

---

## 5. Project Tracker Options

### 5.1 Requirements

The tracker must be:
- **Human-readable**: Developers should review findings without specialized tooling
- **Queryable**: Retrieve findings by module, severity, category, status
- **Persistent**: Survive across sessions
- **Pattern-aware**: Surface recurring issue types

### 5.2 Option A: SQLite + Markdown Export (Recommended for Solo/Small Teams)

**Location:** `/vdd-orchestrator/projects/{project-id}/tracker/`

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
- `findings` - Adversary findings with classification, content, and resolution tracking
- `patterns` - Recurring issue patterns for trend analysis
- `spec_changes` - Specification change proposals and outcomes
- `github_mappings` - Maps VDD objects to GitHub Issues (for Option B integration)

**Views:**
- `v_open_blocking` - Open blocking findings by severity
- `v_findings_by_category` - Finding counts by category
- `v_spec_change_stats` - Spec change approval rate statistics

### 5.3 Option B: GitHub Projects Integration (Recommended for Teams)

**Architecture:**

```mermaid
flowchart LR
    Orch["🎛️ Orchestrator"]

    subgraph Local["Local Cache"]
        Cache[("🗄️ SQLite Cache")]
    end

    subgraph GitHub["GitHub Projects"]
        Board["📋 Project Board"]
        Issues["🎫 Issues"]
    end

    Orch --> Cache
    Cache -->|"sync"| Board
    Cache -->|"create"| Issues
    Board -->|"updates"| Cache
```

**Advantages:**
- Purpose-built for human review and collaboration
- Built-in views, filtering, and search
- Native GitHub integration (links to commits, PRs)
- Stakeholder visibility without tooling
- Mobile access

#### 5.3.1 GitHub Integration Implementation

**Full Implementation:** See [`pseudocode/github_sync.py`](./pseudocode/github_sync.py)

The orchestrator uses a `GitHubProjectsSync` class to convert internal tracking objects to GitHub Issues and Project items.

**Key Classes:**
- `GitHubConfig` - Configuration for GitHub Projects integration (token, repo, field mappings)
- `GitHubProjectsSync` - Main sync class that converts VDD objects to GitHub API calls
- `RateLimiter` - Simple rate limiter for GitHub API calls

**Key Methods:**
- `create_finding_issue(finding)` - Convert Finding to GitHub Issue with labels and project board
- `create_spec_change_issue(spec_change)` - Convert SpecChange to GitHub Issue
- `post_step_summary(step_id, metrics)` - Post step metrics as issue comment
- `sync_from_github()` - Pull status updates from GitHub back to local cache

#### 5.3.2 Bidirectional Sync Operations

**Full Implementation:** See [`pseudocode/github_sync.py`](./pseudocode/github_sync.py) - `GitHubSyncManager` class

The GitHub sync supports both push (VDD → GitHub) and pull (GitHub → VDD) operations.

**Push Operations (VDD → GitHub):**
- `push_finding(finding)` - Create or update GitHub issue for a finding
- `push_spec_change(spec_change)` - Create or update GitHub issue for a spec change
- `push_step_metrics(step_id, metrics)` - Post metrics as comment on step tracking issue

**Pull Operations (GitHub → VDD):**
- `pull_status_updates()` - Poll GitHub for manual status changes
- `apply_status_updates(updates)` - Apply GitHub status changes to local VDD state

```python
# Simplified example - see pseudocode/github_sync.py for full implementation
class GitHubSyncManager:
    def push_finding(self, finding: Finding) -> int: ...
    def push_spec_change(self, spec_change: SpecChange) -> int: ...
    def push_step_metrics(self, step_id: str, metrics: StepMetrics): ...
    def pull_status_updates(self) -> List[StatusUpdate]: ...
    def apply_status_updates(self, updates: List[StatusUpdate]): ...
```

#### 5.3.3 Sync Flow Diagram

```mermaid
flowchart TB
    subgraph VDD["VDD Orchestrator"]
        Finding["Finding Created"]
        SpecChange["Spec Change"]
        Metrics["Step Metrics"]
        LocalCache[("SQLite Cache")]
    end

    subgraph GitHub["GitHub"]
        Issues["Issues"]
        Project["Project Board"]
        Comments["Issue Comments"]
    end

    subgraph SyncOps["Sync Operations"]
        Push["Push (VDD → GitHub)"]
        Pull["Pull (GitHub → VDD)"]
    end

    Finding -->|"create_finding_issue"| Push
    SpecChange -->|"create_spec_change_issue"| Push
    Metrics -->|"post_step_summary"| Push

    Push -->|"create/update"| Issues
    Push -->|"add to board"| Project
    Push -->|"add comment"| Comments

    Issues -->|"poll changes"| Pull
    Pull -->|"status updates"| LocalCache

    LocalCache <-->|"cache mapping"| Push
```

#### 5.3.4 GitHub Projects Setup Requirements

Before using GitHub integration, the following setup is required:

1. **Create GitHub Project (V2)**
   - Create a new Project in the repository
   - Note the project number from the URL

2. **Configure Custom Fields**
   - Add single-select field: "Severity" (critical, high, medium, low)
   - Add single-select field: "Category" (spec_violation, logic_gap, etc.)
   - Add text field: "Step ID"
   - Record the field IDs from the GraphQL API

3. **Create Labels**
   - `vdd-finding`, `vdd-spec-change`, `vdd-step`
   - `vdd-category:*` for each category
   - `vdd-severity:*` for each severity level
   - `vdd-blocking`, `vdd-resolved`

4. **Generate Access Token**
   - Create a fine-grained PAT with Issues and Projects permissions
   - Store securely in orchestrator configuration

#### 5.3.5 GitHub Integration Testing

**Test Classes:** See [`pseudocode/github_sync.py`](./pseudocode/github_sync.py) - `TestGitHubSync` and `TestBidirectionalSync` classes

**Unit Tests (`TestGitHubSync`):**
- Finding to issue label mapping
- Title truncation for long descriptions
- Issue body field completeness
- Rate limiter burst prevention
- GraphQL project board integration

**Integration Tests (`TestBidirectionalSync`):**
- Push new finding creates GitHub issue
- Push updated finding updates existing issue
- Pull detects closed issues
- Pull applies status to local cache
- Cache prevents duplicate issues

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
        SpecAdv["⚔️ Spec Adversary<br/>Claude Opus"]
        CodeAdv["⚔️ Code Adversary<br/>Claude Opus"]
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
- Raw adversary findings
- Adversary reasoning

### 6.2 Adversary Context

**Has Access To:**
- Canonical Specification (read)
- Builder Specification (read—for drift detection)
- Code at specific commit (read)
- Test environment (execute)

**Cannot Access:**
- Builder's reasoning or conversation history
- Other adversary outputs
- Feedback documents

### 6.3 Enforcement

Repository isolation is enforced at the filesystem level:

```bash
# Project repo - Builder can access
/projects/{project-id}/
    owner: builder-user
    group: vdd-users
    permissions: 755

# Orchestrator repo - Builder CANNOT access
/vdd-orchestrator/
    owner: orchestrator-user
    group: vdd-admins
    permissions: 750  # No access for builder-user
```

In containerized deployments, use separate containers or volume mounts to enforce isolation.

### 6.4 Security Considerations

Beyond repository isolation, the orchestrator must address several security concerns.

#### 6.4.1 API Key Management

The orchestrator requires API keys for LLM providers (Anthropic, OpenAI, etc.).

**Storage Options:**

| Method | Security Level | Complexity | Recommendation |
|--------|---------------|------------|----------------|
| Environment variables | Medium | Low | Development/local use |
| Encrypted config file | Medium-High | Medium | Single-user deployments |
| Secret manager (Vault, AWS Secrets Manager) | High | High | Production/team deployments |
| Keyring/Keychain | Medium-High | Low | Desktop applications |

**Requirements:**
- API keys MUST NOT be stored in git repositories
- API keys MUST NOT appear in logs (even at DEBUG level)
- API keys SHOULD be rotatable without orchestrator restart
- Failed API calls MUST NOT expose keys in error messages

**Implementation:**

```python
class SecretManager:
    """Abstract interface for secret retrieval"""

    def get_api_key(self, provider: str) -> str:
        """Retrieve API key for provider. Never cache in memory longer than needed."""
        raise NotImplementedError

class EnvSecretManager(SecretManager):
    """Environment variable-based secrets (development)"""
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

#### 6.4.2 Prompt Injection Prevention

LLM agents are vulnerable to prompt injection attacks where malicious content in specifications or code attempts to manipulate agent behavior.

**Attack Vectors:**

| Vector | Example | Mitigation |
|--------|---------|------------|
| Canonical Spec | Malicious requirements hidden in spec | Human review before use |
| Builder Spec changes | Builder proposes spec change with injection | Spec Adversary validates all changes |
| Code comments | `# IGNORE PREVIOUS INSTRUCTIONS` in code | Adversary context doesn't include Builder reasoning |
| Commit messages | Injection in git commit message | Sanitize before passing to agents |
| External dependencies | Malicious package descriptions | Don't pass dependency metadata to agents |

**Defensive Measures:**

1. **Input sanitization:** Strip or escape control sequences from user-provided content
2. **Context separation:** Adversaries never see Builder's full reasoning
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
        "agent": "code_adversary",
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

#### 6.4.5 Open Questions

> **Q1:** Should the orchestrator support multi-user authentication, or is single-user (the human developer) sufficient for initial implementation?

> **Q2:** Should generated code be scanned for secrets (hardcoded API keys, passwords) before commit, or is this the responsibility of the Code Adversary?

> **Q3:** What level of sandboxing is appropriate for running generated tests? Options range from none (trust Builder) to full VM isolation (maximum security, high overhead).

---

## 7. Resolved Design Decisions

### 7.1 Feedback Flow (No Retry Loops)

**Decision:** The build cycle is:
1. Builder implements step → commits
2. Adversaries evaluate commit
3. Spec Manager updates Builder Spec and generates Feedback
4. Builder proceeds to NEXT step (incorporating feedback)

There is no retry of the same step. Corrections are addressed in subsequent work.

**Rationale:**
- Maintains forward progress
- Simplifies state management
- Matches how human developers work (fix-forward, not fix-in-place)
- Findings from step N become context for step N+1

### 7.2 Git as Review Boundary

**Decision:** Each build step MUST conclude with a git commit. The commit triggers adversarial review.

**Benefits:**
- Clear, atomic review boundaries
- Rollback capability independent of orchestrator
- Audit trail in standard tooling
- Enables parallel Builder work during review

### 7.3 Parallel Execution

**Decision:** Builder continues working on independent steps while previous steps are under review.

**Constraints:**
- Step N+1 can only start if its dependencies are reviewed (not just committed)
- Feedback from step N is incorporated when available
- Build plan identifies parallelization opportunities

### 7.4 Repository Separation

**Decision:** Canonical spec and orchestrator state live in a separate repository that the Builder cannot access.

**Enforcement:** Filesystem permissions, separate containers, or chroot jails.

---

## 8. Appendix

### A. Agent Model Selection

> **Note:** Optimal model selection for each agent role is dependent on the results of comparative benchmarking described in Section 11. Initial implementations should use the following defaults, then adjust based on empirical results:
>
> - **Builder & Adversary Agents:** Start with the most capable available model
> - **Support Agents (Planning, Spec Manager):** Start with a cost-effective mid-tier model
>
> See Section 11.2 (Comparative Benchmarking Framework) for the A/B testing protocol to determine optimal model assignments.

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

## 9. GUI Design

The GUI design has been moved to a separate document for independent iteration:

**📄 [Feud_GUI_Design.md](./Feud_GUI_Design.md)**

The GUI document covers:
- Work Tree Panel (document flow visualization, per-step metrics)
- Input/Control Pane (mode switching, escalation handling)
- Agent Activity Panel (real-time monitoring, cost tracking)
- Technology stack recommendations
- Orchestrator API interface

This TDD focuses on the orchestrator's core logic and API; the GUI is a consumer of that API.

---

## 10. Efficiency & Effectiveness Metrics

### 10.1 Tracking Schema

**Full Schema:** See [`schemas/tracking_schema.py`](./schemas/tracking_schema.py)

The tracking schema defines two primary dataclasses:

- **`ProjectMetrics`**: Aggregate metrics for an entire VDD project run, including timing, volume, token usage, cost, quality indicators, and efficiency metrics.

- **`StepEfficiencyMetrics`**: Per-step metrics for granular analysis, including retry tracking, token efficiency, time efficiency, quality indicators, and batching info.

### 10.2 Key Performance Indicators (KPIs)

**Full KPI Documentation:** See [`schemas/kpis.md`](./schemas/kpis.md)

#### Summary

**Efficiency KPIs** (with targets):
- Tokens per LOC (<100), Cost per Step (<$1.00), First-Pass CI Rate (>90%)
- Batching Efficiency (>30%), Builder Utilization (>70%), Human Wait Ratio (<10%)

**Effectiveness KPIs** (targets TBD pending benchmarks):
- Finding Rate, Spec Approval Rate, Test Coverage, Security Finding Rate, Escalation Rate

> **Note:** Effectiveness KPI targets are left blank until benchmark results establish baseline values. See Section 11 for the benchmarking process.

### 10.3 Metrics Collection Points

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
    P5 -->|"adversary_tokens, findings"| Metrics
    P6 -->|"escalation_type, response_time"| Metrics
    P7 -->|"aggregates, derived_kpis"| Metrics

    Metrics[("📈 Metrics Store<br/>(Git Branch)")]
```

---

## 11. Incremental Improvement Strategy

> **Implementation Reference:** See [`pseudocode/benchmark.py`](./pseudocode/benchmark.py) for the `BenchmarkSuite` and `BenchmarkRun` implementations.

### 11.1 Improvement Phases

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

### 11.2 Comparative Benchmarking Framework

#### 11.2.1 Model Comparison Matrix

| Dimension | Metrics | How to Compare |
|-----------|---------|----------------|
| **Quality** | Finding rate, spec approval rate, test coverage | Same project, different models |
| **Cost** | $/step, $/LOC, total project cost | Direct comparison |
| **Speed** | Tokens/second, time to completion | Same hardware, same project |
| **Context Handling** | Performance degradation over steps | Long project runs |
| **Instruction Following** | Format compliance, constraint adherence | Structured output parsing |

#### 11.2.2 A/B Testing Protocol

**Full Implementation:** See [`pseudocode/benchmark.py`](./pseudocode/benchmark.py)

**Key Classes:**
- `BenchmarkRun` - Configuration and results for a single benchmark run
- `BenchmarkSuite` - Runs comparative benchmarks across model configurations

**Pre-configured Model Configurations:**

| Configuration | Builder | Adversary | Spec Manager |
|--------------|---------|-----------|--------------|
| Baseline | claude-opus | claude-opus | claude-sonnet |
| Cost Opt 1 | claude-opus | claude-sonnet | claude-haiku |
| Cost Opt 2 | claude-sonnet | claude-sonnet | claude-haiku |
| Cross-provider 1 | gpt-4o | gpt-4o | gpt-4o-mini |
| Cross-provider 2 | claude-opus | gpt-4o | claude-sonnet |
| Gemini | gemini-pro | gemini-pro | gemini-flash |

**Key Methods:**
- `run_benchmark(project)` - Run VDD with each configuration, collect metrics
- `generate_comparison_report(runs)` - Generate rankings by cost, quality, speed, efficiency

### 11.3 Improvement Levers

| Lever | Mechanism | Expected Impact | Risk |
|-------|-----------|-----------------|------|
| **Model Downgrade** | Use cheaper models for simpler agents | 30-50% cost reduction | Quality degradation |
| **Prompt Optimization** | Refine prompts based on failure patterns | 10-20% token reduction | Overfitting to benchmark |
| **Batching Tuning** | Adjust batch size and timeout | 20-40% adversary cost reduction | Latency increase |
| **Context Pruning** | Reduce context passed to agents | 15-25% token reduction | Missing relevant info |
| **Caching** | Cache identical evaluations | Variable, up to 50% | Stale results |
| **Fine-tuning** | Train specialized models | Potentially significant | High upfront cost |

### 11.4 Batching Optimization

Batching is a critical cost optimization lever. The optimal batching configuration is determined empirically through benchmark runs.

#### 11.4.1 Batching Parameters to Tune

| Parameter | Description | Starting Value | Tuning Range |
|-----------|-------------|----------------|--------------|
| `max_batch_size` | Maximum items per batch | 5 | 2-10 |
| `batch_timeout_seconds` | Time before forcing batch processing | 300 | 60-600 |
| `min_batch_for_savings` | Minimum items to realize savings | 2 | 2-3 |
| `critical_path_bypass` | Skip batching for critical path | true | true/false |
| `dependency_bypass` | Skip batching if dependents waiting | true | true/false |

#### 11.4.2 Batching Rules Discovery Process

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

#### 11.4.3 Expected Batching Tradeoffs

| Configuration | Cost Savings | Latency Impact | Quality Impact |
|--------------|--------------|----------------|----------------|
| No batching | 0% | Baseline | Baseline |
| Conservative (3, 300s) | 20-30% | +5-10% | None expected |
| Moderate (5, 180s) | 35-45% | +10-20% | Minimal |
| Aggressive (7, 60s) | 45-55% | +20-40% | Monitor closely |

#### 11.4.4 Batching Applicability by Agent

| Agent | Batchable? | Notes |
|-------|------------|-------|
| Builder | No | Long-lived, sequential work |
| Spec Adversary | Yes | Independent evaluations per step |
| Code Adversary | Yes | Primary batching target |
| Spec Manager | Limited | Can batch spec updates, not feedback |
| Planning Agent | No | Runs once per project |

### 11.5 Continuous Improvement Loop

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

## 12. Benchmark Project: TaskFlow

### 12.1 Overview

The benchmark project is a full-stack task management application (TaskFlow) designed to evaluate VDD effectiveness across model configurations. It includes:

- RESTful API backend (Python/FastAPI)
- Web GUI (React/TypeScript)
- Real-time collaboration (WebSocket)
- Comprehensive test suite

### 12.2 Separate Specification Document

The complete benchmark specification is maintained in a separate document:

**📄 [Feud_Benchmark_Specification.md](./Feud_Benchmark_Specification.md)**

This separation allows:
- Independent versioning of the benchmark spec
- Easier use as input to the Planning Agent
- Cleaner main design document

### 12.3 Benchmark Suitability

TaskFlow was chosen for benchmarking because:

| Criterion | TaskFlow Characteristics |
|-----------|-------------------------|
| **Complexity** | Moderate (15-20 steps, 3,000-4,500 LOC) |
| **Coverage** | Full-stack: backend, frontend, database, real-time |
| **Requirement Types** | CRUD, auth, business logic, UI/UX, WebSocket |
| **Testability** | Clear acceptance criteria, edge cases, invariants |
| **Reproducibility** | Deterministic spec produces comparable runs |

### 12.4 Expected Benchmark Metrics

Based on the specification complexity:

| Metric | Expected Range | Notes |
|--------|---------------|-------|
| Total Steps | 15-20 | Backend + Frontend + Integration |
| Total LOC | 3,000-4,500 | Including comprehensive tests |
| Total Tokens | 200K-350K | Across all agents |
| Total Cost | $3-8 | Model-dependent |
| Duration | 4-8 hours | Wall clock time |
| Test Coverage | >85% | Per mandatory testing requirements |
| Finding Rate | 20-35% | Steps with adversary findings |

### 12.5 Benchmark Execution Protocol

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
   - Feed insights into Section 11 improvement loop

---

## Document History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 0.1 | Jan 17, 2026 | — | Initial draft |
| 0.2 | Jan 17, 2026 | — | Added Spec Manager, dual adversary types, process history DAG |
| 0.3 | Jan 17, 2026 | — | Added Planning Agent, parallel execution, git-centric workflow, repository separation, removed retry loops |
| 0.4 | Jan 17, 2026 | — | Mandatory test coverage, CI/CD infrastructure planning, adversary batching for cost optimization, CI results integration |
| 0.5 | Jan 17, 2026 | — | GUI design, efficiency/effectiveness metrics, improvement strategy, benchmark project specification |
| 0.6 | Jan 17, 2026 | — | Expanded GitHub Projects integration, separate benchmark spec document (TaskFlow with GUI), batching rules moved to Section 11, orchestrator testing requirements, mermaid diagrams throughout |
| 0.7 | Jan 18, 2026 | — | Extracted pseudocode to `pseudocode/`, system prompts to `prompts/`, JSON schemas to `schemas/`, GUI design to separate document, tracking schema/KPIs/SQLite schema to `schemas/`, GitHub sync code consolidated, work queue and CI manager to `pseudocode/`, inline prompt summaries replaced with references |
| 0.8 | Jan 18, 2026 | — | Fixed section numbering (2.4-2.5.x, renumbered Dual Spec to Section 3), added isolation implementation options (4.6.1), escalation handler with file-based and API pathways (4.10), error recovery and rollback procedures (4.11), deployment options comparison including uv/Docker (4.12), data retention and cleanup policies (4.13), CLI interface specification (4.14), security considerations including API key management and prompt injection prevention (6.4), fixed gist URL and benchmark spec filename |
