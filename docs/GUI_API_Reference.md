# Quacking NiceGUI — API Reference

**Version:** 1.0.0
**Last Updated:** 2026-02-12

## Overview

The Quacking NiceGUI client (`quacking.gui_next`) provides a real-time dashboard for monitoring and controlling the VDD orchestration process. It communicates with the daemon over WebSocket.

## Architecture

```
Browser ←→ NiceGUI Server ←→ AsyncQuackingDaemonClient ←→ Daemon (WebSocket)
```

### Key Modules

| Module | Purpose |
|--------|---------|
| `client.py` | WebSocket client with typed data models |
| `state.py` | Reactive application state |
| `main.py` | App entry, event handlers, connection management |
| `components/panels.py` | Refreshable UI panels |
| `components/sidebar.py` | Navigation + settings |
| `pages/` | Full-page routes (history, projects, etc.) |
| `visualizations/dag.py` | DAG visualization with NetworkX + Plotly |
| `utils/settings.py` | Settings persistence |

## Data Models

### `DaemonEvent`

Typed wrapper for push events from the daemon.

| Field | Type | Description |
|-------|------|-------------|
| `type` | `str` | Always `"event"` |
| `event` | `str` | Event name (e.g., `"step.complete"`) |
| `data` | `dict` | Event payload |

### `PendingApproval`

A pending approval request.

| Field | Type | Description |
|-------|------|-------------|
| `id` | `str` | Unique ID |
| `agent_type` | `str` | Agent requesting approval |
| `step_id` | `str \| None` | Associated step |
| `project_id` | `str \| None` | Project ID |
| `phase` | `str \| None` | Current phase |
| `model` | `str` | Model being used |
| `token_estimate` | `ApprovalTokenEstimate` | Token/cost estimates |
| `messages_count` | `int` | Messages in context |
| `status` | `str` | `"pending"`, `"approved"`, `"rejected"` |

### `AgentMetricsSummary`

Per-agent metrics breakdown.

| Field | Type | Description |
|-------|------|-------------|
| `agent_type` | `str` | Agent name |
| `input_tokens` | `int` | Total input tokens |
| `output_tokens` | `int` | Total output tokens |
| `total_tokens` | `int` | Combined tokens |
| `cost` | `float` | Total cost (USD) |
| `invocations` | `int` | Number of API calls |

### `ReconnectionConfig`

Configuration for automatic reconnection.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `enabled` | `bool` | `True` | Enable auto-reconnect |
| `initial_delay` | `float` | `1.0` | Initial delay (seconds) |
| `max_delay` | `float` | `60.0` | Maximum delay (seconds) |
| `backoff_factor` | `float` | `2.0` | Exponential backoff multiplier |
| `max_attempts` | `int` | `0` | Max attempts (0 = unlimited) |
| `jitter` | `bool` | `True` | Add random jitter to delays |

### `AuthConfig`

Authentication configuration.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `token` | `str \| None` | `None` | Bearer token |
| `header_name` | `str` | `"Authorization"` | Header name |

## Client Methods

### Connection

| Method | Returns | Description |
|--------|---------|-------------|
| `connect()` | `bool` | Connect to daemon |
| `disconnect()` | `None` | Disconnect and clean up |
| `is_connected()` | `bool` | Check connection status |

### Status & Data

| Method | Returns | Description |
|--------|---------|-------------|
| `get_status()` | `DaemonStatus` | Current orchestration status |
| `get_progress()` | `list[StepProgress]` | Step progress details |
| `get_escalations()` | `list[Escalation]` | Pending escalations |
| `get_metrics()` | `Metrics` | Token usage and costs |
| `get_pending_approvals()` | `list[PendingApproval]` | Pending approval requests |
| `get_history(limit)` | `dict` | Build history DAG |

### Control

| Method | Returns | Description |
|--------|---------|-------------|
| `pause()` | `bool` | Pause orchestration |
| `resume()` | `bool` | Resume orchestration |
| `abort()` | `bool` | Abort orchestration |
| `skip_step(step_id)` | `bool` | Skip a specific step |
| `start(...)` | `(bool, str\|None)` | Start orchestration |

### Approvals

| Method | Returns | Description |
|--------|---------|-------------|
| `approve_request(id)` | `bool` | Approve a pending request |
| `reject_request(id, reason)` | `bool` | Reject a pending request |
| `get_approval_config()` | `dict` | Get approval settings |
| `set_approval_config(mode, threshold)` | `bool` | Update approval settings |

### Events

| Method | Description |
|--------|-------------|
| `on_event(handler)` | Register event handler (`Callable[[DaemonEvent], ...]`) |
| `off_event(handler)` | Remove event handler |

## Push Events

Events are dispatched to registered handlers as `DaemonEvent` objects.

| Event Name | Data | Description |
|------------|------|-------------|
| `step.complete` | `{step_id}` | Build step completed |
| `phase.changed` | `{phase}` | Phase transition |
| `escalation.new` | `{escalation}` | New escalation |
| `approval.needed` | `{approval}` | New approval needed |
| `rate_limit.hit` | `{agent_type, model, wait_seconds}` | Rate limit encountered |
| `orchestration.complete` | `{}` | All steps done |
| `orchestration.failed` | `{error}` | Orchestration error |
| `connection.restored` | `{}` | Reconnection succeeded (client-side) |

## Settings Persistence

Settings are saved to `~/.config/quacking/gui_settings.json`:

```json
{
  "daemon_url": "ws://localhost:8765",
  "sidebar_collapsed": false,
  "theme": "light",
  "auto_connect": true,
  "history_page_size": 25
}
```

Auth tokens are **not** persisted for security reasons.

## CLI Options

```bash
# Start NiceGUI dashboard
quacking gui-next --port 8080 --daemon-url ws://localhost:8765

# Start daemon with auth
quacking daemon --port 8765 --auth-token my-secret
```
