# Feud TDD - Areas Requiring Further Definition

**Generated:** January 18, 2026
**Last Updated:** January 18, 2026
**Source:** Review of Feud_TDD.md v0.7+

---

## Completed Items

The following items have been addressed in the TDD:

- [x] **1.1 Broken URL** - Fixed gist URL (line 15)
- [x] **1.2 Repository Isolation** - Added Section 4.6.1 with implementation options comparison
- [x] **1.3 Escalation Workflow** - Added Section 4.10 with file-based and API-based pathways
- [x] **3.1 Error Recovery/Rollback** - Added Section 4.11 with full recovery procedures
- [x] **3.3 Security** - Added Section 6.4 Security Considerations
- [x] **3.4 Deployment Options** - Added Section 4.12 with local/container/uv comparison
- [x] **3.5 Data Retention** - Added Section 4.13 Data Retention & Cleanup
- [x] **4.3 CLI Interface** - Added Section 4.14 CLI Interface

---

## Open Questions Requiring Decisions

These questions were raised in the new sections and need human input:

### Security (Section 6.4.5)
> **Q1:** Should the orchestrator support multi-user authentication, or is single-user (the human developer) sufficient for initial implementation?

> **Q2:** Should generated code be scanned for secrets (hardcoded API keys, passwords) before commit, or is this the responsibility of the Code Adversary?

> **Q3:** What level of sandboxing is appropriate for running generated tests? Options range from none (trust Builder) to full VM isolation (maximum security, high overhead).

### Data Retention (Section 4.13.6)
> **Q1:** Should cleanup run automatically on a schedule, or only on manual trigger?

> **Q2:** For git history, should we support shallow clones or history rewriting for archived projects?

> **Q3:** Should findings ever be deleted, or are they permanent audit records?

### CLI Interface (Section 4.14.7)
> **Q1:** Should the CLI support a "daemon mode" with Unix socket/HTTP API for IDE integration?

> **Q2:** Should there be a `vdd doctor` command for prerequisites checking?

> **Q3:** For interactive mode, should we support command history persistence and tab completion?

---

## Remaining TODO Items

### Priority 2: Empirical Values (Require Benchmarking)
These will be determined after running the benchmark project:

- [ ] **2.1 Model Selection Defaults** - Section 8.A
- [ ] **2.2 Effectiveness KPI Targets** - Section 10.2
- [ ] **2.3 Batching Configuration** - Section 11.4

### Priority 3: Deferred Items

- [ ] **3.2 Multi-Project Orchestration** - Deferred; focus on single-project for now

### Priority 4: Implementation (Post-TDD)

- [ ] **4.1 Orchestrator Test Suite** - Implement tests per Section 4.9
- [ ] **4.2 GitHub Projects Setup Automation** - Create setup scripts per Section 5.3.4

### Priority 5: Documentation (Post-Implementation)

- [ ] **5.1 Getting Started Guide** - Quickstart documentation
- [ ] **5.2 Troubleshooting Guide** - Common issues and solutions
- [ ] **5.3 Configuration Reference** - Complete config documentation

---

## New Sections Added

Summary of structural changes to the TDD:

| Section | Title | Content |
|---------|-------|---------|
| 4.6.1 | Isolation Implementation Options | Comparison table and recommended approach |
| 4.10 | Escalation Handler | Types, file-based, API-based, timeout behavior |
| 4.11 | Error Recovery & Rollback | Failure categories, retry policy, checkpoints, rollback |
| 4.12 | Deployment Options | Local, uv, Docker Compose comparisons |
| 4.13 | Data Retention & Cleanup | Policies, automatic cleanup, storage estimation |
| 4.14 | CLI Interface | Commands, interactive mode, config file, exit codes |
| 6.4 | Security Considerations | API keys, prompt injection, audit logging, network |

---

## Notes

### Section Numbering
Section numbering was corrected. The document now follows:
- Section 2: System Architecture (2.1-2.5)
- Section 3: Dual Specification Architecture (3.1-3.4)
- Section 4: Custom Orchestrator Design (4.1-4.14)
- Section 5+: Unchanged from original

### Files Already Created
All referenced files in `prompts/`, `schemas/`, and `pseudocode/` directories exist.
