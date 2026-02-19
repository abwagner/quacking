FROM mcr.microsoft.com/devcontainers/python:1-3.13-bookworm

# Install Node.js (needed for Claude Code)
# Remove stale Yarn repo from base image (expired GPG key)
RUN rm -f /etc/apt/sources.list.d/yarn.list && \
    curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key | gpg --dearmor -o /usr/share/keyrings/nodesource.gpg && \
    echo "deb [signed-by=/usr/share/keyrings/nodesource.gpg] https://deb.nodesource.com/node_20.x nodistro main" > /etc/apt/sources.list.d/nodesource.list && \
    apt-get update && \
    apt-get install -y nodejs

# Install Claude Code
RUN npm install -g @anthropic-ai/claude-code

# Install uv for fast dependency management
RUN pip install uv

# Copy project files and install dependencies
COPY pyproject.toml uv.lock README.md /tmp/project/
RUN cd /tmp/project && uv pip install --system -e ".[dev]" || \
    pip install -e ".[dev]"
