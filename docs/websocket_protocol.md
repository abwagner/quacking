# Quacking Daemon WebSocket Protocol Specification

**Version:** 1.0.0
**Status:** Stable
**Last Updated:** 2024

## Overview

The Quacking daemon provides a WebSocket interface for real-time communication with IDE integrations, monitoring tools, and external systems. This document specifies the protocol for interacting with the daemon.

## Connection

### Endpoint

```
ws://{host}:{port}
```

Default: `ws://localhost:8765`

### Connection Lifecycle

1. Client connects to WebSocket endpoint
2. Server accepts connection and adds client to broadcast list
3. Client sends request messages, server responds
4. Server broadcasts events to all connected clients
5. Client disconnects when done

### Authentication

When the daemon is started with `--auth-token`, clients must provide a Bearer token in the WebSocket connection headers:

```
Authorization: Bearer <token>
```

Connections without a valid token are closed with code `4001 Unauthorized`.

For local development without `--auth-token`, no authentication is required.

## Message Format

All messages are JSON objects with the following base structure:

### Request (Client → Server)

```json
{
  "action": "string",     // Required: The action to perform
  "request_id": "string", // Optional: Client-generated ID for correlation
  ...                     // Additional action-specific fields
}
```

### Response (Server → Client)

```json
{
  "type": "string",       // Response type: "ack", "status", "error", etc.
  "request_id": "string", // Echoed from request if provided
  ...                     // Additional response-specific fields
}
```

### Event (Server → All Clients)

```json
{
  "type": "event",
  "event": "string",      // Event name
  "data": {},             // Event payload
  "timestamp": "string"   // ISO 8601 timestamp
}
```

## Actions

### `status` - Get Current Status

Request the current orchestration status.

**Request:**

```json
{
  "action": "status"
}
```

**Response:**

```json
{
  "type": "status",
  "data": {
    "phase": "idle|planning|building|reviewing|paused|complete|failed",
    "current_step": "string|null",
    "steps_completed": 0,
    "steps_total": 0,
    "pending_escalations": 0,
    "builder_busy": false
  }
}
```

### `start` - Start Orchestration

Start the orchestration process with a specification.

**Request:**

```json
{
  "action": "start",
  "spec_path": "string",  // Optional: Path to canonical spec file
  "spec_content": "string" // Optional: Inline spec content
}
```

**Response:**

```json
{
  "type": "ack",
  "action": "start",
  "project_id": "string"
}
```

**Error Response:**

```json
{
  "type": "error",
  "action": "start",
  "message": "No specification provided"
}
```

### `pause` - Pause Orchestration

Pause the running orchestration after the current step completes.

**Request:**

```json
{
  "action": "pause"
}
```

**Response:**

```json
{
  "type": "ack",
  "action": "pause"
}
```

### `resume` - Resume Orchestration

Resume a paused orchestration.

**Request:**

```json
{
  "action": "resume"
}
```

**Response:**

```json
{
  "type": "ack",
  "action": "resume"
}
```

### `abort` - Abort Orchestration

Abort the running orchestration. The orchestration stops at the next safe point (between steps). Projects can be recovered via WAL recovery.

**Request:**

```json
{
  "action": "abort"
}
```

**Response:**

```json
{
  "type": "ack",
  "action": "abort"
}
```

### `skip_step` - Skip a Build Step

Skip a specific step. The step is marked as SKIPPED and dependent steps can proceed. If the builder is currently working on this step, it is freed.

**Request:**

```json
{
  "action": "skip_step",
  "step_id": "step-3"
}
```

**Response:**

```json
{
  "type": "ack",
  "action": "skip_step",
  "step_id": "step-3"
}
```

### `escalations` - List Pending Escalations

Get all pending escalations that require human decision.

**Request:**

```json
{
  "action": "escalations"
}
```

**Response:**

```json
{
  "type": "escalations",
  "data": [
    {
      "id": "ESC-001",
      "type": "spec_conflict|subjective_decision|scope_change|blocking_issue",
      "urgency": "high|medium|low",
      "step_id": "string",
      "question": "string",
      "context": "string",
      "options": [
        {
          "id": "opt-0",
          "label": "string",
          "description": "string"
        }
      ],
      "created_at": "ISO 8601 timestamp"
    }
  ]
}
```

### `resolve` - Resolve an Escalation

Resolve a pending escalation with a decision.

**Request:**

```json
{
  "action": "resolve",
  "escalation_id": "string",
  "decision": "string",        // Option ID selected
  "rationale": "string"        // Optional: Explanation for the decision
}
```

**Response:**

```json
{
  "type": "ack",
  "action": "resolve",
  "escalation_id": "string"
}
```

**Error Response:**

```json
{
  "type": "error",
  "action": "resolve",
  "message": "Escalation not found: ESC-001"
}
```

### `progress` - Get Detailed Progress

Get detailed progress information including step details.

**Request:**

```json
{
  "action": "progress"
}
```

**Response:**

```json
{
  "type": "progress",
  "data": {
    "phase": "building",
    "steps": [
      {
        "step_id": "step-001",
        "description": "string",
        "status": "pending|in_progress|review|completed|failed",
        "commit_hash": "string|null",
        "started_at": "ISO 8601|null",
        "completed_at": "ISO 8601|null"
      }
    ],
    "current_step": "step-003",
    "queue_depth": 2
  }
}
```

### `metrics` - Get Metrics Summary

Get token usage and cost metrics.

**Request:**

```json
{
  "action": "metrics"
}
```

**Response:**

```json
{
  "type": "metrics",
  "data": {
    "total_input_tokens": 0,
    "total_output_tokens": 0,
    "total_cost": 0.0,
    "by_agent": {
      "builder": {
        "input_tokens": 0,
        "output_tokens": 0,
        "cost": 0.0,
        "invocations": 0
      },
      "code_reviewer": {...},
      "spec_reviewer": {...}
    }
  }
}
```

### `history` - Get Build History

Get the history DAG for the project.

**Request:**

```json
{
  "action": "history",
  "limit": 50,              // Optional: Max events to return
  "event_type": "string"    // Optional: Filter by event type
}
```

**Response:**

```json
{
  "type": "history",
  "data": {
    "nodes": [
      {
        "id": "string",
        "type": "plan_created|step_assigned|step_committed|...",
        "step_id": "string|null",
        "timestamp": "ISO 8601",
        "data": {}
      }
    ],
    "edges": [
      {
        "from": "node_id",
        "to": "node_id"
      }
    ]
  }
}
```

### `config` - Get/Set Configuration

Get or update runtime configuration.

**Request (Get):**

```json
{
  "action": "config"
}
```

**Request (Set):**

```json
{
  "action": "config",
  "updates": {
    "batching.max_batch_size": 5,
    "ci.coverage_minimum": 85.0
  }
}
```

**Response:**

```json
{
  "type": "config",
  "data": {
    "project_id": "string",
    "models": {...},
    "ci": {...},
    "batching": {...}
  }
}
```

## Events

The server broadcasts events to all connected clients when significant state changes occur.

### `step.started`

Emitted when a build step begins execution.

```json
{
  "type": "event",
  "event": "step.started",
  "data": {
    "step_id": "step-001",
    "description": "Implement user authentication"
  },
  "timestamp": "2024-01-15T10:30:00Z"
}
```

### `step.committed`

Emitted when a build step's changes are committed.

```json
{
  "type": "event",
  "event": "step.committed",
  "data": {
    "step_id": "step-001",
    "commit_hash": "abc123def456",
    "files_changed": ["src/auth.py", "tests/test_auth.py"]
  },
  "timestamp": "2024-01-15T10:35:00Z"
}
```

### `step.completed`

Emitted when a build step passes review.

```json
{
  "type": "event",
  "event": "step.completed",
  "data": {
    "step_id": "step-001",
    "verdict": "pass",
    "findings_count": 2
  },
  "timestamp": "2024-01-15T10:40:00Z"
}
```

### `step.failed`

Emitted when a build step fails review or CI.

```json
{
  "type": "event",
  "event": "step.failed",
  "data": {
    "step_id": "step-001",
    "reason": "ci_failure|review_failure|max_retries",
    "blocking_findings": 3
  },
  "timestamp": "2024-01-15T10:40:00Z"
}
```

### `escalation.created`

Emitted when a new escalation is created.

```json
{
  "type": "event",
  "event": "escalation.created",
  "data": {
    "id": "ESC-001",
    "type": "spec_conflict",
    "urgency": "high",
    "question": "Should we use JWT or session-based auth?",
    "step_id": "step-001"
  },
  "timestamp": "2024-01-15T10:42:00Z"
}
```

### `escalation.resolved`

Emitted when an escalation is resolved.

```json
{
  "type": "event",
  "event": "escalation.resolved",
  "data": {
    "id": "ESC-001",
    "decision": "opt-0",
    "resolved_by": "human"
  },
  "timestamp": "2024-01-15T10:45:00Z"
}
```

### `phase.changed`

Emitted when the orchestrator phase changes.

```json
{
  "type": "event",
  "event": "phase.changed",
  "data": {
    "from": "building",
    "to": "reviewing"
  },
  "timestamp": "2024-01-15T10:45:00Z"
}
```

### `project.complete`

Emitted when the project build completes.

```json
{
  "type": "event",
  "event": "project.complete",
  "data": {
    "status": "complete|failed",
    "steps_completed": 10,
    "total_findings": 25,
    "duration_seconds": 3600
  },
  "timestamp": "2024-01-15T11:30:00Z"
}
```

### `ci.results`

Emitted when CI/CD results are available.

```json
{
  "type": "event",
  "event": "ci.results",
  "data": {
    "step_id": "step-001",
    "commit_hash": "abc123",
    "lint_passed": true,
    "type_check_passed": true,
    "tests_passed": 45,
    "tests_failed": 2,
    "coverage": 87.5
  },
  "timestamp": "2024-01-15T10:36:00Z"
}
```

## Error Handling

### Error Response Format

```json
{
  "type": "error",
  "code": "string",         // Error code for programmatic handling
  "message": "string",      // Human-readable error message
  "action": "string",       // The action that caused the error
  "request_id": "string"    // Echoed from request if provided
}
```

### Error Codes

| Code | Description |
|------|-------------|
| `INVALID_ACTION` | Unknown action requested |
| `INVALID_PARAMS` | Missing or invalid parameters |
| `NOT_FOUND` | Requested resource not found |
| `ALREADY_RUNNING` | Orchestration already in progress |
| `NOT_RUNNING` | No orchestration in progress |
| `ESCALATION_NOT_FOUND` | Escalation ID not found |
| `INVALID_DECISION` | Invalid decision option for escalation |
| `INTERNAL_ERROR` | Unexpected server error |

## Client Implementation Guide

### JavaScript/TypeScript Example

```typescript
class QuackingClient {
  private ws: WebSocket;
  private requestId = 0;
  private pendingRequests = new Map<string, {resolve: Function, reject: Function}>();

  constructor(url: string = 'ws://localhost:8765') {
    this.ws = new WebSocket(url);
    this.ws.onmessage = this.handleMessage.bind(this);
  }

  private handleMessage(event: MessageEvent) {
    const data = JSON.parse(event.data);

    // Handle response to a request
    if (data.request_id && this.pendingRequests.has(data.request_id)) {
      const { resolve, reject } = this.pendingRequests.get(data.request_id)!;
      this.pendingRequests.delete(data.request_id);

      if (data.type === 'error') {
        reject(new Error(data.message));
      } else {
        resolve(data);
      }
    }

    // Handle events
    if (data.type === 'event') {
      this.onEvent?.(data.event, data.data);
    }
  }

  async request(action: string, params: object = {}): Promise<any> {
    const request_id = `req-${++this.requestId}`;

    return new Promise((resolve, reject) => {
      this.pendingRequests.set(request_id, { resolve, reject });
      this.ws.send(JSON.stringify({ action, request_id, ...params }));

      // Timeout after 30 seconds
      setTimeout(() => {
        if (this.pendingRequests.has(request_id)) {
          this.pendingRequests.delete(request_id);
          reject(new Error('Request timeout'));
        }
      }, 30000);
    });
  }

  // Convenience methods
  async getStatus() { return this.request('status'); }
  async pause() { return this.request('pause'); }
  async resume() { return this.request('resume'); }
  async getEscalations() { return this.request('escalations'); }
  async resolveEscalation(id: string, decision: string, rationale?: string) {
    return this.request('resolve', { escalation_id: id, decision, rationale });
  }

  // Event handler (override in subclass or set directly)
  onEvent?: (event: string, data: any) => void;
}
```

### Python Example

```python
import asyncio
import json
import websockets

class QuackingClient:
    def __init__(self, url: str = 'ws://localhost:8765'):
        self.url = url
        self.ws = None
        self._request_id = 0
        self._pending = {}

    async def connect(self):
        self.ws = await websockets.connect(self.url)
        asyncio.create_task(self._receive_loop())

    async def _receive_loop(self):
        async for message in self.ws:
            data = json.loads(message)

            if request_id := data.get('request_id'):
                if future := self._pending.pop(request_id, None):
                    if data.get('type') == 'error':
                        future.set_exception(Exception(data.get('message')))
                    else:
                        future.set_result(data)

            if data.get('type') == 'event':
                await self.on_event(data['event'], data['data'])

    async def request(self, action: str, **params) -> dict:
        self._request_id += 1
        request_id = f'req-{self._request_id}'

        future = asyncio.get_event_loop().create_future()
        self._pending[request_id] = future

        await self.ws.send(json.dumps({
            'action': action,
            'request_id': request_id,
            **params
        }))

        return await asyncio.wait_for(future, timeout=30.0)

    async def get_status(self):
        return await self.request('status')

    async def pause(self):
        return await self.request('pause')

    async def resolve_escalation(self, escalation_id: str, decision: str, rationale: str = None):
        return await self.request('resolve',
                                  escalation_id=escalation_id,
                                  decision=decision,
                                  rationale=rationale)

    async def on_event(self, event: str, data: dict):
        """Override to handle events."""
        pass
```

## Security Considerations

1. **Local-Only by Default**: The daemon binds to `localhost` by default. Exposing to network requires explicit configuration.

2. **Authentication**: Implement token-based authentication for network-exposed deployments.

3. **Rate Limiting**: Implement rate limiting to prevent abuse.

4. **Input Validation**: All inputs are validated server-side before processing.

5. **Sensitive Data**: Escalation contexts may contain sensitive code. Implement appropriate access controls.

## Versioning

The protocol version is included in the initial connection handshake (future enhancement). Breaking changes will increment the major version number.

Current version: **1.0.0**
