# Verification-Driven Development (VDD)

## Technical Design Document

**Version:** 0.6 (Draft)  
**Status:** In Progress  
**Last Updated:** January 2026

---

## 1. Executive Summary

Verification-Driven Development (VDD) is a high-integrity software engineering framework designed to eliminate "code slop" and logic gaps through a generative adversarial loop. Unlike traditional development cycles that rely on passive code reviews, VDD utilizes a specialized multi-model orchestration where a Builder AI and an Adversarial AI are placed in a high-friction feedback loop, mediated by a human developer and a granular tracking system.

VDD is used here as defined in https://gist.github.com/dollspace-gay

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

#### 5.3.1 GitHub Integration Implementation

The orchestrator uses a `GitHubProjectsSync` class to convert internal tracking objects to GitHub Issues and Project items.

```python
from dataclasses import dataclass
from typing import Optional, List
from github import Github, GithubException
import json

@dataclass
class GitHubConfig:
    """Configuration for GitHub Projects integration"""
    token: str
    repo_name: str  # e.g., "org/repo"
    project_number: int
    
    # Field mappings (GitHub Projects custom field IDs)
    field_ids: dict  # {"severity": "PVTF_xxx", "category": "PVTF_yyy", ...}
    
    # Label prefixes
    category_label_prefix: str = "vdd-category:"
    severity_label_prefix: str = "vdd-severity:"
    
    # Rate limiting
    requests_per_minute: int = 30
    retry_attempts: int = 3


class GitHubProjectsSync:
    """
    Synchronizes VDD tracking objects with GitHub Issues and Projects.
    
    This is NOT an agent - it's orchestrator code that converts
    Finding, SpecChange, and StepMetrics objects to GitHub API calls.
    """
    
    def __init__(self, config: GitHubConfig, local_cache: SQLiteCache):
        self.config = config
        self.cache = local_cache
        self.gh = Github(config.token)
        self.repo = self.gh.get_repo(config.repo_name)
        self.project = self._get_project(config.project_number)
        self._rate_limiter = RateLimiter(config.requests_per_minute)
    
    # =========================================================================
    # FINDING -> GITHUB ISSUE CONVERSION
    # =========================================================================
    
    def create_finding_issue(self, finding: Finding) -> int:
        """
        Convert a Finding object to a GitHub Issue.
        
        Returns: GitHub Issue number
        """
        # Build labels from finding properties
        labels = self._build_finding_labels(finding)
        
        # Create issue title
        title = self._format_finding_title(finding)
        
        # Create issue body
        body = self._format_finding_body(finding)
        
        # Rate limit check
        self._rate_limiter.wait()
        
        try:
            issue = self.repo.create_issue(
                title=title,
                body=body,
                labels=labels
            )
            
            # Add to project board
            self._add_issue_to_project(issue, finding)
            
            # Cache the mapping
            self.cache.record_github_mapping(
                vdd_id=finding.id,
                vdd_type="finding",
                github_issue=issue.number
            )
            
            return issue.number
            
        except GithubException as e:
            self._handle_github_error(e, "create_finding_issue", finding.id)
            raise
    
    def _build_finding_labels(self, finding: Finding) -> List[str]:
        """Convert finding properties to GitHub labels"""
        labels = ["vdd-finding"]
        
        # Category label
        labels.append(f"{self.config.category_label_prefix}{finding.category}")
        
        # Severity label
        labels.append(f"{self.config.severity_label_prefix}{finding.severity}")
        
        # Blocking indicator
        if finding.blocking:
            labels.append("vdd-blocking")
        
        # Step reference
        labels.append(f"vdd-step:{finding.step_id}")
        
        return labels
    
    def _format_finding_title(self, finding: Finding) -> str:
        """Format finding as issue title"""
        severity_emoji = {
            "critical": "🔴",
            "high": "🟠", 
            "medium": "🟡",
            "low": "🟢"
        }
        emoji = severity_emoji.get(finding.severity, "⚪")
        
        # Truncate description for title
        desc_short = finding.description[:80]
        if len(finding.description) > 80:
            desc_short += "..."
        
        return f"{emoji} [{finding.category}] {desc_short}"
    
    def _format_finding_body(self, finding: Finding) -> str:
        """Format finding details as issue body (Markdown)"""
        return f"""## Finding Details

| Property | Value |
|----------|-------|
| **ID** | `{finding.id}` |
| **Step** | `{finding.step_id}` |
| **Commit** | [`{finding.commit_hash[:8]}`](../commit/{finding.commit_hash}) |
| **Category** | `{finding.category}` |
| **Severity** | `{finding.severity}` |
| **Blocking** | {"Yes ⛔" if finding.blocking else "No"} |
| **Location** | `{finding.code_location or "N/A"}` |
| **Confidence** | {finding.confidence:.0%} |

## Description

{finding.description}

## Evidence

```
{finding.evidence or "No evidence provided"}
```

---

<details>
<summary>Raw Finding Data</summary>

```json
{json.dumps(finding.__dict__, indent=2, default=str)}
```

</details>

---
*Generated by VDD Orchestrator • {finding.created_at}*
"""
    
    def _add_issue_to_project(self, issue, finding: Finding):
        """Add issue to GitHub Project board with custom fields"""
        self._rate_limiter.wait()
        
        # GraphQL mutation to add item to project
        mutation = """
        mutation($projectId: ID!, $contentId: ID!) {
            addProjectV2ItemById(input: {
                projectId: $projectId
                contentId: $contentId
            }) {
                item {
                    id
                }
            }
        }
        """
        
        result = self._execute_graphql(mutation, {
            "projectId": self.project.node_id,
            "contentId": issue.node_id
        })
        
        item_id = result["addProjectV2ItemById"]["item"]["id"]
        
        # Set custom field values
        self._set_project_field(item_id, "severity", finding.severity)
        self._set_project_field(item_id, "category", finding.category)
        self._set_project_field(item_id, "step_id", finding.step_id)
    
    # =========================================================================
    # SPEC CHANGE -> GITHUB ISSUE CONVERSION
    # =========================================================================
    
    def create_spec_change_issue(self, spec_change: SpecChange) -> int:
        """
        Convert a SpecChange object to a GitHub Issue.
        
        Spec changes are tracked as issues for visibility and discussion.
        """
        labels = [
            "vdd-spec-change",
            f"vdd-change-type:{spec_change.change_type}",
            f"vdd-step:{spec_change.step_id}",
            f"vdd-decision:{spec_change.decision or 'pending'}"
        ]
        
        title = f"📝 Spec Change: {spec_change.section} ({spec_change.change_type})"
        
        body = f"""## Proposed Specification Change

| Property | Value |
|----------|-------|
| **ID** | `{spec_change.id}` |
| **Step** | `{spec_change.step_id}` |
| **Type** | `{spec_change.change_type}` |
| **Section** | `{spec_change.section}` |
| **Decision** | `{spec_change.decision or "Pending"}` |
| **Evaluator** | `{spec_change.evaluator or "N/A"}` |

## Proposed Text

```markdown
{spec_change.proposed_text}
```

## Rationale

{spec_change.rationale or "No rationale provided"}

## Canonical Citations

{self._format_citations(spec_change.canonical_citations)}

---
*Generated by VDD Orchestrator*
"""
        
        self._rate_limiter.wait()
        
        issue = self.repo.create_issue(
            title=title,
            body=body,
            labels=labels
        )
        
        self.cache.record_github_mapping(
            vdd_id=spec_change.id,
            vdd_type="spec_change",
            github_issue=issue.number
        )
        
        return issue.number
    
    # =========================================================================
    # STEP METRICS -> GITHUB ISSUE COMMENT
    # =========================================================================
    
    def post_step_summary(self, step_id: str, metrics: StepMetrics) -> None:
        """
        Post step completion summary as a comment on the step's tracking issue.
        
        If no tracking issue exists for the step, create one.
        """
        issue_number = self.cache.get_step_issue(step_id)
        
        if issue_number is None:
            issue_number = self._create_step_tracking_issue(step_id, metrics)
        
        comment_body = f"""## Step Completed: {step_id}

### Metrics Summary

| Metric | Value |
|--------|-------|
| **Duration** | {metrics.total_duration_seconds}s |
| **Tokens Used** | {metrics.total_tokens:,} |
| **Cost** | ${metrics.total_cost:.4f} |
| **Test Coverage** | {metrics.test_coverage_percent:.1f}% |
| **Findings** | {metrics.findings_count} ({metrics.blocking_findings_count} blocking) |
| **CI First Pass** | {"✅ Yes" if metrics.ci_pass_first_attempt else "❌ No"} |

### Token Breakdown

| Agent | Input | Output | Total |
|-------|-------|--------|-------|
| Builder | {metrics.builder_input_tokens:,} | {metrics.builder_output_tokens:,} | {metrics.builder_input_tokens + metrics.builder_output_tokens:,} |
| Spec Adversary | {metrics.spec_adversary_input_tokens:,} | {metrics.spec_adversary_output_tokens:,} | {metrics.spec_adversary_input_tokens + metrics.spec_adversary_output_tokens:,} |
| Code Adversary | {metrics.code_adversary_input_tokens:,} | {metrics.code_adversary_output_tokens:,} | {metrics.code_adversary_input_tokens + metrics.code_adversary_output_tokens:,} |

### Batching

{"This step was batched with " + str(metrics.batch_size) + " other steps (Batch ID: " + metrics.batch_id + ")" if metrics.was_batched else "This step was processed individually (not batched)"}

---
*Recorded at {metrics.review_completed_at}*
"""
        
        self._rate_limiter.wait()
        
        issue = self.repo.get_issue(issue_number)
        issue.create_comment(comment_body)
    
    def _create_step_tracking_issue(self, step_id: str, metrics: StepMetrics) -> int:
        """Create a tracking issue for a build step"""
        labels = ["vdd-step", f"vdd-component:{metrics.component}"]
        
        title = f"🔨 Build Step: {step_id} ({metrics.component})"
        body = f"""## Build Step Tracking

| Property | Value |
|----------|-------|
| **Step ID** | `{step_id}` |
| **Component** | `{metrics.component}` |
| **Started** | {metrics.started_at} |

This issue tracks the progress and metrics for build step `{step_id}`.

---
*Created by VDD Orchestrator*
"""
        
        self._rate_limiter.wait()
        
        issue = self.repo.create_issue(
            title=title,
            body=body,
            labels=labels
        )
        
        self.cache.record_step_issue(step_id, issue.number)
        return issue.number
    
    # =========================================================================
    # BIDIRECTIONAL SYNC
    # =========================================================================
    
    def sync_from_github(self) -> List[StatusUpdate]:
        """
        Pull status updates from GitHub back to local cache.
        
        Humans may close issues, add comments, or change labels in GitHub.
        These changes need to be reflected in the local tracking.
        """
        updates = []
        
        # Get all VDD-related issues modified since last sync
        last_sync = self.cache.get_last_sync_time()
        
        query = f"repo:{self.config.repo_name} label:vdd-finding updated:>{last_sync.isoformat()}"
        
        self._rate_limiter.wait()
        issues = self.gh.search_issues(query)
        
        for issue in issues:
            vdd_id = self.cache.get_vdd_id_for_issue(issue.number)
            if vdd_id is None:
                continue
            
            # Check for status changes
            if issue.state == "closed":
                updates.append(StatusUpdate(
                    vdd_id=vdd_id,
                    field="status",
                    old_value=self.cache.get_finding_status(vdd_id),
                    new_value="resolved",
                    source="github"
                ))
                self.cache.update_finding_status(vdd_id, "resolved")
            
            # Check for new comments (potential human notes)
            new_comments = self._get_new_comments(issue, last_sync)
            for comment in new_comments:
                if not comment.body.startswith("*Recorded at"):  # Skip bot comments
                    self.cache.add_human_note(vdd_id, comment.body, comment.user.login)
        
        self.cache.set_last_sync_time(now())
        return updates
    
    # =========================================================================
    # UTILITY METHODS
    # =========================================================================
    
    def _execute_graphql(self, query: str, variables: dict) -> dict:
        """Execute GraphQL query against GitHub API"""
        # Implementation using requests or github library's GraphQL support
        pass
    
    def _set_project_field(self, item_id: str, field_name: str, value: str):
        """Set a custom field value on a project item"""
        field_id = self.config.field_ids.get(field_name)
        if field_id is None:
            return
        
        mutation = """
        mutation($projectId: ID!, $itemId: ID!, $fieldId: ID!, $value: String!) {
            updateProjectV2ItemFieldValue(input: {
                projectId: $projectId
                itemId: $itemId
                fieldId: $fieldId
                value: {text: $value}
            }) {
                projectV2Item {
                    id
                }
            }
        }
        """
        
        self._rate_limiter.wait()
        self._execute_graphql(mutation, {
            "projectId": self.project.node_id,
            "itemId": item_id,
            "fieldId": field_id,
            "value": value
        })
    
    def _format_citations(self, citations: Optional[str]) -> str:
        """Format canonical citations as markdown list"""
        if not citations:
            return "None"
        
        try:
            citation_list = json.loads(citations)
            return "\n".join(f"- `{c}`" for c in citation_list)
        except json.JSONDecodeError:
            return citations
    
    def _handle_github_error(self, error: GithubException, operation: str, context: str):
        """Handle GitHub API errors with logging and potential retry"""
        if error.status == 403:
            # Rate limited
            reset_time = error.headers.get("X-RateLimit-Reset")
            # Log and potentially wait
        elif error.status == 422:
            # Validation error
            # Log details
            pass
        # Additional error handling...


class RateLimiter:
    """Simple rate limiter for GitHub API calls"""
    
    def __init__(self, requests_per_minute: int):
        self.interval = 60.0 / requests_per_minute
        self.last_request = 0
    
    def wait(self):
        """Wait if necessary to respect rate limit"""
        import time
        elapsed = time.time() - self.last_request
        if elapsed < self.interval:
            time.sleep(self.interval - elapsed)
        self.last_request = time.time()
```

#### 5.3.2 Bidirectional Sync Operations

The GitHub sync supports both push (VDD → GitHub) and pull (GitHub → VDD) operations.

```python
class GitHubSyncManager:
    """Manages bidirectional sync between VDD and GitHub"""
    
    def __init__(self, config: GitHubConfig, local_cache: SQLiteCache):
        self.sync = GitHubProjectsSync(config, local_cache)
        self.cache = local_cache
    
    # =========================================================================
    # PUSH OPERATIONS (VDD → GitHub)
    # =========================================================================
    
    def push_finding(self, finding: Finding) -> int:
        """Create or update GitHub issue for a finding"""
        existing = self.cache.get_github_issue(finding.id, "finding")
        
        if existing:
            return self._update_finding_issue(finding, existing)
        else:
            return self.sync.create_finding_issue(finding)
    
    def push_spec_change(self, spec_change: SpecChange) -> int:
        """Create or update GitHub issue for a spec change"""
        existing = self.cache.get_github_issue(spec_change.id, "spec_change")
        
        if existing:
            return self._update_spec_change_issue(spec_change, existing)
        else:
            return self.sync.create_spec_change_issue(spec_change)
    
    def push_step_metrics(self, step_id: str, metrics: StepMetrics):
        """Post metrics as comment on step tracking issue"""
        self.sync.post_step_summary(step_id, metrics)
    
    def _update_finding_issue(self, finding: Finding, issue_number: int) -> int:
        """Update existing issue when finding status changes"""
        issue = self.sync.repo.get_issue(issue_number)
        
        # Update labels based on current status
        new_labels = self.sync._build_finding_labels(finding)
        if finding.status == "resolved":
            new_labels.append("vdd-resolved")
        
        issue.edit(labels=new_labels)
        
        # Add status change comment
        if finding.resolution_step:
            issue.create_comment(
                f"✅ **Resolved** in step `{finding.resolution_step}`"
            )
        
        # Close if resolved
        if finding.status == "resolved":
            issue.edit(state="closed")
        
        return issue_number
    
    # =========================================================================
    # PULL OPERATIONS (GitHub → VDD)
    # =========================================================================
    
    def pull_status_updates(self) -> List[StatusUpdate]:
        """Poll GitHub for manual status changes"""
        updates = []
        
        # Get all VDD issues modified since last sync
        since = self.cache.get_last_sync_time()
        issues = self.sync.repo.get_issues(
            labels=["vdd-finding"],
            state="all",
            since=since
        )
        
        for issue in issues:
            vdd_id = self._extract_vdd_id(issue)
            if not vdd_id:
                continue
            
            cached_state = self.cache.get_issue_state(issue.number)
            
            # Detect state changes
            if issue.state != cached_state.get("state"):
                updates.append(StatusUpdate(
                    vdd_id=vdd_id,
                    vdd_type="finding",
                    field="status",
                    old_value=cached_state.get("state"),
                    new_value=issue.state,
                    source="github",
                    actor=issue.closed_by.login if issue.closed_by else None
                ))
            
            # Update cache
            self.cache.update_issue_state(issue.number, {
                "state": issue.state,
                "labels": [l.name for l in issue.labels],
                "updated_at": issue.updated_at
            })
        
        self.cache.set_last_sync_time(now())
        return updates
    
    def apply_status_updates(self, updates: List[StatusUpdate]):
        """Apply GitHub status changes to local VDD state"""
        for update in updates:
            if update.vdd_type == "finding" and update.new_value == "closed":
                # Mark finding as manually resolved
                self.cache.update_finding_status(
                    update.vdd_id, 
                    status="resolved",
                    resolution_source="github_manual"
                )
    
    def _extract_vdd_id(self, issue) -> Optional[str]:
        """Extract VDD ID from issue body"""
        import re
        match = re.search(r'\*\*ID\*\*\s*\|\s*`([^`]+)`', issue.body)
        return match.group(1) if match else None


@dataclass
class StatusUpdate:
    """Represents a status change detected from GitHub"""
    vdd_id: str
    vdd_type: str  # "finding" | "spec_change"
    field: str
    old_value: Any
    new_value: Any
    source: str  # "github"
    actor: Optional[str]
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

```python
class TestGitHubSync:
    """Unit tests for GitHub sync operations"""
    
    def test_finding_to_issue_creates_correct_labels(self):
        """Finding properties map to correct GitHub labels"""
        pass
    
    def test_finding_title_truncation(self):
        """Long descriptions truncated properly in title"""
        pass
    
    def test_issue_body_contains_all_fields(self):
        """Issue body includes all required finding data"""
        pass
    
    def test_rate_limiter_prevents_burst(self):
        """Rate limiter enforces request spacing"""
        pass
    
    def test_graphql_add_to_project(self):
        """Issue added to project with custom fields"""
        pass

class TestBidirectionalSync:
    """Integration tests for bidirectional sync"""
    
    def test_push_new_finding(self):
        """New finding creates GitHub issue"""
        pass
    
    def test_push_updated_finding(self):
        """Updated finding updates existing issue"""
        pass
    
    def test_pull_detects_closed_issue(self):
        """Closed issue detected on pull"""
        pass
    
    def test_pull_applies_status_to_local(self):
        """GitHub status change updates local cache"""
        pass
    
    def test_cache_prevents_duplicate_issues(self):
        """Same finding doesn't create duplicate issues"""
        pass
```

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

### 9.1 Overview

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

### 9.2 Work Tree Panel

The Work Tree visualizes documents flowing through the VDD pipeline, with per-step metrics critical for tool refinement.

#### 9.2.1 Document Flow View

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

#### 9.2.2 Per-Step Metrics Schema

```python
@dataclass
class StepMetrics:
    step_id: str
    component: str
    
    # Timing
    started_at: datetime
    build_completed_at: Optional[datetime]
    review_completed_at: Optional[datetime]
    total_duration_seconds: Optional[int]
    
    # Token usage (critical for refinement)
    builder_input_tokens: int
    builder_output_tokens: int
    spec_adversary_input_tokens: int
    spec_adversary_output_tokens: int
    code_adversary_input_tokens: int
    code_adversary_output_tokens: int
    spec_manager_input_tokens: int
    spec_manager_output_tokens: int
    total_tokens: int
    
    # Cost
    builder_cost: float
    adversary_cost: float
    total_cost: float
    
    # Quality indicators
    ci_pass_first_attempt: bool
    findings_count: int
    blocking_findings_count: int
    spec_changes_proposed: int
    spec_changes_approved: int
    spec_changes_rejected: int
    
    # Code metrics
    lines_added: int
    lines_modified: int
    test_coverage_percent: float
    tests_written: int
    tests_passed: int
    tests_failed: int
    
    # Batch info (for cost analysis)
    was_batched: bool
    batch_id: Optional[str]
    batch_size: Optional[int]
```

#### 9.2.3 Git-Based Tracking

VDD can leverage git branches to track document versions and metrics, enabling version control of the entire process state.

**Branch Strategy:**

```
main
├── vdd/project-{id}/canonical          # Canonical spec versions
├── vdd/project-{id}/builder-spec       # Builder spec evolution  
├── vdd/project-{id}/metrics            # JSON metrics per step
└── vdd/project-{id}/history            # Process history snapshots
```

**Implementation:**

```python
class GitMetricsStore:
    """Store VDD metrics in git for versioning and analysis"""
    
    def __init__(self, repo_path: Path, project_id: str):
        self.repo = git.Repo(repo_path)
        self.project_id = project_id
        self.metrics_branch = f"vdd/{project_id}/metrics"
    
    def record_step_metrics(self, metrics: StepMetrics):
        """Commit step metrics to the metrics branch"""
        # Checkout metrics branch
        self.repo.git.checkout(self.metrics_branch)
        
        # Write metrics file
        metrics_file = Path(f"steps/{metrics.step_id}.json")
        metrics_file.write_text(json.dumps(asdict(metrics), indent=2))
        
        # Commit
        self.repo.index.add([str(metrics_file)])
        self.repo.index.commit(
            f"metrics: step {metrics.step_id} - {metrics.total_tokens} tokens, ${metrics.total_cost:.4f}"
        )
        
        # Return to main
        self.repo.git.checkout("main")
    
    def get_project_metrics(self) -> List[StepMetrics]:
        """Load all metrics for analysis"""
        self.repo.git.checkout(self.metrics_branch)
        
        metrics = []
        for f in Path("steps").glob("*.json"):
            data = json.loads(f.read_text())
            metrics.append(StepMetrics(**data))
        
        self.repo.git.checkout("main")
        return metrics
    
    def compare_runs(self, run1_id: str, run2_id: str) -> ComparisonReport:
        """Compare metrics between two runs for benchmarking"""
        # Use git tags or branches for different runs
        pass
```

### 9.3 Input/Control Pane

The Input Pane manages mode switching and human intervention points.

#### 9.3.1 Mode Selector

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

#### 9.3.2 Planning Mode Detail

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

#### 9.3.3 Building Mode Detail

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

### 9.4 Agent Activity Panel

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

#### 9.4.1 Agent Status States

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

### 9.5 GUI Technology Stack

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

## 10. Efficiency & Effectiveness Metrics

### 10.1 Tracking Schema

```python
@dataclass
class ProjectMetrics:
    """Aggregate metrics for an entire VDD project run"""
    project_id: str
    run_id: str  # For A/B comparisons
    
    # Configuration (for benchmarking)
    builder_model: str
    adversary_model: str
    spec_manager_model: str
    batching_enabled: bool
    batch_config: dict
    
    # Timing
    total_duration_seconds: int
    planning_duration_seconds: int
    building_duration_seconds: int
    review_duration_seconds: int
    human_wait_seconds: int  # Time waiting for human input
    
    # Volume
    total_steps: int
    total_commits: int
    total_lines_of_code: int
    total_test_count: int
    
    # Token usage
    total_tokens: int
    builder_tokens: int
    adversary_tokens: int
    spec_manager_tokens: int
    planning_tokens: int
    tokens_per_loc: float  # Tokens per line of code
    
    # Cost
    total_cost: float
    cost_per_step: float
    cost_per_loc: float
    batching_savings: float
    
    # Quality - Retries & Failures
    ci_failures: int
    ci_failure_rate: float  # ci_failures / total_commits
    adversary_blocking_findings: int
    steps_with_findings: int
    finding_rate: float  # steps_with_findings / total_steps
    
    # Quality - Specifications
    spec_changes_proposed: int
    spec_changes_approved: int
    spec_changes_rejected: int
    spec_changes_escalated: int
    spec_approval_rate: float
    
    # Quality - Code
    average_test_coverage: float
    tests_per_function: float
    security_findings: int
    
    # Efficiency
    parallelization_ratio: float  # Actual parallel time / sequential time
    builder_utilization: float  # Time building / total time
    adversary_utilization: float
    human_intervention_count: int
    avg_human_response_time: float

@dataclass
class StepEfficiencyMetrics:
    """Per-step metrics for granular analysis"""
    step_id: str
    
    # Retry tracking
    build_attempts: int  # Should be 1 in forward-only model
    ci_attempts: int  # Pre-commit hook retries
    
    # Token efficiency
    tokens_used: int
    tokens_per_loc: float
    context_size_at_start: int  # Builder's context window usage
    
    # Time efficiency
    build_time_seconds: int
    review_time_seconds: int
    wait_time_seconds: int  # Waiting for dependencies
    
    # Quality indicators
    first_attempt_ci_pass: bool
    findings_count: int
    blocking_findings: int
    required_human_input: bool
    
    # Batching
    was_batched: bool
    batch_wait_time: int  # Time spent waiting for batch
    batch_size: int
```

### 10.2 Key Performance Indicators (KPIs)

#### 10.2.1 Efficiency KPIs

| KPI | Formula | Target | Description |
|-----|---------|--------|-------------|
| **Tokens per LOC** | `total_tokens / lines_of_code` | <100 | Lower is more efficient |
| **Cost per Step** | `total_cost / steps` | <$1.00 | Direct cost efficiency |
| **First-Pass CI Rate** | `ci_passes / commits` | >90% | Builder code quality |
| **Batching Efficiency** | `tokens_saved / tokens_without_batch` | >30% | Batch optimization |
| **Builder Utilization** | `building_time / (building + waiting)` | >70% | Parallel efficiency |
| **Human Wait Ratio** | `human_wait / total_time` | <10% | Automation level |

#### 10.2.2 Effectiveness KPIs

| KPI | Formula | Target | Description |
|-----|---------|--------|-------------|
| **Finding Rate** | `steps_with_findings / total_steps` | 20-40% | Adversary catching issues |
| **Spec Approval Rate** | `approved / proposed` | >70% | Builder understanding spec |
| **Test Coverage** | `covered_lines / total_lines` | >85% | Code quality |
| **Security Finding Rate** | `security_findings / steps` | <0.1 | Security posture |
| **Escalation Rate** | `escalations / total_decisions` | <15% | Automation boundary |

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

```python
@dataclass
class BenchmarkRun:
    """Configuration for a benchmark run"""
    run_id: str
    project_id: str  # Same project for comparison
    
    # Model configuration (variable)
    builder_model: str
    adversary_model: str
    spec_manager_model: str
    
    # Fixed parameters
    canonical_spec_hash: str  # Same spec
    random_seed: int  # Reproducibility
    
    # Results
    metrics: ProjectMetrics
    
class BenchmarkSuite:
    """Run comparative benchmarks across configurations"""
    
    CONFIGURATIONS = [
        # Baseline
        {"builder": "claude-opus", "adversary": "claude-opus", "spec_mgr": "claude-sonnet"},
        
        # Cost optimization attempts
        {"builder": "claude-opus", "adversary": "claude-sonnet", "spec_mgr": "claude-haiku"},
        {"builder": "claude-sonnet", "adversary": "claude-sonnet", "spec_mgr": "claude-haiku"},
        
        # Cross-provider
        {"builder": "gpt-4o", "adversary": "gpt-4o", "spec_mgr": "gpt-4o-mini"},
        {"builder": "claude-opus", "adversary": "gpt-4o", "spec_mgr": "claude-sonnet"},
        
        # Gemini
        {"builder": "gemini-pro", "adversary": "gemini-pro", "spec_mgr": "gemini-flash"},
    ]
    
    async def run_benchmark(self, project: BenchmarkProject) -> List[BenchmarkRun]:
        results = []
        
        for config in self.CONFIGURATIONS:
            run = BenchmarkRun(
                run_id=generate_id(),
                project_id=project.id,
                builder_model=config["builder"],
                adversary_model=config["adversary"],
                spec_manager_model=config["spec_mgr"],
                canonical_spec_hash=hash(project.canonical_spec),
                random_seed=42,  # Fixed for reproducibility
            )
            
            # Run VDD with this configuration
            orchestrator = VDDOrchestrator(config)
            result = await orchestrator.run_project(project.canonical_spec)
            
            run.metrics = result.metrics
            results.append(run)
        
        return results
    
    def generate_comparison_report(self, runs: List[BenchmarkRun]) -> ComparisonReport:
        """Generate comparative analysis"""
        return ComparisonReport(
            runs=runs,
            cost_ranking=sorted(runs, key=lambda r: r.metrics.total_cost),
            quality_ranking=sorted(runs, key=lambda r: r.metrics.average_test_coverage, reverse=True),
            speed_ranking=sorted(runs, key=lambda r: r.metrics.total_duration_seconds),
            efficiency_ranking=sorted(runs, key=lambda r: r.metrics.tokens_per_loc),
            recommendation=self._generate_recommendation(runs)
        )
```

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

**📄 [TaskFlow_Benchmark_Specification.md](./TaskFlow_Benchmark_Specification.md)**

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
flowchart LR
    subgraph Setup["1. Setup"]
        Env["Fresh containers"]
        Seed["Fixed random seed"]
        Keys["Same API keys"]
    end
    
    subgraph Execution["2. Execution"]
        Plan["Run Planning Agent"]
        Build["Execute build cycle"]
        Auto["Auto-approve non-critical"]
    end
    
    subgraph Collection["3. Collection"]
        Metrics["Step metrics"]
        Git["Git history"]
        Tests["Test results"]
        Quality["Code quality scan"]
    end
    
    subgraph Analysis["4. Analysis"]
        Compare["Compare to baseline"]
        Dashboard["Generate KPI dashboard"]
        Identify["Identify changes"]
    end
    
    Setup --> Execution --> Collection --> Analysis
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
| 0.1 | Jan 2026 | — | Initial draft |
| 0.2 | Jan 2026 | — | Added Spec Manager, dual adversary types, process history DAG |
| 0.3 | Jan 2026 | — | Added Planning Agent, parallel execution, git-centric workflow, repository separation, removed retry loops |
| 0.4 | Jan 2026 | — | Mandatory test coverage, CI/CD infrastructure planning, adversary batching for cost optimization, CI results integration |
| 0.5 | Jan 2026 | — | GUI design, efficiency/effectiveness metrics, improvement strategy, benchmark project specification |
| 0.6 | Jan 2026 | — | Expanded GitHub Projects integration, separate benchmark spec document (TaskFlow with GUI), batching rules moved to Section 11, orchestrator testing requirements, mermaid diagrams throughout |
