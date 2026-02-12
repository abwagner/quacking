# Quacking Documentation

Quacking is a Verification-Driven Development (VDD) Framework - a multi-agent orchestration system for high-integrity software engineering.

## Documentation Index

### Getting Started

- [Installation](installation.md) - How to install and configure Quacking
- [Quick Start](quickstart.md) - Get started with your first VDD project

### Configuration

- [Configuration Guide](configuration.md) - Complete configuration reference
- [CI/CD Configuration](ci_configuration.md) - Setting up hooks and runners

### Architecture

- [System Architecture](architecture.md) - Overview of the VDD system
- [Agent Roles](agents.md) - Description of each agent type

### API Reference

- [CLI Reference](cli_reference.md) - Command line interface documentation
- [WebSocket Protocol](websocket_protocol.md) - Daemon mode WebSocket API specification

### GUI

- [GUI Design](Quacking_GUI_Design.md) - Conceptual design and shared concepts
- [Streamlit GUI](Quacking_GUI_Streamlit.md) - Streamlit GUI implementation (legacy)
- [NiceGUI GUI](Quacking_GUI_NiceGUI.md) - NiceGUI GUI implementation (primary)
- [Troubleshooting](Troubleshooting.md) - Common issues and solutions

### Integrations

- [GitHub Projects](Quacking_GitHub_Projects_Integration.md) - Optional GitHub Projects integration

### Development

- [Contributing](contributing.md) - How to contribute to Quacking
- [Testing](testing.md) - Running and writing tests

## Quick Links

### CLI Commands

```bash
# Initialize a new project
quacking init [project-name] --spec path/to/spec.md

# Run orchestration
quacking run --spec path/to/canonical.md

# Check status
quacking status

# Pause/Resume
quacking pause
quacking resume

# View escalations
quacking escalations

# Resolve escalation
quacking escalations --resolve ESC-001 --decision 0

# Run CI hooks
quacking ci pre-commit
quacking ci post-commit <commit-hash>

# Start daemon mode
quacking daemon --port 8765

# Launch GUI dashboard
quacking gui

# System check
quacking doctor
```

### Configuration Example

```toml
# quacking.toml

[project]
id = "my-project"
name = "My Project"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."

[models]
planning = "claude-opus-4-5"
builder = "claude-sonnet-4-5"
reviewer = "claude-opus-4-5"
spec_manager = "claude-sonnet-4-5"

[agents.builder]
max_tokens_per_step = 50000
temperature = 0.7

[agents.reviewer]
temperature = 0.3
batch_size = 3

[ci]
pre_commit_timeout_seconds = 30
post_commit_timeout_seconds = 300

[[ci.pre_commit_hooks]]
name = "ruff-check"
command = "ruff check ."
blocking = true
timeout_seconds = 10

[[ci.pre_commit_hooks]]
name = "mypy"
command = "mypy src/"
blocking = true
timeout_seconds = 30

[[ci.post_commit_runners]]
name = "pytest"
command = "pytest --cov=src --cov-report=term"
blocking = true
timeout_seconds = 300
produces_coverage = true

[ci.coverage]
minimum_overall = 80.0
minimum_new_code = 90.0
fail_on_decrease = true
```

## Version

Current version: **0.1.0**
