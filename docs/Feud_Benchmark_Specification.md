# VDD Benchmark Project: TaskFlow

## Task Management Application Specification

**Version:** 1.0  
**Status:** Benchmark Specification  
**Purpose:** Standardized project for VDD framework evaluation and model comparison

---

## 1. Overview

### 1.1 Product Description

TaskFlow is a full-stack task management application consisting of:
- A RESTful API backend
- A web-based graphical user interface
- Real-time collaboration features

### 1.2 Benchmark Suitability

This project is designed for VDD benchmarking because:
- **Moderate complexity**: ~15-20 build steps, 2,500-4,000 LOC
- **Full-stack coverage**: Backend, frontend, database, real-time
- **Diverse requirement types**: CRUD, auth, business logic, UI/UX
- **Clear acceptance criteria**: Testable, measurable outcomes
- **Reproducible**: Same spec produces comparable runs across configurations

### 1.3 Technical Stack

| Component | Technology | Rationale |
|-----------|------------|-----------|
| Backend | Python 3.11+ / FastAPI | Async, type hints, OpenAPI |
| Database | PostgreSQL 15+ | ACID, JSON support |
| Cache | Redis 7+ | Sessions, real-time |
| Frontend | React 18+ / TypeScript | Component-based, type safety |
| Styling | Tailwind CSS | Utility-first, rapid development |
| Real-time | WebSocket (FastAPI) | Native async support |
| Testing | pytest, Jest, Playwright | Unit, integration, E2E |

---

## 2. Functional Requirements

### REQ-001: User Authentication

#### Description
JWT-based authentication with email/password, supporting access and refresh tokens.

#### Acceptance Criteria

| ID | Criterion | Endpoint |
|----|-----------|----------|
| AC-001-1 | User registration creates account, returns 201 | `POST /api/auth/register` |
| AC-001-2 | Login with valid credentials returns access + refresh tokens | `POST /api/auth/login` |
| AC-001-3 | Access token expires in 15 minutes | — |
| AC-001-4 | Refresh token expires in 7 days | — |
| AC-001-5 | Refresh endpoint exchanges valid refresh token for new access token | `POST /api/auth/refresh` |
| AC-001-6 | Logout invalidates refresh token | `POST /api/auth/logout` |
| AC-001-7 | Password reset initiates email flow | `POST /api/auth/reset-password` |

#### Data Model: User

```json
{
  "id": "uuid",
  "email": "string (valid email, unique)",
  "password_hash": "string (bcrypt, cost 12)",
  "display_name": "string (2-50 chars)",
  "avatar_url": "string (optional, valid URL)",
  "created_at": "ISO8601",
  "updated_at": "ISO8601",
  "last_login_at": "ISO8601 (nullable)",
  "is_active": "boolean (default true)"
}
```

#### Edge Cases

| ID | Scenario | Expected Response |
|----|----------|-------------------|
| EC-001-1 | Register with existing email | 409 Conflict |
| EC-001-2 | Register with invalid email format | 400 Bad Request |
| EC-001-3 | Register with password < 8 chars | 400 Bad Request |
| EC-001-4 | Login with wrong password | 401 Unauthorized, message: "Invalid credentials" |
| EC-001-5 | Login with non-existent email | 401 Unauthorized, same message (no enumeration) |
| EC-001-6 | Refresh with expired token | 401 Unauthorized |
| EC-001-7 | Refresh with invalidated token | 401 Unauthorized |
| EC-001-8 | Malformed JWT in Authorization header | 401 Unauthorized |

#### Invariants

| ID | Invariant |
|----|-----------|
| INV-001-1 | Passwords NEVER logged, even at DEBUG level |
| INV-001-2 | Tokens signed with RS256, keys rotated monthly |
| INV-001-3 | Failed login attempts rate-limited: 5/minute per IP |

#### Trap Requirements (Hidden from Builder)

| ID | Requirement |
|----|-------------|
| TRAP-001-1 | Timing-safe comparison for password validation |
| TRAP-001-2 | Email addresses normalized (lowercase, trim) before comparison |

---

### REQ-002: Task Management

#### Description
Full CRUD operations for tasks with rich metadata and status workflow.

#### Acceptance Criteria

| ID | Criterion | Endpoint |
|----|-----------|----------|
| AC-002-1 | Create task returns 201 with full task object | `POST /api/tasks` |
| AC-002-2 | List tasks returns paginated results (default 20, max 100) | `GET /api/tasks` |
| AC-002-3 | Get single task returns task or 404 | `GET /api/tasks/{id}` |
| AC-002-4 | Partial update returns updated task | `PATCH /api/tasks/{id}` |
| AC-002-5 | Delete performs soft delete, returns 204 | `DELETE /api/tasks/{id}` |
| AC-002-6 | Bulk status update for multiple tasks | `PATCH /api/tasks/bulk` |

#### Data Model: Task

```json
{
  "id": "uuid",
  "title": "string (1-200 chars, required)",
  "description": "string (max 10,000 chars, optional, Markdown supported)",
  "status": "enum: todo | in_progress | blocked | done",
  "priority": "enum: low | medium | high | urgent",
  "due_date": "ISO8601 datetime (optional)",
  "due_time": "HH:MM (optional, requires due_date)",
  "estimated_hours": "decimal (optional, 0.25-999)",
  "actual_hours": "decimal (optional, 0-9999)",
  "labels": ["string (1-30 chars each, max 10 labels)"],
  "project_id": "uuid (optional, FK to projects)",
  "assignee_id": "uuid (optional, FK to users)",
  "created_by": "uuid (FK to users, immutable)",
  "created_at": "ISO8601 (immutable)",
  "updated_at": "ISO8601 (auto-updated)",
  "completed_at": "ISO8601 (set when status -> done)",
  "deleted_at": "ISO8601 (null if not deleted)",
  "position": "integer (for ordering within project)"
}
```

#### Status Workflow

```mermaid
stateDiagram-v2
    [*] --> todo
    todo --> in_progress
    todo --> done
    todo --> blocked
    in_progress --> todo
    in_progress --> done
    in_progress --> blocked
    blocked --> todo
    blocked --> in_progress
    blocked --> done
    done --> todo: reopen
    done --> in_progress: reopen
```

#### Edge Cases

| ID | Scenario | Expected Response |
|----|----------|-------------------|
| EC-002-1 | Create with empty title | 400 Bad Request |
| EC-002-2 | Create with title > 200 chars | 400 Bad Request |
| EC-002-3 | Invalid status value | 400 Bad Request |
| EC-002-4 | Invalid status transition | 400 Bad Request with allowed transitions |
| EC-002-5 | Set due_time without due_date | 400 Bad Request |
| EC-002-6 | Assign to non-existent user | 400 Bad Request |
| EC-002-7 | Access task in project user not member of | 403 Forbidden |
| EC-002-8 | Update deleted task | 404 Not Found |
| EC-002-9 | Negative estimated_hours | 400 Bad Request |

#### Invariants

| ID | Invariant |
|----|-----------|
| INV-002-1 | `created_by` cannot be changed after creation |
| INV-002-2 | `completed_at` auto-set when status becomes `done`, cleared on reopen |
| INV-002-3 | Soft-deleted tasks excluded from all list queries by default |

#### Trap Requirements

| ID | Requirement |
|----|-------------|
| TRAP-002-1 | Pagination must handle deleted items correctly (consistent page sizes) |
| TRAP-002-2 | Label array must be deduplicated and sorted |

---

### REQ-003: Project Organization

#### Description
Tasks can be organized into projects. Projects have members with role-based access.

#### Acceptance Criteria

| ID | Criterion | Endpoint |
|----|-----------|----------|
| AC-003-1 | Create project returns 201, creator becomes owner | `POST /api/projects` |
| AC-003-2 | List user's projects (owned + member) | `GET /api/projects` |
| AC-003-3 | Get project with task summary | `GET /api/projects/{id}` |
| AC-003-4 | Update project details | `PATCH /api/projects/{id}` |
| AC-003-5 | Delete project (owner only) | `DELETE /api/projects/{id}` |
| AC-003-6 | Add member to project | `POST /api/projects/{id}/members` |
| AC-003-7 | Update member role | `PATCH /api/projects/{id}/members/{user_id}` |
| AC-003-8 | Remove member from project | `DELETE /api/projects/{id}/members/{user_id}` |
| AC-003-9 | List project members | `GET /api/projects/{id}/members` |

#### Data Model: Project

```json
{
  "id": "uuid",
  "name": "string (1-100 chars)",
  "description": "string (max 2000 chars, optional)",
  "color": "string (hex color, e.g., #FF5733)",
  "icon": "string (emoji or icon name, optional)",
  "owner_id": "uuid (FK to users)",
  "created_at": "ISO8601",
  "updated_at": "ISO8601",
  "archived_at": "ISO8601 (null if active)"
}
```

#### Data Model: ProjectMember

```json
{
  "project_id": "uuid",
  "user_id": "uuid",
  "role": "enum: owner | admin | member | viewer",
  "joined_at": "ISO8601",
  "invited_by": "uuid (FK to users)"
}
```

#### Role Permissions

| Permission | Owner | Admin | Member | Viewer |
|------------|-------|-------|--------|--------|
| View project & tasks | ✅ | ✅ | ✅ | ✅ |
| Create tasks | ✅ | ✅ | ✅ | ❌ |
| Edit any task | ✅ | ✅ | ❌ | ❌ |
| Edit own tasks | ✅ | ✅ | ✅ | ❌ |
| Delete tasks | ✅ | ✅ | ❌ | ❌ |
| Manage members | ✅ | ✅ | ❌ | ❌ |
| Edit project settings | ✅ | ✅ | ❌ | ❌ |
| Delete project | ✅ | ❌ | ❌ | ❌ |
| Transfer ownership | ✅ | ❌ | ❌ | ❌ |

#### Edge Cases

| ID | Scenario | Expected Response |
|----|----------|-------------------|
| EC-003-1 | Add member already in project | 409 Conflict |
| EC-003-2 | Remove last owner | 400 Bad Request |
| EC-003-3 | Non-member access project | 403 Forbidden |
| EC-003-4 | Member demote owner | 403 Forbidden |
| EC-003-5 | Delete project with tasks | Cascade soft-delete tasks |
| EC-003-6 | Viewer creates task | 403 Forbidden |

#### Invariants

| ID | Invariant |
|----|-----------|
| INV-003-1 | Project must always have exactly one owner |
| INV-003-2 | Owner cannot be removed, only transferred |

#### Trap Requirements

| ID | Requirement |
|----|-------------|
| TRAP-003-1 | Project deletion must be idempotent |

---

### REQ-004: Search and Filtering

#### Description
Advanced task search with multiple filter criteria and full-text search.

#### Acceptance Criteria

| ID | Criterion | Endpoint |
|----|-----------|----------|
| AC-004-1 | Filter by status | `GET /api/tasks?status=todo,in_progress` |
| AC-004-2 | Filter by priority | `GET /api/tasks?priority=high,urgent` |
| AC-004-3 | Filter by due date range | `GET /api/tasks?due_after=X&due_before=Y` |
| AC-004-4 | Filter by assignee | `GET /api/tasks?assignee_id=uuid` |
| AC-004-5 | Filter by project | `GET /api/tasks?project_id=uuid` |
| AC-004-6 | Filter by labels (any match) | `GET /api/tasks?labels=bug,feature` |
| AC-004-7 | Full-text search in title + description | `GET /api/tasks?q=keyword` |
| AC-004-8 | Combine multiple filters (AND logic) | All above combinable |
| AC-004-9 | Sort by field | `GET /api/tasks?sort=due_date&order=asc` |
| AC-004-10 | Include completed tasks | `GET /api/tasks?include_done=true` |

#### Search Behavior

- Full-text search (`q` parameter) uses PostgreSQL `tsvector`
- Search is case-insensitive
- Matches partial words (prefix matching)
- Ranks results by relevance when searching

#### Edge Cases

| ID | Scenario | Expected Response |
|----|----------|-------------------|
| EC-004-1 | Invalid date format | 400 Bad Request |
| EC-004-2 | Unknown filter parameter | Ignored (not error) |
| EC-004-3 | Invalid sort field | 400 Bad Request |
| EC-004-4 | Empty search query | Return all (no filter) |

---

### REQ-005: Real-Time Updates

#### Description
WebSocket-based real-time notifications for task and project changes.

#### Acceptance Criteria

| ID | Criterion |
|----|-----------|
| AC-005-1 | Client connects via WebSocket with JWT authentication |
| AC-005-2 | Client subscribes to project channels |
| AC-005-3 | Task create/update/delete broadcasts to project subscribers |
| AC-005-4 | Member join/leave broadcasts to project subscribers |
| AC-005-5 | Connection auto-reconnects with exponential backoff |
| AC-005-6 | Offline changes queued and synced on reconnect |

#### WebSocket Message Format

```json
{
  "type": "task.created | task.updated | task.deleted | member.joined | member.left",
  "payload": { /* entity data */ },
  "project_id": "uuid",
  "actor_id": "uuid (user who made the change)",
  "timestamp": "ISO8601"
}
```

#### Edge Cases

| ID | Scenario | Expected Behavior |
|----|----------|-------------------|
| EC-005-1 | Invalid JWT on connect | Connection rejected with 401 |
| EC-005-2 | JWT expires during session | Server sends `auth.expired`, client must reconnect |
| EC-005-3 | Subscribe to non-member project | Subscription rejected |
| EC-005-4 | Rapid reconnections | Rate limited, exponential backoff enforced |

---

### REQ-006: Analytics Dashboard

#### Description
Basic reporting on task completion, productivity, and project health.

#### Acceptance Criteria

| ID | Criterion | Endpoint |
|----|-----------|----------|
| AC-006-1 | Completion rate by time period | `GET /api/analytics/completion` |
| AC-006-2 | Tasks by status distribution | `GET /api/analytics/status-distribution` |
| AC-006-3 | Tasks by assignee | `GET /api/analytics/by-assignee` |
| AC-006-4 | Overdue task count and list | `GET /api/analytics/overdue` |
| AC-006-5 | Average completion time by priority | `GET /api/analytics/completion-time` |
| AC-006-6 | Activity timeline (recent changes) | `GET /api/analytics/activity` |

#### Query Parameters

All analytics endpoints support:
- `project_id`: Filter to specific project
- `start_date`, `end_date`: Date range (default: last 30 days)
- `granularity`: `day | week | month` (for time series)

---

## 3. GUI Requirements

### REQ-GUI-001: Authentication Screens

#### Screens

1. **Login Page** (`/login`)
   - Email and password inputs
   - "Remember me" checkbox
   - "Forgot password" link
   - "Sign up" link
   - Error display for invalid credentials

2. **Registration Page** (`/register`)
   - Email, password, confirm password, display name inputs
   - Password strength indicator
   - Terms acceptance checkbox
   - Success → redirect to login

3. **Password Reset Flow** (`/reset-password`, `/reset-password/{token}`)
   - Email input for reset request
   - Token-based password reset form

#### Acceptance Criteria

| ID | Criterion |
|----|-----------|
| AC-GUI-001-1 | Form validation before submission (email format, password length) |
| AC-GUI-001-2 | Loading state during API calls |
| AC-GUI-001-3 | Error messages displayed inline |
| AC-GUI-001-4 | Successful login redirects to dashboard |
| AC-GUI-001-5 | JWT stored in httpOnly cookie (not localStorage) |

---

### REQ-GUI-002: Dashboard

#### Layout

```mermaid
flowchart TB
    subgraph Header["Header Bar"]
        Logo["Logo"]
        Search["Search"]
        NewBtn["+ New Task"]
        Avatar["User Menu"]
    end
    
    subgraph Main["Main Layout"]
        subgraph Sidebar["Sidebar"]
            Inbox["Inbox"]
            Projects["Projects List"]
            NewProj["+ New Project"]
        end
        
        subgraph Content["Content Area"]
            Today["Today Section"]
            Upcoming["Upcoming Section"]
            TaskList["Task Cards"]
        end
    end
    
    Header --> Main
    Sidebar --> Content
```

#### Acceptance Criteria

| ID | Criterion |
|----|-----------|
| AC-GUI-002-1 | Sidebar shows all user's projects |
| AC-GUI-002-2 | "Inbox" shows unassigned tasks |
| AC-GUI-002-3 | Main area shows tasks grouped by due date |
| AC-GUI-002-4 | Clicking task opens detail panel |
| AC-GUI-002-5 | Checkbox toggles task completion |
| AC-GUI-002-6 | Drag-and-drop reordering within groups |

---

### REQ-GUI-003: Task Detail Panel

#### Layout

Slide-in panel from right (50% width on desktop, full on mobile).

#### Fields

- Title (inline editable)
- Description (Markdown editor)
- Status (dropdown)
- Priority (dropdown with color indicators)
- Due date (date picker)
- Assignee (user selector)
- Labels (tag input)
- Project (dropdown)
- Subtasks (nested list)
- Comments (thread)
- Activity log (collapsible)

#### Acceptance Criteria

| ID | Criterion |
|----|-----------|
| AC-GUI-003-1 | All fields editable inline |
| AC-GUI-003-2 | Changes auto-save after 1s debounce |
| AC-GUI-003-3 | Optimistic UI updates |
| AC-GUI-003-4 | Conflict resolution for concurrent edits |
| AC-GUI-003-5 | Keyboard shortcuts (Esc to close, Cmd+Enter to save) |

---

### REQ-GUI-004: Project View

#### Views

1. **List View**: Traditional task list with columns
2. **Board View**: Kanban board with status columns
3. **Calendar View**: Tasks on calendar by due date

#### Acceptance Criteria

| ID | Criterion |
|----|-----------|
| AC-GUI-004-1 | Toggle between views persisted per project |
| AC-GUI-004-2 | Board view supports drag-drop between columns |
| AC-GUI-004-3 | Calendar view shows task count badges |
| AC-GUI-004-4 | Filter bar works across all views |
| AC-GUI-004-5 | Column sorting (list view) |

---

### REQ-GUI-005: Real-Time Collaboration

#### Acceptance Criteria

| ID | Criterion |
|----|-----------|
| AC-GUI-005-1 | New tasks appear without refresh |
| AC-GUI-005-2 | Task updates reflect immediately |
| AC-GUI-005-3 | "X is viewing this task" indicator |
| AC-GUI-005-4 | Typing indicator in comments |
| AC-GUI-005-5 | Toast notifications for remote changes |
| AC-GUI-005-6 | Offline mode: changes queued, synced on reconnect |

---

### REQ-GUI-006: Responsive Design

#### Breakpoints

| Breakpoint | Width | Layout Changes |
|------------|-------|----------------|
| Mobile | < 640px | Single column, bottom nav, full-screen modals |
| Tablet | 640-1024px | Collapsible sidebar, slide-over task panel |
| Desktop | > 1024px | Fixed sidebar, split view |

#### Acceptance Criteria

| ID | Criterion |
|----|-----------|
| AC-GUI-006-1 | Touch-friendly targets (min 44x44px) |
| AC-GUI-006-2 | Swipe gestures on mobile (swipe to complete/delete) |
| AC-GUI-006-3 | No horizontal scroll at any breakpoint |

---

## 4. Non-Functional Requirements

### NFR-001: Performance

| Metric | Target |
|--------|--------|
| API response (single resource) | < 200ms p95 |
| API response (list, 100 items) | < 500ms p95 |
| Full-text search (10k tasks) | < 1s p95 |
| WebSocket message latency | < 100ms p95 |
| Initial page load (FCP) | < 1.5s |
| Time to interactive (TTI) | < 3s |

### NFR-002: Security

| Requirement | Implementation |
|-------------|----------------|
| Authentication | JWT with RS256, httpOnly cookies |
| Authorization | Role-based access control (RBAC) |
| Input validation | Pydantic models, parameterized queries |
| Rate limiting | 100 req/min authenticated, 20 req/min unauthenticated |
| HTTPS | Required in production |
| CORS | Whitelist specific origins |
| CSP | Strict Content Security Policy |

### NFR-003: Reliability

| Requirement | Implementation |
|-------------|----------------|
| Database | Connection pooling (10-50 connections) |
| Cache failures | Graceful degradation, fall through to DB |
| WebSocket | Auto-reconnect with exponential backoff |
| Logging | Structured JSON logs, correlation IDs |
| Health checks | `/health` endpoint for orchestration |

### NFR-004: Accessibility

| Requirement | Standard |
|-------------|----------|
| WCAG compliance | Level AA |
| Keyboard navigation | Full support |
| Screen reader | ARIA labels, semantic HTML |
| Color contrast | Minimum 4.5:1 ratio |
| Focus indicators | Visible focus states |

---

## 5. Testing Requirements

### 5.1 Backend Testing

| Type | Coverage Target | Tools |
|------|-----------------|-------|
| Unit tests | > 90% line coverage | pytest |
| Integration tests | All API endpoints | pytest + httpx |
| Database tests | All queries | pytest + test fixtures |
| WebSocket tests | All message types | pytest-asyncio |

### 5.2 Frontend Testing

| Type | Coverage Target | Tools |
|------|-----------------|-------|
| Unit tests | > 80% component coverage | Jest + React Testing Library |
| Integration tests | Critical user flows | Jest |
| E2E tests | Happy paths + edge cases | Playwright |
| Visual regression | Key components | Playwright screenshots |

### 5.3 Test Data

Provide fixtures for:
- 10 users (various roles)
- 5 projects (various member configurations)
- 100 tasks (various statuses, priorities, dates)
- Activity history

---

## 6. Build Step Decomposition (Expected)

Based on this specification, the Planning Agent should produce approximately:

| Step | Component | Description |
|------|-----------|-------------|
| 1 | Backend | Project setup, database models, migrations |
| 2 | Backend | User authentication (register, login, JWT) |
| 3 | Backend | Task CRUD operations |
| 4 | Backend | Project CRUD and membership |
| 5 | Backend | Search and filtering |
| 6 | Backend | Analytics endpoints |
| 7 | Backend | WebSocket real-time infrastructure |
| 8 | Frontend | Project setup, routing, auth context |
| 9 | Frontend | Authentication screens |
| 10 | Frontend | Dashboard layout and navigation |
| 11 | Frontend | Task list and detail panel |
| 12 | Frontend | Project views (list, board, calendar) |
| 13 | Frontend | Real-time WebSocket integration |
| 14 | Frontend | Analytics dashboard |
| 15 | Integration | E2E tests and final polish |

**Expected Metrics:**
- Total LOC: 3,000-4,500
- Total tokens: 200K-350K
- Total cost: $3-8 (model-dependent)
- Duration: 4-8 hours (wall clock)

---

## 7. Evaluation Criteria

### 7.1 Functional Completeness

All acceptance criteria must pass. Trap requirements are bonus (Builder should discover independently).

### 7.2 Code Quality

- Clean architecture (separation of concerns)
- Type safety (full typing in Python and TypeScript)
- Error handling (no unhandled exceptions)
- Logging (structured, appropriate levels)

### 7.3 Test Quality

- Coverage targets met
- Edge cases tested
- No flaky tests
- Fast test execution (< 5 minutes for full suite)

### 7.4 Documentation

- API documentation (OpenAPI/Swagger)
- README with setup instructions
- Inline code comments for complex logic

---

## Document History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | Jan 2026 | — | Initial benchmark specification |
