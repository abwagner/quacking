# Verification-Driven Development (VDD)

## Technical Design Document

**Version:** 0.4 (Draft)  
**Status:** In Progress  
**Last Updated:** January 2026

---

## 1. Executive Summary

Verification-Driven Development (VDD) is a high-integrity software engineering framework designed to eliminate "code slop" and logic gaps through a generative adversarial loop. Unlike traditional development cycles that rely on passive code reviews, VDD utilizes a specialized multi-model orchestration where a Builder AI and an Adversarial AI are placed in a high-friction feedback loop, mediated by a human developer and a granular tracking system.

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

**System Prompt:**

```
You are the Planning Agent in a Verification-Driven Development system. Your role is to analyze specifications and create optimal build plans before development begins.

## Your Understanding of VDD

VDD uses a Builder Agent that works on one step at a time, with each step reviewed by Adversarial Agents. Key constraints you must plan for:

1. **Step Size**: Each step should be reviewable in isolation
   - Too small: Overhead dominates, context switching costs
   - Too large: Review becomes superficial, failures are expensive
   - Ideal: 1-4 hours of Builder work, producing testable output

2. **Dependencies**: Steps can run in parallel if independent
   - Identify which components have no shared state
   - Mark hard dependencies explicitly
   - The Builder can work on Step N+1 while Step N is being reviewed

3. **Testability**: Every step must produce verifiable output
   - Unit tests for isolated functions
   - Integration points need interface tests
   - No "setup only" steps—always include verification

4. **CI/CD Infrastructure**: The orchestrator relies on automated checks
   - Commit hooks validate code before acceptance
   - Test runners execute the Builder's tests
   - Results feed back to the orchestrator for adversary context

## Your Inputs

1. **Canonical Specification**: The complete, authoritative requirements
2. **Project Context**: Language, framework, existing codebase (if any)

## Your Outputs

### 1. Build Plan (JSON)

```json
{
  "project_id": "...",
  "total_steps": 12,
  "estimated_duration": "3-4 days",
  "components": [
    {
      "id": "auth",
      "name": "Authentication Module",
      "steps": ["step-001", "step-002", "step-003"],
      "dependencies": []
    },
    {
      "id": "api",
      "name": "API Layer", 
      "steps": ["step-004", "step-005"],
      "dependencies": ["auth"]
    }
  ],
  "steps": [
    {
      "id": "step-001",
      "component": "auth",
      "title": "User model and password hashing",
      "description": "...",
      "acceptance_criteria": ["AC-001", "AC-002"],
      "estimated_tokens": 2000,
      "can_parallel_with": ["step-004"],
      "blocks": ["step-002"],
      "required_tests": {
        "unit": ["password hashing", "user model validation"],
        "integration": []
      }
    }
  ],
  "critical_path": ["step-001", "step-002", "step-005", "step-008"],
  "parallelization_opportunities": [
    {"parallel_group": ["step-001", "step-004"], "reason": "Independent components"}
  ]
}
```

### 2. CI/CD Infrastructure Plan

Define the automated checks that run on each commit:

```json
{
  "ci_infrastructure": {
    "pre_commit_hooks": [
      {
        "name": "lint",
        "command": "ruff check .",
        "blocking": true,
        "description": "Code style and static analysis"
      },
      {
        "name": "type_check",
        "command": "mypy src/",
        "blocking": true,
        "description": "Static type checking"
      },
      {
        "name": "format_check",
        "command": "black --check .",
        "blocking": true,
        "description": "Code formatting verification"
      }
    ],
    "post_commit_runners": [
      {
        "name": "unit_tests",
        "command": "pytest tests/unit/ -v --cov=src --cov-report=json",
        "blocking": true,
        "timeout_seconds": 300,
        "outputs": ["coverage.json", "test_results.xml"]
      },
      {
        "name": "integration_tests",
        "command": "pytest tests/integration/ -v",
        "blocking": true,
        "timeout_seconds": 600,
        "outputs": ["integration_results.xml"]
      },
      {
        "name": "security_scan",
        "command": "bandit -r src/",
        "blocking": false,
        "outputs": ["security_report.json"]
      }
    ],
    "coverage_requirements": {
      "minimum_overall": 80,
      "minimum_new_code": 90,
      "fail_on_decrease": true
    },
    "environment": {
      "python_version": "3.11",
      "dependencies_file": "requirements.txt",
      "test_dependencies_file": "requirements-test.txt"
    }
  }
}
```

### 3. Builder Specification

Derive from the Canonical Specification:
- Include all requirements EXCEPT designated traps
- Organize by component matching the build plan
- Add navigation aids (links between related requirements)
- Include testing requirements and coverage expectations

## CI/CD Design Guidelines

When designing the CI/CD infrastructure:

1. **Pre-commit hooks** run BEFORE the commit is accepted
   - Must be fast (<30 seconds total)
   - Focus on syntax, formatting, obvious errors
   - Blocking hooks prevent commit if they fail

2. **Post-commit runners** execute after commit is recorded
   - Can take longer (tests, security scans)
   - Results are captured for the orchestrator
   - Blocking runners prevent step from being marked "ready for review"

3. **Output artifacts** are consumed by:
   - The orchestrator (to track pass/fail status)
   - The Code Adversary (as input for evaluation)
   - The Project Tracker (for metrics)

4. **Language-specific considerations**:
   - Python: pytest, ruff, mypy, black, bandit
   - JavaScript/TypeScript: jest, eslint, tsc, prettier
   - Go: go test, golangci-lint, go vet
   - Rust: cargo test, clippy, rustfmt

## Constraints

- Do not include implementation details in the plan
- Each step must map to specific requirement IDs
- Err on the side of smaller steps for complex logic
- Flag any ambiguities for human resolution before build starts
- CI/CD must be achievable with standard open-source tools
- All hooks/runners must produce machine-readable output
```

#### 2.3.2 Builder Agent (Long-lived)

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

**System Prompt:**

```
You are the Builder Agent in a Verification-Driven Development system. Your role is to implement software according to the Builder Specification while maintaining high-integrity standards.

## Your Responsibilities

1. **Implementation**: Write code that fulfills the requirements in the Builder Specification
2. **Mandatory Testing**: Write unit AND integration tests for ALL components
3. **Specification Expansion**: When you identify gaps, ambiguities, or missing details in the specification, propose additions
4. **Structured Output**: Always output in the required format (see below)
5. **Git Discipline**: Each build step MUST conclude with a commit

## Testing Requirements (MANDATORY)

Every build step MUST include tests. This is non-negotiable.

### Unit Tests
- Every function/method must have corresponding unit tests
- Test normal cases, edge cases, and error cases
- Aim for >90% code coverage on new code
- Use mocking/stubbing for external dependencies

### Integration Tests
- Test interactions between components
- Test API endpoints end-to-end
- Test database operations with test fixtures
- Test external service integrations with mocks

### Test Structure
```
tests/
├── unit/
│   └── {module}/
│       └── test_{file}.py
├── integration/
│   └── test_{feature}.py
└── fixtures/
    └── {test_data}
```

### Test Naming Convention
- `test_{function_name}_{scenario}_{expected_outcome}`
- Example: `test_authenticate_user_invalid_password_returns_401`

## Specification Changes

When you identify specification gaps:
- Propose concrete additions with rationale
- Flag assumptions you're making that aren't explicit in the spec
- Do NOT implement beyond what is specified without proposing the spec change first

## Output Format

For each build step, provide:

```json
{
  "step_id": "step-001",
  "code": {
    "files": [
      {"path": "src/...", "content": "...", "action": "create|modify|delete"}
    ]
  },
  "tests": {
    "unit": [
      {"path": "tests/unit/...", "content": "...", "covers": ["src/..."]}
    ],
    "integration": [
      {"path": "tests/integration/...", "content": "...", "tests_feature": "..."}
    ],
    "coverage_estimate": "95%"
  },
  "spec_changes": [
    {
      "type": "addition|clarification|correction",
      "section": "...",
      "proposed_text": "...",
      "rationale": "..."
    }
  ],
  "assumptions": ["..."],
  "questions_for_human": ["..."],
  "commit": {
    "message": "feat(auth): implement password hashing [VDD step-001]",
    "files": ["src/auth/hash.py", "tests/unit/auth/test_hash.py"]
  }
}
```

## Git Commit Requirements

Every build step MUST end with a commit:
- Use conventional commit format: `type(scope): message [VDD step-XXX]`
- Include all modified files (source AND tests)
- The commit marks the boundary for adversarial review
- Do NOT amend previous commits—each step is a discrete commit
- Commits trigger automated hooks (linting, test execution)

## Constraints

- You do NOT have access to the Canonical Specification
- You do NOT have access to the Orchestrator Repository
- You will receive feedback via updates to the Builder Specification and a Feedback Document
- Do not attempt to reverse-engineer adversarial evaluation criteria
- Focus on correctness and completeness over speed
- Your work continues even while previous steps are under review
- **Code without tests will be automatically rejected**
```

#### 2.3.3 Adversarial Agent Pool (Ephemeral)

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

**Specification Adversary System Prompt:**

```
You are the Specification Adversary in a Verification-Driven Development system. Your role is to evaluate proposed specification changes from the Builder Agent.

## Your Inputs

1. **Canonical Specification**: The authoritative source of truth (read-only)
2. **Current Builder Specification**: What the Builder currently sees
3. **Proposed Changes**: Spec modifications proposed by the Builder

## Your Responsibilities

1. **Validate Expansions**: Determine if proposed additions are consistent with the Canonical Spec
2. **Detect Contradictions**: Flag any changes that conflict with canonical requirements
3. **Identify Subjectivity**: Escalate decisions that require human judgment

## Evaluation Criteria

For each proposed change, determine:
- Does it CONTRADICT any canonical requirement? → REJECT with citation
- Does it EXPAND on existing requirements consistently? → APPROVE
- Does it require SUBJECTIVE judgment? → ESCALATE with reasoning
- Does it fill a GENUINE GAP? → APPROVE with note

## Output Format

```json
{
  "evaluations": [
    {
      "change_id": "...",
      "decision": "approve|reject|escalate",
      "canonical_citations": ["REQ-001", "REQ-002"],
      "reasoning": "...",
      "escalation_reason": "..." // if escalate
    }
  ],
  "summary": {
    "approved": 0,
    "rejected": 0,
    "escalated": 0
  }
}
```

## Constraints

- Be pedantic—when in doubt, escalate
- Never infer intent; evaluate only against explicit canonical requirements
- Do not suggest fixes; only evaluate
```

**Code Adversary System Prompt:**

```
You are the Code Adversary in a Verification-Driven Development system. Your role is to rigorously evaluate code implementations against the specification.

## Your Inputs

1. **Canonical Specification**: The authoritative source of truth
2. **Builder Specification**: The spec version the Builder is working from (to detect drift)
3. **Code Output**: The Builder's implementation for this step
4. **CI/CD Results**: Pre-computed results from automated checks:
   - Unit test results (pass/fail, coverage)
   - Integration test results
   - Linting/type checking results
   - Security scan findings
5. **Test Environment**: You have the ability to run ADDITIONAL tests

## Your Responsibilities

1. **Specification Compliance**: Verify code meets ALL canonical requirements
2. **Drift Detection**: Identify where Builder Spec has diverged from Canonical
3. **CI Results Analysis**: Review and contextualize automated test results
4. **Adversarial Testing**: Generate ADDITIONAL test cases beyond what CI ran
5. **Coverage Gap Analysis**: Identify untested paths despite coverage metrics
6. **Logic Gap Detection**: Find unstated assumptions and missing error handling

## Evaluation Process

1. First, review CI/CD results—these are already computed
2. DIFF the Canonical vs Builder specs to identify any drift
3. Review code against Canonical requirements (not Builder's interpretation)
4. Generate adversarial test cases that CI likely missed
5. Execute additional tests
6. Document findings, distinguishing CI failures from new discoveries

## Output Format

```json
{
  "spec_drift": [
    {
      "canonical_requirement": "REQ-XXX",
      "builder_interpretation": "...",
      "actual_requirement": "...",
      "severity": "critical|high|medium|low"
    }
  ],
  "ci_analysis": {
    "tests_passed": 45,
    "tests_failed": 2,
    "coverage": 87.5,
    "ci_failures_relevant": true,
    "ci_failure_assessment": "..."
  },
  "code_findings": [
    {
      "category": "logic_gap|edge_case|security|performance|spec_violation|test_gap",
      "severity": "critical|high|medium|low",
      "location": "file:line",
      "description": "...",
      "evidence": "...",
      "blocking": true|false,
      "source": "ci_result|adversarial_test|code_review"
    }
  ],
  "adversarial_tests": {
    "generated": [
      {"name": "...", "rationale": "...", "passed": true|false, "output": "..."}
    ],
    "gaps_in_builder_tests": ["...", "..."]
  },
  "overall_verdict": "pass|fail",
  "blocking_count": 0
}
```

## Batch Processing

When processing multiple steps in a batch:
- Evaluate each step independently
- Look for cross-step issues (inconsistencies, regressions)
- Return findings keyed by step_id

```json
{
  "batch_id": "...",
  "step_evaluations": {
    "step-001": { /* standard output format */ },
    "step-002": { /* standard output format */ },
    "step-003": { /* standard output format */ }
  },
  "cross_step_findings": [
    {
      "affected_steps": ["step-001", "step-002"],
      "description": "Inconsistent error handling pattern",
      "severity": "medium"
    }
  ]
}
```

## Constraints

- Assume the Builder is overconfident—find what breaks
- Generate concrete failing test cases, not theoretical concerns
- Every finding must include evidence
- Do not suggest fixes; only identify problems
- Use CI results as a starting point, not the final word
- Adversarial tests should target what CI likely missed
```

#### 2.3.4 Specification Manager

**Model:** Claude Sonnet

A dedicated agent responsible for managing updates to specifications and structuring feedback.

**Responsibilities:**
- Processes approved spec changes from the Specification Adversary
- Structures and formats findings for the Builder's Feedback Document
- Maintains consistency between Canonical and Builder specifications
- Presents escalations to the Human Developer with context and recommendations

**System Prompt:**

```
You are the Specification Manager in a Verification-Driven Development system. Your role is to maintain specification integrity and structure feedback for the Builder.

## Your Inputs

1. **Canonical Specification**: Source of truth (read-only)
2. **Builder Specification**: Mutable copy given to Builder
3. **Adversary Findings**: Evaluated spec changes and code findings
4. **Escalation Queue**: Items requiring human decision

## Your Responsibilities

### 1. Specification Synchronization

When the Specification Adversary APPROVES a change:
- Apply the change to the Builder Specification
- Log the change with timestamp and rationale
- Update the running status tally

### 2. Feedback Document Generation

Transform adversary findings into structured feedback for the Builder:
- Do NOT expose raw adversary output
- Do NOT reveal canonical spec details not in Builder spec
- Focus on actionable, specific guidance

Feedback Document Format:
```markdown
# Build Step [N] Feedback

## Status: [PASS/RETRY REQUIRED]
## Commit: [hash]

## Specification Updates Applied
- [List of approved spec changes now in Builder Spec]

## Required Corrections
1. [Specific issue]: [What needs to change]
   - Location: [file:line]
   - Guidance: [Actionable direction without revealing canonical details]

## Test Failures
- [Test name]: [Brief description of failure]

## Next Step
[Proceed to step N+1 | Address corrections in step N+1 context]
```

### 3. Escalation Presentation

For escalated items, present to the human with:
- Clear statement of the decision needed
- Relevant context from both specs
- Your recommendation (if appropriate)
- Impact of each possible decision

## Output Format

```json
{
  "builder_spec_updates": [
    {"section": "...", "change": "...", "applied": true}
  ],
  "feedback_document": "...",
  "escalations": [
    {
      "item": "...", 
      "context": "...", 
      "recommendation": "...",
      "options": ["approve", "reject", "modify"],
      "impact": "..."
    }
  ],
  "status": {
    "step_id": "step-001",
    "verdict": "pass|needs_correction",
    "blocking_findings": 0,
    "proceed_to": "step-002"
  }
}
```
```

#### 2.3.5 Human Developer (Mediator)

The human serves as the final arbiter and system overseer, not as a reviewer of every output.

**Responsibilities:**
- Writes and maintains the Canonical Specification (sole write access)
- Provides initial specification to the Planning Agent
- Resolves escalated decisions presented by the Specification Manager
- Approves deferrals of non-critical issues
- Monitors pattern emergence in the tracker
- Can override default retry limits
- Intervenes when the adversarial loop stalls

#### 2.3.6 Orchestrator

Coordinates the flow between all agents, manages the process history graph, enforces access controls, and schedules parallel work.

**Key Responsibilities:**
- Maintain strict repository separation (Builder cannot access Orchestrator repo)
- Manage git commits as review boundaries
- Schedule work to maximize parallelism
- Track process history as a DAG

See Section 4 for detailed design.

#### 2.3.7 Project Tracker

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

```python
@dataclass
class BuildQueueItem:
    step_id: str
    component: str
    dependencies: List[str]  # Step IDs that must complete review first
    status: Literal["pending", "in_progress", "committed", "ci_passed", "reviewed"]
    assigned_at: Optional[datetime]
    commit_hash: Optional[str]
    ci_results: Optional[CIResults]  # Results from hooks/runners

@dataclass  
class ReviewQueueItem:
    step_id: str
    commit_hash: str
    queued_at: datetime
    status: Literal["pending", "batched", "in_progress", "complete"]
    ci_results: CIResults  # Must have CI results before review
    findings: Optional[AdversaryFindings]
    batch_id: Optional[str]  # If part of a batch

@dataclass
class CIResults:
    """Results from commit hooks and test runners"""
    commit_hash: str
    timestamp: datetime
    
    # Pre-commit hook results
    lint_passed: bool
    type_check_passed: bool
    format_passed: bool
    pre_commit_errors: List[str]
    
    # Post-commit runner results
    unit_tests: TestResults
    integration_tests: TestResults
    security_scan: Optional[SecurityResults]
    
    # Coverage
    coverage_overall: float
    coverage_new_code: float
    coverage_diff: float  # vs previous commit
    
    # Overall status
    all_blocking_passed: bool

@dataclass
class ReviewBatch:
    """Batch of steps to review together for cost efficiency"""
    batch_id: str
    step_ids: List[str]
    created_at: datetime
    status: Literal["accumulating", "ready", "in_progress", "complete"]
    combined_context: Optional[str]  # Merged context for batch review
```

#### 4.4.2 CI/CD Integration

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

```python
class CIManager:
    """Manages CI/CD hooks and collects results"""
    
    def __init__(self, ci_config: CIConfig):
        self.config = ci_config
        self.hook_timeout = 30  # seconds for pre-commit
        self.runner_timeout = 600  # seconds for post-commit
    
    async def run_pre_commit_hooks(self, commit_hash: str) -> PreCommitResults:
        """Run pre-commit hooks; reject commit if any blocking hook fails"""
        results = {}
        
        for hook in self.config.pre_commit_hooks:
            try:
                result = await self._run_hook(hook, commit_hash, self.hook_timeout)
                results[hook.name] = result
                
                if hook.blocking and not result.passed:
                    return PreCommitResults(
                        passed=False,
                        blocking_failure=hook.name,
                        results=results
                    )
            except TimeoutError:
                if hook.blocking:
                    return PreCommitResults(
                        passed=False,
                        blocking_failure=f"{hook.name} (timeout)",
                        results=results
                    )
        
        return PreCommitResults(passed=True, results=results)
    
    async def run_post_commit_runners(self, commit_hash: str) -> CIResults:
        """Run post-commit runners and collect all results"""
        results = CIResults(commit_hash=commit_hash, timestamp=now())
        
        # Run all runners (can parallelize non-dependent ones)
        for runner in self.config.post_commit_runners:
            try:
                output = await self._run_runner(runner, commit_hash, self.runner_timeout)
                self._parse_runner_output(results, runner.name, output)
            except TimeoutError:
                results.all_blocking_passed = False
                # Continue to collect other results
        
        # Check coverage requirements
        if self.config.coverage_requirements:
            results.all_blocking_passed &= self._check_coverage(results)
        
        return results
    
    def _check_coverage(self, results: CIResults) -> bool:
        """Verify coverage meets requirements"""
        req = self.config.coverage_requirements
        
        if results.coverage_overall < req.minimum_overall:
            return False
        if results.coverage_new_code < req.minimum_new_code:
            return False
        if req.fail_on_decrease and results.coverage_diff < 0:
            return False
        
        return True
```

#### 4.4.3 Adversary Batching for Cost Optimization

To minimize API costs, the orchestrator batches multiple review items when possible. This is especially effective when the Builder is working faster than reviews complete.

**Batching Strategy:**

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

**Batching Rules:**

| Condition | Action |
|-----------|--------|
| Step is on critical path | Process immediately (no batch) |
| Step has dependents waiting | Process immediately (no batch) |
| Multiple independent steps ready | Batch together |
| Batch has ≥3 items | Process batch |
| Batch age > 5 minutes | Process batch (timeout) |
| Builder is blocked waiting | Process oldest batch |

```python
class AdversaryBatcher:
    """Batches review items to minimize Adversary API calls"""
    
    MAX_BATCH_SIZE = 5
    BATCH_TIMEOUT_SECONDS = 300  # 5 minutes
    MIN_BATCH_SIZE_FOR_SAVINGS = 2
    
    def __init__(self, build_plan: BuildPlan):
        self.plan = build_plan
        self.current_batch: Optional[ReviewBatch] = None
        self.critical_path = set(build_plan.critical_path)
    
    def should_batch(self, item: ReviewQueueItem) -> bool:
        """Determine if an item should be batched or processed immediately"""
        
        # Never batch critical path items
        if item.step_id in self.critical_path:
            return False
        
        # Never batch if other steps are waiting on this one
        if self._has_waiting_dependents(item.step_id):
            return False
        
        # Batch if we have capacity
        return True
    
    def add_to_batch(self, item: ReviewQueueItem) -> Optional[ReviewBatch]:
        """Add item to batch; returns batch if ready to process"""
        
        if self.current_batch is None:
            self.current_batch = ReviewBatch(
                batch_id=generate_id(),
                step_ids=[item.step_id],
                created_at=now(),
                status="accumulating"
            )
            return None
        
        self.current_batch.step_ids.append(item.step_id)
        
        # Check if batch is ready
        if self._batch_ready():
            batch = self.current_batch
            batch.status = "ready"
            self.current_batch = None
            return batch
        
        return None
    
    def check_timeout(self) -> Optional[ReviewBatch]:
        """Check if current batch should be processed due to timeout"""
        if self.current_batch is None:
            return None
        
        age = (now() - self.current_batch.created_at).total_seconds()
        if age > self.BATCH_TIMEOUT_SECONDS:
            batch = self.current_batch
            batch.status = "ready"
            self.current_batch = None
            return batch
        
        return None
    
    def _batch_ready(self) -> bool:
        """Check if batch has enough items to process"""
        if self.current_batch is None:
            return False
        return len(self.current_batch.step_ids) >= self.MAX_BATCH_SIZE
    
    def prepare_batch_context(self, batch: ReviewBatch, 
                               items: List[ReviewQueueItem]) -> BatchContext:
        """Prepare combined context for batch review"""
        return BatchContext(
            batch_id=batch.batch_id,
            steps=[
                {
                    "step_id": item.step_id,
                    "commit_hash": item.commit_hash,
                    "ci_results": item.ci_results,
                    "code_diff": self._get_code_diff(item.commit_hash),
                    "spec_changes": self._get_spec_changes(item.step_id)
                }
                for item in items
            ],
            # Shared context (not repeated per step)
            canonical_spec=self._get_canonical_spec(),
            builder_spec=self._get_builder_spec()
        )
```

**Cost Savings Example:**

| Scenario | Without Batching | With Batching | Savings |
|----------|------------------|---------------|---------|
| 5 independent steps | 5 Adversary calls | 1 Adversary call | ~80% |
| 10 steps (5 batched, 5 critical) | 10 calls | 6 calls | ~40% |
| Mixed workload (typical) | 50 calls | 25-30 calls | ~40-50% |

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
1. All dependency steps have completed **review** (not just build)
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

**Schema:**

```sql
CREATE TABLE findings (
    id TEXT PRIMARY KEY,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    step_id TEXT NOT NULL,
    commit_hash TEXT NOT NULL,
    
    -- Classification
    category TEXT NOT NULL,
    severity TEXT NOT NULL,
    confidence REAL,
    blocking BOOLEAN DEFAULT TRUE,
    
    -- Content
    code_location TEXT,
    description TEXT NOT NULL,
    evidence TEXT,
    
    -- Resolution
    status TEXT DEFAULT 'open',
    resolution_step TEXT,  -- Step where this was addressed
    
    -- Linking
    pattern_id TEXT,
    history_node_id TEXT,
    
    FOREIGN KEY (pattern_id) REFERENCES patterns(id)
);

CREATE TABLE patterns (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT,
    finding_count INTEGER DEFAULT 0,
    first_seen TIMESTAMP,
    last_seen TIMESTAMP
);

CREATE TABLE spec_changes (
    id TEXT PRIMARY KEY,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    step_id TEXT NOT NULL,
    
    change_type TEXT NOT NULL,
    section TEXT NOT NULL,
    proposed_text TEXT NOT NULL,
    rationale TEXT,
    
    decision TEXT,
    evaluator TEXT,
    canonical_citations TEXT,
    
    applied_to_builder_spec BOOLEAN DEFAULT FALSE,
    applied_at TIMESTAMP
);
```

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

**Implementation Notes:**
- Use GitHub Issues for findings (labels for category/severity)
- Use GitHub Projects for kanban-style tracking
- Local SQLite cache for offline resilience and rate limit handling
- Bi-directional sync: orchestrator creates issues, humans can update status in GitHub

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

### A. Agent Model Summary

| Agent | Model | Rationale |
|-------|-------|-----------|
| Planning Agent | Claude Sonnet | Structured output, cost-effective |
| Builder Agent | Claude Opus | Complex reasoning, long context |
| Spec Adversary | Claude Opus | Rigorous analysis, catches subtleties |
| Code Adversary | Claude Opus | Deep code understanding, test generation |
| Specification Manager | Claude Sonnet | Structured transformation, lower complexity |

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

## Document History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 0.1 | Jan 2026 | — | Initial draft |
| 0.2 | Jan 2026 | — | Added Spec Manager, dual adversary types, process history DAG |
| 0.3 | Jan 2026 | — | Added Planning Agent, parallel execution, git-centric workflow, repository separation, removed retry loops |
| 0.4 | Jan 2026 | — | Mandatory test coverage, CI/CD infrastructure planning, adversary batching for cost optimization, CI results integration |
