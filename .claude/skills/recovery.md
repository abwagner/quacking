# Recovery Skill

Use this skill when recovering from crashes, resuming interrupted work, or troubleshooting Quacking orchestration issues.

## Purpose

Quacking uses a Write-Ahead Log (WAL) for crash recovery. This skill covers:

- Resuming interrupted operations
- Diagnosing state issues
- Rolling back to checkpoints
- Manual intervention

## Quick Recovery Commands

### Resume After Crash

```bash
# Check if recovery is needed
quacking status

# Resume from last pending operation
quacking resume

# Resume from specific operation
quacking resume --from <op-id>
```

### Check WAL State

```bash
# List recent WAL entries
quacking wal list

# Show pending (incomplete) operations
quacking wal list --pending

# Compact old completed entries
quacking wal compact
```

### Checkpoint Recovery

```bash
# List available checkpoints
quacking checkpoint list

# Restore to specific checkpoint
quacking checkpoint restore <checkpoint-id>

# Create manual checkpoint
quacking checkpoint create --message "Before risky change"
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
quacking wal list --pending

# Output:
# abc123 | builder_step_start | pending | step-005 | 2026-01-20T10:30:00

# 2. Resume (restores Builder conversation history)
quacking resume

# Or skip this step and continue
quacking step skip step-005 --reason "Will address in next step"
```

### Scenario 2: Crash During Review

```bash
# 1. Check pending
quacking wal list --pending

# Output:
# def456 | review_start | pending | step-004 | 2026-01-20T11:00:00

# 2. Resume review
quacking resume

# Or manually mark as reviewed
quacking step mark-reviewed step-004 --verdict pass
```

### Scenario 3: Corrupt State

```bash
# 1. Verify state integrity
quacking state verify

# Output:
# ✗ DAG integrity: Invalid parent reference in node xyz
# ✗ Queue state: Orphaned item in review queue

# 2. Attempt automatic repair
quacking state repair

# Or restore from checkpoint
quacking checkpoint list
quacking checkpoint restore <last-good-checkpoint>
```

### Scenario 4: Need to Rollback

```bash
# Rollback a specific step
quacking step rollback step-005

# This will:
# - Revert the git commit
# - Remove from review queue
# - Re-queue for Builder

# Rollback to checkpoint
quacking checkpoint restore chk-20260120-1030
```

## Manual Intervention

### Clearing Stuck State

```bash
# Clear build queue (careful!)
quacking queue clear --build --confirm

# Clear review queue
quacking queue clear --review --confirm

# Clear both
quacking queue clear --all --confirm
```

### Forcing State Transitions

```bash
# Force a step to complete status
quacking step force-complete step-005 --reason "Manual verification passed"

# Force escalation resolution
quacking escalations resolve ESC-001 approve --force --rationale "Emergency override"
```

### Reprocessing Steps

```bash
# Retry a failed step
quacking step retry step-005

# Rerun review for a step
quacking step rerun-review step-004

# Regenerate feedback for a step
quacking step regenerate-feedback step-003
```

## Diagnostic Commands

```bash
# Full system status
quacking status --verbose

# Check specific step
quacking step show step-005 --history

# View orchestration logs
quacking logs --follow

# Export state for debugging
quacking state export > quacking-state-debug.json
```

## WAL Maintenance

### Regular Compaction

The WAL auto-compacts after 100 operations, but you can trigger manually:

```bash
# Compact entries older than 24 hours (default)
quacking wal compact

# Compact entries older than 1 hour
quacking wal compact --max-age-hours 1

# Compact all completed entries
quacking wal compact --all-completed
```

### WAL Corruption

If the WAL file is corrupted:

```bash
# 1. Backup current WAL
cp .quacking/wal.jsonl .quacking/wal.jsonl.backup

# 2. Try to repair
quacking wal repair

# 3. If repair fails, start fresh (loses pending operations)
quacking wal reset --confirm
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
quacking pause --wait

# Then stop
quacking stop
```

This ensures the current operation completes and is logged before shutdown.
