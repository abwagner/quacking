"""Tests for GUIFinding data model and client methods."""

import json
from unittest.mock import AsyncMock

from quacking.gui_next.client import GUIFinding


class TestGUIFindingDataModel:
    """Tests for GUIFinding dataclass."""

    def test_full_creation(self):
        f = GUIFinding(
            id="f-01",
            step_id="step-03",
            category="spec_compliance",
            severity="high",
            description="Missing required field validation",
            blocking=True,
            code_location="src/api.py:42",
            evidence="No check for empty name field",
            dimension="spec_compliance",
            status="open",
        )
        assert f.id == "f-01"
        assert f.blocking is True
        assert f.severity == "high"
        assert f.dimension == "spec_compliance"

    def test_minimal_creation(self):
        f = GUIFinding(id="f-01", step_id="step-01")
        assert f.category == ""
        assert f.severity == "medium"
        assert f.blocking is False
        assert f.status == "open"
        assert f.dimension == ""

    def test_from_dict_full(self):
        data = {
            "id": "f-02",
            "step_id": "step-04",
            "category": "code_quality",
            "severity": "low",
            "description": "Unused import",
            "blocking": False,
            "code_location": "src/models.py:1",
            "evidence": "import os is never used",
            "dimension": "code_quality",
            "status": "resolved",
        }
        f = GUIFinding.from_dict(data)
        assert f.id == "f-02"
        assert f.severity == "low"
        assert f.status == "resolved"
        assert f.dimension == "code_quality"

    def test_from_dict_minimal(self):
        f = GUIFinding.from_dict({"id": "f-03", "step_id": "step-01"})
        assert f.severity == "medium"
        assert f.blocking is False
        assert f.description == ""

    def test_severity_order(self):
        """Findings should be sortable by severity."""
        severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        findings = [
            GUIFinding(id="1", step_id="s1", severity="low"),
            GUIFinding(id="2", step_id="s1", severity="critical"),
            GUIFinding(id="3", step_id="s1", severity="high"),
            GUIFinding(id="4", step_id="s1", severity="medium"),
        ]
        sorted_findings = sorted(findings, key=lambda f: severity_order.get(f.severity, 99))
        assert [f.severity for f in sorted_findings] == [
            "critical", "high", "medium", "low"
        ]

    def test_group_by_severity(self):
        findings = [
            GUIFinding(id="1", step_id="s1", severity="high"),
            GUIFinding(id="2", step_id="s1", severity="low"),
            GUIFinding(id="3", step_id="s1", severity="high"),
        ]
        groups: dict[str, list[GUIFinding]] = {}
        for f in findings:
            groups.setdefault(f.severity, []).append(f)
        assert len(groups["high"]) == 2
        assert len(groups["low"]) == 1

    def test_group_by_step(self):
        findings = [
            GUIFinding(id="1", step_id="s1", severity="high"),
            GUIFinding(id="2", step_id="s2", severity="low"),
            GUIFinding(id="3", step_id="s1", severity="medium"),
        ]
        groups: dict[str, list[GUIFinding]] = {}
        for f in findings:
            groups.setdefault(f.step_id, []).append(f)
        assert len(groups["s1"]) == 2
        assert len(groups["s2"]) == 1

    def test_filter_blocking_only(self):
        findings = [
            GUIFinding(id="1", step_id="s1", blocking=True),
            GUIFinding(id="2", step_id="s1", blocking=False),
            GUIFinding(id="3", step_id="s1", blocking=True),
        ]
        blocking = [f for f in findings if f.blocking]
        assert len(blocking) == 2


class TestFindingsClient:
    """Tests for client findings methods."""

    async def test_get_step_findings_returns_list(self, mock_client, mock_ws):
        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result({
                    "type": "step_findings",
                    "request_id": req_id,
                    "data": [
                        {
                            "id": "f1",
                            "step_id": "step-01",
                            "category": "code_quality",
                            "severity": "high",
                            "description": "Missing error handling",
                            "blocking": True,
                        },
                        {
                            "id": "f2",
                            "step_id": "step-01",
                            "severity": "low",
                            "description": "Minor style issue",
                        },
                    ],
                })

        mock_ws.send = AsyncMock(side_effect=fake_send)
        findings = await mock_client.get_step_findings("step-01")

        assert len(findings) == 2
        assert isinstance(findings[0], GUIFinding)
        assert findings[0].id == "f1"
        assert findings[0].blocking is True
        assert findings[1].severity == "low"

    async def test_get_step_findings_error_returns_empty(self, mock_client, mock_ws):
        mock_ws.send = AsyncMock(side_effect=Exception("connection lost"))
        findings = await mock_client.get_step_findings("step-01")
        assert findings == []

    async def test_get_project_findings_returns_list(self, mock_client, mock_ws):
        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result({
                    "type": "project_findings",
                    "request_id": req_id,
                    "data": [
                        {"id": "f1", "step_id": "s1", "severity": "high"},
                    ],
                })

        mock_ws.send = AsyncMock(side_effect=fake_send)
        findings = await mock_client.get_project_findings("proj-1")

        assert len(findings) == 1
        assert findings[0].step_id == "s1"

    async def test_get_project_findings_error_returns_empty(self, mock_client, mock_ws):
        mock_ws.send = AsyncMock(side_effect=Exception("timeout"))
        findings = await mock_client.get_project_findings("proj-1")
        assert findings == []
