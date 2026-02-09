# Recovery Skill

Use this skill when recovering from crashes, resuming interrupted work, or troubleshooting Feud orchestration issues.

## Purpose

Feud uses a Write-Ahead Log (WAL) for crash recovery. This skill covers:

- Resuming interrupted operations
- Diagnosing state issues
- Rolling back to checkpoints
- Manual intervention

## Quick Recovery Commands

### Resume After Crash

```bash
# Check if recovery is needed
feud status

# Resume from last pending operation
feud resume

# Resume from specific operation
feud resume --from <op-id>
```

### Check WAL State

```bash
# List recent WAL entries
feud wal list

# Show pending (incomplete) operations
feud wal list --pending

# Compact old completed entries
feud wal compact
```

### Checkpoint Recovery

```bash
# List available checkpoints
feud checkpoint list

# Restore to specific checkpoint
feud checkpoint restore <checkpoint-id>

# Create manual checkpoint
feud checkpoint create --message "Before risky change"
```

## Understanding WAL Entries

### Entry States

| Status | Meaning | Action |
|--------|---------|--------|
| `pending` | Operation started, not finished | Needs recovery |
| `complete` | Operation finished successfully | Can be compacted |
| `failed` | Operation failed with error | Review error, retry |

### Operation Types

| Operation | Description | Recovery |
|-----------|-------------|----------|
| `builder_step_start` | Builder began a step | Restore conversation, retry |
| `builder_step_complete` | Builder finished step | Skip to commit |
| `commit_pending` | About to create commit | Retry commit |
| `review_start` | Reviewer evaluation began | Restart review |
| `review_complete` | Review finished | Skip to feedback |
| `escalation_pending` | Waiting for human | Restore escalation |

## Recovery Scenarios

### Scenario 1: Crash During Builder Step

```bash
# 1. Check what was in progress
feud wal list --pending

# Output:
# abc123 | builder_step_start | pending | step-005 | 2026-01-20T10:30:00

# 2. Resume (restores Builder conversation history)
feud resume

# Or skip this step and continue
feud step skip step-005 --reason "Will address in next step"
```

### Scenario 2: Crash During Review

```bash
# 1. Check pending
feud wal list --pending

# Output:
# def456 | review_start | pending | step-004 | 2026-01-20T11:00:00

# 2. Resume review
feud resume

# Or manually mark as reviewed
feud step mark-reviewed step-004 --verdict pass
```

### Scenario 3: Corrupt State

```bash
# 1. Verify state integrity
feud state verify

# Output:
# ✗ DAG integrity: Invalid parent reference in node xyz
# ✗ Queue state: Orphaned item in review queue

# 2. Attempt automatic repair
feud state repair

# Or restore from checkpoint
feud checkpoint list
feud checkpoint restore <last-good-checkpoint>
```

### Scenario 4: Need to Rollback

```bash
# Rollback a specific step
feud step rollback step-005

# This will:
# - Revert the git commit
# - Remove from review queue
# - Re-queue for Builder

# Rollback to checkpoint
feud checkpoint restore chk-20260120-1030
```

## Manual Intervention

### Clearing Stuck State

```bash
# Clear build queue (careful!)
feud queue clear --build --confirm

# Clear review queue
feud queue clear --review --confirm

# Clear both
feud queue clear --all --confirm
```

### Forcing State Transitions

```bash
# Force a step to complete status
feud step force-complete step-005 --reason "Manual verification passed"

# Force escalation resolution
feud escalations resolve ESC-001 approve --force --rationale "Emergency override"
```

### Reprocessing Steps

```bash
# Retry a failed step
feud step retry step-005

# Rerun review for a step
feud step rerun-review step-004

# Regenerate feedback for a step
feud step regenerate-feedback step-003
```

## Diagnostic Commands

```bash
# Full system status
feud status --verbose

# Check specific step
feud step show step-005 --history

# View orchestration logs
feud logs --follow

# Export state for debugging
feud state export > feud-state-debug.json
```

## WAL Maintenance

### Regular Compaction

The WAL auto-compacts after 100 operations, but you can trigger manually:

```bash
# Compact entries older than 24 hours (default)
feud wal compact

# Compact entries older than 1 hour
feud wal compact --max-age-hours 1

# Compact all completed entries
feud wal compact --all-completed
```

### WAL Corruption

If the WAL file is corrupted:

```bash
# 1. Backup current WAL
cp .feud/wal.jsonl .feud/wal.jsonl.backup

# 2. Try to repair
feud wal repair

# 3. If repair fails, start fresh (loses pending operations)
feud wal reset --confirm
```

## Prevention

### Best Practices

1. **Let steps complete** - Don't kill the process mid-step
2. **Use checkpoints** - Create before major changes
3. **Monitor disk space** - WAL needs room to write
4. **Regular compaction** - Don't let WAL grow unbounded

### Graceful Shutdown

```bash
# Pause and wait for current operation
feud pause --wait

# Then stop
feud stop
```

This ensures the current operation completes and is logged before shutdown.
