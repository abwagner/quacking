# Quacking Troubleshooting Guide

**Version:** 0.1
**Last Updated:** January 19, 2026

---

## Table of Contents

1. [Quick Diagnostics](#quick-diagnostics)
2. [Installation Issues](#installation-issues)
3. [Daemon Issues](#daemon-issues)
4. [GUI Issues](#gui-issues)
5. [Orchestration Issues](#orchestration-issues)
6. [Authentication Issues](#authentication-issues)
7. [GitHub Integration Issues](#github-integration-issues)

---

## Quick Diagnostics

Run the built-in diagnostic tool to check your setup:

```bash
quacking doctor
```

This checks:

- Python version (requires 3.11+)
- Git installation
- Anthropic API key
- Configuration file
- Required dependencies

---

## Installation Issues

### "Command not found: quacking"

**Cause:** Quacking is not installed or not in your PATH.

**Solution:**

```bash
# Install with uv
uv pip install quacking

# Or install from source
cd quacking
uv sync
```

Ensure your Python bin directory is in PATH:

```bash
# Check where quacking is installed
uv run which quacking

# Add to PATH if needed
export PATH="$HOME/.local/bin:$PATH"
```

### "Missing GUI dependencies"

**Cause:** GUI extras not installed.

**Solution:**

```bash
uv sync --extra gui
```

### "ModuleNotFoundError: No module named 'anthropic'"

**Cause:** Core dependencies not installed.

**Solution:**

```bash
uv sync
```

---

## Daemon Issues

### "Cannot connect to daemon"

**Symptoms:**

- GUI shows "Not connected"
- Client operations timeout

**Solutions:**

1. **Check if daemon is running:**

   ```bash
   # Start daemon in a terminal
   uv run quacking daemon

   # Check port is listening
   lsof -i :8765
   ```

2. **Check for port conflicts:**

   ```bash
   # Use a different port
   uv run quacking daemon --port 8766
   uv run quacking gui --daemon-url ws://localhost:8766
   ```

3. **Firewall issues:**
   - Ensure localhost connections are allowed
   - Try `127.0.0.1` instead of `localhost`

### "Daemon starts but GUI shows 'Not Started'"

**Cause:** The project hasn't been initialized or orchestration hasn't started.

**Solution:**

1. Initialize a project:

   ```bash
   quacking init my-project
   ```

2. Create and start a project via GUI:
   - Click "Create New Project"
   - Enter project details and specification
   - Click "Create & Start"

### "Timeout waiting for response"

**Cause:** Daemon message handling is slow or stuck.

**Solutions:**

1. **Restart the daemon:**

   ```bash
   # Stop with Ctrl+C
   # Restart
   uv run quacking daemon
   ```

2. **Check daemon logs:** Look for error messages in the terminal running the daemon.

3. **Increase timeout (client code):**

   ```python
   client._send_request("status", timeout=10.0)
   ```

---

## GUI Issues

### "Streamlit loading spinner never stops"

**Cause:** WebSocket connection issues or daemon not responding.

**Solutions:**

1. **Refresh the browser** (Ctrl+R or Cmd+R)

2. **Check daemon is running** (see above)

3. **Clear Streamlit cache:**

   ```bash
   rm -rf ~/.streamlit/cache
   ```

4. **Restart GUI:**

   ```bash
   # Stop with Ctrl+C
   uv run quacking gui
   ```

### "TypeError: cannot unpack non-iterable bool object"

**Cause:** Version mismatch between cached client and new return types.

**Solution:** Refresh the browser to clear Streamlit session state.

### Mermaid diagrams not rendering

**Cause:** `streamlit-mermaid` package issue or invalid mermaid syntax.

**Solutions:**

1. **Check mermaid syntax:** Validate at [Mermaid Live Editor](https://mermaid.live)

2. **Reinstall package:**

   ```bash
   uv pip install --force-reinstall streamlit-mermaid
   ```

3. **Use fallback rendering:** The GUI shows mermaid source in a code block if rendering fails.

### "st.file_uploader not working"

**Cause:** Browser security restrictions or upload size limits.

**Solutions:**

1. **Check file size:** Default limit is 200MB. Adjust in `.streamlit/config.toml`:

   ```toml
   [server]
   maxUploadSize = 500
   ```

2. **Try different browser:** Some browsers have stricter security.

### NiceGUI: Connection Lost / Reconnection

**Cause:** Daemon restarted, network interruption, or process crash.

**Behavior:** The NiceGUI client automatically reconnects with exponential backoff (1s → 2s → 4s → ... → 60s max). During reconnection:

- All pending API requests are rejected with `ConnectionError`
- A `connection.restored` event is dispatched when reconnection succeeds
- All panels auto-refresh after reconnection

**If auto-reconnect fails:**

1. **Check daemon is running:**

   ```bash
   quacking daemon --port 8765
   ```

2. **Change daemon URL in sidebar:** Update the Daemon URL field in the sidebar Settings and click Apply.

3. **Restart the GUI:**

   ```bash
   uv run quacking gui-next --port 8080
   ```

### NiceGUI: Rate Limit Warning Persists

**Cause:** The daemon is hitting Anthropic API rate limits.

**Behavior:** A yellow warning badge appears in the status panel and auto-clears after the wait period.

**Solutions:**

1. **Wait:** Rate limits are temporary; the badge clears automatically.
2. **Check your API plan:** Higher tiers have higher rate limits.
3. **Pause orchestration** to let rate limits reset.

### NiceGUI: Authentication Failed

**Cause:** Auth token mismatch between GUI and daemon.

**Solutions:**

1. **Start daemon with token:**

   ```bash
   quacking daemon --auth-token my-secret-token
   ```

2. **Set token in GUI:** Pass `--auth-token` when starting the GUI, or set it programmatically before connecting.

---

## Orchestration Issues

### "Planning phase never completes"

**Cause:** API rate limiting, network issues, or spec parsing errors.

**Solutions:**

1. **Check API key validity:**

   ```bash
   quacking doctor
   ```

2. **Check spec format:** Ensure canonical spec is valid markdown.

3. **Check daemon logs** for API errors or exceptions.

### "Build steps not starting after planning"

**Cause:** Orchestration not properly integrated with daemon.

**Solution:** Ensure you're running the latest daemon code:

```bash
# Pull latest changes
git pull

# Restart daemon
uv run quacking daemon
```

The daemon should show "orchestration.started" event when a project begins.

### "Step failed with no error message"

**Cause:** Exception during step execution wasn't logged.

**Solutions:**

1. **Check state file:**

   ```bash
   cat .quacking/projects/<project-id>/state.json
   ```

2. **Check history:**

   ```bash
   quacking history --format table
   ```

3. **Enable verbose logging:** Set environment variable:

   ```bash
   export QUACKING_DEBUG=1
   uv run quacking daemon
   ```

### "Escalation not resolving"

**Cause:** Resolution not being saved or applied.

**Solutions:**

1. **Check escalation exists:**

   ```bash
   quacking escalations
   ```

2. **Resolve via CLI:**

   ```bash
   quacking escalations --resolve <id> --decision 0 --rationale "Approved"
   ```

---

## Authentication Issues

### "ANTHROPIC_API_KEY not set"

**Solution:**

Set the environment variable:

```bash
export ANTHROPIC_API_KEY=sk-ant-...
```

Get an API key from <https://console.anthropic.com/settings/keys>

### "API key invalid"

**Cause:** Key expired, revoked, or incorrect.

**Solutions:**

1. **Verify key at Anthropic Console:** <https://console.anthropic.com>

2. **Regenerate key** and update environment variable.

3. **Check for extra whitespace:**

   ```bash
   echo "[$ANTHROPIC_API_KEY]"  # Should show no spaces
   ```

---

## GitHub Integration Issues

### "Cannot create labels"

**Cause:** Insufficient permissions or rate limiting.

**Solutions:**

1. **Check token permissions:** Fine-grained PAT needs:
   - Issues: Read and Write
   - Projects: Read and Write

2. **Rate limiting:** Wait and retry:

   ```bash
   sleep 60
   ./scripts/setup_github_project.sh <owner> <repo>
   ```

### "Project field IDs not found"

**Cause:** Custom fields not created in project.

**Solutions:**

1. **Create fields:**

   ```bash
   python scripts/setup_github_fields.py --owner <owner> --project <number>
   ```

2. **Check fields exist:**

   ```bash
   python scripts/get_field_ids.py --owner <owner> --project <number>
   ```

### "GraphQL errors"

**Cause:** API changes or invalid queries.

**Solutions:**

1. **Check token has project access:**

   ```bash
   gh project list --owner <owner>
   ```

2. **Verify project exists:**

   ```bash
   gh project view <number> --owner <owner>
   ```

---

## Getting Help

If issues persist:

1. **Check existing issues:** <https://github.com/anthropics/quacking/issues>

2. **Report new issues** with:
   - `quacking doctor` output
   - Daemon logs
   - Steps to reproduce
   - Error messages

3. **Debug mode:** Run with verbose logging:

   ```bash
   export QUACKING_DEBUG=1
   uv run quacking daemon
   ```

---

## Common Error Messages Reference

| Error | Cause | Quick Fix |
|-------|-------|-----------|
| `Not connected to daemon` | Daemon not running | `uv run quacking daemon` |
| `Timeout waiting for response` | Daemon overloaded | Restart daemon |
| `No Quacking project found` | Not in project directory | `cd` to project or `quacking init` |
| `ANTHROPIC_API_KEY not set` | Missing auth | `export ANTHROPIC_API_KEY=...` |
| `Config file not found` | No config | `quacking init` |
| `websockets package not installed` | Missing dependency | `uv sync` |
| `Streamlit not installed` | Missing GUI deps | `uv sync --extra gui` |
