FROM mcr.microsoft.com/devcontainers/python:1-3.13-bookworm

# Install Node.js (needed for Claude Code)
RUN curl -fsSL https://deb.nodesource.com/setup_20.x | bash - && \
    apt-get install -y nodejs

# Install Claude Code
RUN npm install -g @anthropic-ai/claude-code

# Install uv for fast dependency management
RUN pip install uv

# Copy project files and install dependencies
COPY pyproject.toml uv.lock /tmp/project/
RUN cd /tmp/project && uv pip install --system -e ".[dev]" || \
    pip install -e ".[dev]"
