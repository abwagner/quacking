-- VDD Project Tracker SQLite Schema
-- Location: /vdd-orchestrator/projects/{project-id}/tracker/findings.db
--
-- This schema supports the SQLite + Markdown Export tracker option
-- (Section 5.2 of the TDD)

-- ============================================================================
-- FINDINGS TABLE
-- ============================================================================
-- Stores all adversary findings from code reviews

CREATE TABLE findings (
    id TEXT PRIMARY KEY,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    step_id TEXT NOT NULL,
    commit_hash TEXT NOT NULL,

    -- Classification
    category TEXT NOT NULL,        -- spec_violation, logic_gap, edge_case, security, performance, test_gap
    severity TEXT NOT NULL,        -- critical, high, medium, low
    confidence REAL,               -- 0.0 to 1.0
    blocking BOOLEAN DEFAULT TRUE,

    -- Content
    code_location TEXT,            -- file:line format
    description TEXT NOT NULL,
    evidence TEXT,

    -- Resolution
    status TEXT DEFAULT 'open',    -- open, resolved, deferred, wont_fix
    resolution_step TEXT,          -- Step where this was addressed

    -- Linking
    pattern_id TEXT,               -- Links to recurring pattern
    history_node_id TEXT,          -- Links to process history DAG

    FOREIGN KEY (pattern_id) REFERENCES patterns(id)
);

-- Index for common queries
CREATE INDEX idx_findings_step ON findings(step_id);
CREATE INDEX idx_findings_status ON findings(status);
CREATE INDEX idx_findings_severity ON findings(severity);
CREATE INDEX idx_findings_category ON findings(category);


-- ============================================================================
-- PATTERNS TABLE
-- ============================================================================
-- Tracks recurring issue patterns for trend analysis

CREATE TABLE patterns (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT,
    finding_count INTEGER DEFAULT 0,
    first_seen TIMESTAMP,
    last_seen TIMESTAMP
);


-- ============================================================================
-- SPEC CHANGES TABLE
-- ============================================================================
-- Tracks all specification change proposals and their outcomes

CREATE TABLE spec_changes (
    id TEXT PRIMARY KEY,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    step_id TEXT NOT NULL,

    -- Change details
    change_type TEXT NOT NULL,     -- addition, clarification, correction
    section TEXT NOT NULL,
    proposed_text TEXT NOT NULL,
    rationale TEXT,

    -- Evaluation
    decision TEXT,                 -- approved, rejected, escalated
    evaluator TEXT,                -- spec_adversary, human
    canonical_citations TEXT,      -- JSON array of requirement IDs

    -- Application
    applied_to_builder_spec BOOLEAN DEFAULT FALSE,
    applied_at TIMESTAMP
);

-- Index for common queries
CREATE INDEX idx_spec_changes_step ON spec_changes(step_id);
CREATE INDEX idx_spec_changes_decision ON spec_changes(decision);


-- ============================================================================
-- GITHUB SYNC CACHE (for Option B integration)
-- ============================================================================
-- Maps VDD objects to GitHub Issues for bidirectional sync

CREATE TABLE github_mappings (
    vdd_id TEXT NOT NULL,
    vdd_type TEXT NOT NULL,        -- finding, spec_change, step
    github_issue_number INTEGER NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_synced_at TIMESTAMP,

    PRIMARY KEY (vdd_id, vdd_type)
);

CREATE TABLE github_sync_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Initialize sync state
INSERT INTO github_sync_state (key, value) VALUES ('last_sync_time', '1970-01-01T00:00:00Z');


-- ============================================================================
-- VIEWS FOR COMMON QUERIES
-- ============================================================================

-- Open blocking findings by severity
CREATE VIEW v_open_blocking AS
SELECT * FROM findings
WHERE status = 'open' AND blocking = TRUE
ORDER BY
    CASE severity
        WHEN 'critical' THEN 1
        WHEN 'high' THEN 2
        WHEN 'medium' THEN 3
        WHEN 'low' THEN 4
    END;

-- Finding counts by category
CREATE VIEW v_findings_by_category AS
SELECT
    category,
    COUNT(*) as total,
    SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END) as open_count,
    SUM(CASE WHEN status = 'resolved' THEN 1 ELSE 0 END) as resolved_count
FROM findings
GROUP BY category;

-- Spec change approval rate
CREATE VIEW v_spec_change_stats AS
SELECT
    COUNT(*) as total_proposed,
    SUM(CASE WHEN decision = 'approved' THEN 1 ELSE 0 END) as approved,
    SUM(CASE WHEN decision = 'rejected' THEN 1 ELSE 0 END) as rejected,
    SUM(CASE WHEN decision = 'escalated' THEN 1 ELSE 0 END) as escalated,
    ROUND(
        CAST(SUM(CASE WHEN decision = 'approved' THEN 1 ELSE 0 END) AS REAL) /
        NULLIF(COUNT(*), 0) * 100,
        2
    ) as approval_rate_pct
FROM spec_changes;
