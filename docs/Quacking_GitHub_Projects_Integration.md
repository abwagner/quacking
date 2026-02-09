# GitHub Projects Integration (Optional Component)

**Version:** 0.1
**Status:** Optional Extension
**Last Updated:** January 18, 2026

---

## Overview

This document describes the optional GitHub Projects integration for VDD. This component provides team collaboration features by syncing findings and spec changes to GitHub Issues and Project boards.

**When to use this integration:**

- Team environments requiring stakeholder visibility
- Projects using GitHub for issue tracking
- When built-in views, filtering, and search are desired

**Prerequisites:**

- SQLite tracker must be configured first (Option A in main TDD)
- GitHub repository with Projects (V2) enabled
- Fine-grained PAT with Issues and Projects permissions

---

## Architecture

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

---

## Implementation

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

---

## Bidirectional Sync Operations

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

---

## Sync Flow Diagram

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

---

## Setup Requirements

Before using GitHub integration, the following setup is required:

### 1. Create GitHub Project (V2)

- Create a new Project in the repository
- Note the project number from the URL

### 2. Configure Custom Fields

- Add single-select field: "Severity" (critical, high, medium, low)
- Add single-select field: "Category" (spec_violation, logic_gap, etc.)
- Add text field: "Step ID"
- Record the field IDs from the GraphQL API

### 3. Create Labels

- `vdd-finding`, `vdd-spec-change`, `vdd-step`
- `vdd-category:*` for each category
- `vdd-severity:*` for each severity level
- `vdd-blocking`, `vdd-resolved`

### 4. Generate Access Token

- Create a fine-grained PAT with Issues and Projects permissions
- Store securely in orchestrator configuration

---

## Testing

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

## Configuration

Add the following to your `vdd.toml`:

```toml
[github]
enabled = true
owner = "your-org"
repo = "your-repo"
project_number = 1
token_env_var = "GITHUB_TOKEN"  # Environment variable containing PAT

[github.field_ids]
severity = "PVTSSF_..."
category = "PVTSSF_..."
step_id = "PVTF_..."
```

---

## Related Documents

| Document | Description |
|----------|-------------|
| [Quacking_TDD.md](./Quacking_TDD.md) | Main technical design document |
| [pseudocode/github_sync.py](./pseudocode/github_sync.py) | Full implementation pseudocode |
| [schemas/tracker_sqlite.sql](./schemas/tracker_sqlite.sql) | SQLite schema with github_mappings table |
