"""
VDD GitHub Projects Sync - Integration with GitHub Issues and Projects.

This module provides bidirectional synchronization between VDD tracking
objects and GitHub Issues/Projects for team visibility and collaboration.
"""

from dataclasses import dataclass
from typing import Optional, List, Any
from datetime import datetime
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


@dataclass
class Finding:
    """VDD Finding object"""
    id: str
    step_id: str
    commit_hash: str
    category: str
    severity: str
    blocking: bool
    code_location: Optional[str]
    description: str
    evidence: Optional[str]
    confidence: float
    status: str
    created_at: datetime


@dataclass
class SpecChange:
    """VDD Spec Change object"""
    id: str
    step_id: str
    change_type: str
    section: str
    proposed_text: str
    rationale: Optional[str]
    decision: Optional[str]
    evaluator: Optional[str]
    canonical_citations: Optional[str]


@dataclass
class StatusUpdate:
    """Represents a status change detected from GitHub"""
    vdd_id: str
    vdd_type: str  # "finding" | "spec_change"
    field: str
    old_value: Any
    new_value: Any
    source: str  # "github"
    actor: Optional[str] = None


class GitHubProjectsSync:
    """
    Synchronizes VDD tracking objects with GitHub Issues and Projects.

    This is NOT an agent - it's orchestrator code that converts
    Finding, SpecChange, and StepMetrics objects to GitHub API calls.
    """

    def __init__(self, config: GitHubConfig, local_cache: "SQLiteCache"):
        from github import Github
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
        from github import GithubException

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

    def post_step_summary(self, step_id: str, metrics: "StepMetrics") -> None:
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

    def _create_step_tracking_issue(self, step_id: str, metrics: "StepMetrics") -> int:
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
                    vdd_type="finding",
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

        self.cache.set_last_sync_time(datetime.now())
        return updates

    # =========================================================================
    # UTILITY METHODS
    # =========================================================================

    def _get_project(self, project_number: int):
        """Get GitHub Project by number"""
        # Implementation placeholder
        pass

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

    def _handle_github_error(self, error, operation: str, context: str):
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

    def _get_new_comments(self, issue, since: datetime) -> list:
        """Get comments on issue since timestamp"""
        # Implementation placeholder
        return []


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


class SQLiteCache:
    """Local cache for GitHub sync state"""

    def record_github_mapping(self, vdd_id: str, vdd_type: str, github_issue: int):
        pass

    def get_github_issue(self, vdd_id: str, vdd_type: str) -> Optional[int]:
        pass

    def get_step_issue(self, step_id: str) -> Optional[int]:
        pass

    def record_step_issue(self, step_id: str, issue_number: int):
        pass

    def get_last_sync_time(self) -> datetime:
        pass

    def set_last_sync_time(self, time: datetime):
        pass

    def get_vdd_id_for_issue(self, issue_number: int) -> Optional[str]:
        pass

    def get_finding_status(self, vdd_id: str) -> str:
        pass

    def update_finding_status(self, vdd_id: str, status: str, resolution_source: str = None):
        pass

    def add_human_note(self, vdd_id: str, note: str, author: str):
        pass

    def get_issue_state(self, issue_number: int) -> dict:
        pass

    def update_issue_state(self, issue_number: int, state: dict):
        pass


class StepMetrics:
    """Placeholder for step metrics"""
    pass


# =============================================================================
# BIDIRECTIONAL SYNC MANAGER
# =============================================================================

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
        if hasattr(finding, 'resolution_step') and finding.resolution_step:
            issue.create_comment(
                f"✅ **Resolved** in step `{finding.resolution_step}`"
            )

        # Close if resolved
        if finding.status == "resolved":
            issue.edit(state="closed")

        return issue_number

    def _update_spec_change_issue(self, spec_change: SpecChange, issue_number: int) -> int:
        """Update existing issue when spec change status changes"""
        # Implementation placeholder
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

        self.cache.set_last_sync_time(datetime.now())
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


# =============================================================================
# TESTING CLASSES
# =============================================================================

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
