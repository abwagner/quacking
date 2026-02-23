"""Shared fixtures for gui_next tests."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from quacking.gui_next.client import (
    AgentMetricsSummary,
    AsyncQuackingDaemonClient,
    Escalation,
    Metrics,
    PendingApproval,
    StepProgress,
)
from quacking.gui_next.state import AppState


@pytest.fixture
def mock_ws():
    """Create a mock WebSocket connection."""
    ws = AsyncMock()
    ws.close = AsyncMock()
    ws.send = AsyncMock()
    # Default: no messages (empty async iterator)
    ws.__aiter__ = MagicMock(
        return_value=AsyncMock(__anext__=AsyncMock(side_effect=StopAsyncIteration))
    )
    return ws


@pytest.fixture
async def mock_client(mock_ws):
    """Create an AsyncQuackingDaemonClient with a mocked WebSocket.

    Bypasses real connect by injecting the mock ws directly.
    """
    with patch("quacking.gui_next.client.ws_connect", return_value=mock_ws):
        client = AsyncQuackingDaemonClient("ws://localhost:8765")
        # Manually set up the client as if connected, but don't start the listener
        # (it would block on the empty async iterator)
        client._ws = mock_ws
        client._running = True
        yield client
        client._running = False
        client._ws = None


@pytest.fixture
def app_state():
    """Create a fresh AppState instance."""
    return AppState()


@pytest.fixture
def sample_steps():
    """Create a list of sample StepProgress in various statuses."""
    return [
        StepProgress(
            step_id="step-01",
            description="Set up project structure",
            status="completed",
            commit_hash="abc123",
            files_changed=["pyproject.toml", "src/__init__.py"],
        ),
        StepProgress(
            step_id="step-02",
            description="Implement data models",
            status="completed",
            commit_hash="def456",
            files_changed=["src/models.py", "tests/test_models.py"],
        ),
        StepProgress(
            step_id="step-03",
            description="Build API endpoints",
            status="in_progress",
            current_activity="Running CI tests",
            files_changed=["src/api.py"],
            retry_count=1,
        ),
        StepProgress(
            step_id="step-04",
            description="Add authentication",
            status="pending",
            dependencies=["step-03"],
        ),
        StepProgress(
            step_id="step-05",
            description="Create frontend views",
            status="failed",
            retry_count=3,
            files_changed=["src/views.py"],
        ),
    ]


@pytest.fixture
def sample_escalations():
    """Create sample escalation objects."""
    return [
        Escalation(
            id="esc-01",
            type="ci_failure",
            urgency="high",
            step_id="step-03",
            question="CI tests failing after 3 retries. Should I skip this test?",
            context="pytest test_api.py::test_auth_flow - AssertionError",
        ),
        Escalation(
            id="esc-02",
            type="clarification",
            urgency="medium",
            step_id="step-04",
            question="Should authentication use JWT or session-based approach?",
            options=[
                {"id": "jwt", "label": "JWT tokens"},
                {"id": "session", "label": "Session-based"},
            ],
        ),
    ]


@pytest.fixture
def sample_metrics():
    """Create a Metrics object with per-agent breakdown."""
    return Metrics(
        total_input_tokens=150_000,
        total_output_tokens=50_000,
        total_cost=2.50,
        by_agent={
            "builder": AgentMetricsSummary(
                agent_type="builder",
                input_tokens=100_000,
                output_tokens=35_000,
                total_tokens=135_000,
                cost=1.80,
                invocations=12,
            ),
            "code_reviewer": AgentMetricsSummary(
                agent_type="code_reviewer",
                input_tokens=40_000,
                output_tokens=12_000,
                total_tokens=52_000,
                cost=0.55,
                invocations=5,
            ),
            "planning": AgentMetricsSummary(
                agent_type="planning",
                input_tokens=10_000,
                output_tokens=3_000,
                total_tokens=13_000,
                cost=0.15,
                invocations=1,
            ),
        },
    )


@pytest.fixture
def sample_approvals():
    """Create sample PendingApproval objects."""
    return [
        PendingApproval(
            id="apr-01",
            agent_type="builder",
            step_id="step-03",
            phase="build",
            model="claude-sonnet-4-6",
            system_prompt_preview="You are a code builder...",
            user_message_preview="Implement the API endpoint for...",
            messages_count=5,
        ),
        PendingApproval(
            id="apr-02",
            agent_type="code_reviewer",
            step_id="step-02",
            phase="review",
            model="claude-sonnet-4-6",
            system_prompt_preview="You are a code reviewer...",
            user_message_preview="Review the following code changes...",
            messages_count=3,
        ),
    ]


@pytest.fixture
def populated_app_state(app_state, sample_steps, sample_escalations, sample_metrics):
    """An AppState pre-loaded with sample data."""
    app_state.connected = True
    app_state.project_name = "test-project"
    app_state.project_folder = "/tmp/test-project"
    app_state.project_id = "test-project-001"
    app_state.phase = "building"
    app_state.current_step = "step-03"
    app_state.steps_completed = 2
    app_state.steps_total = 5
    app_state.update_steps(sample_steps)
    app_state.update_escalations(sample_escalations)
    app_state.update_metrics(sample_metrics)
    return app_state
