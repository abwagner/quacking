"""
VDD Docker Deployment - Docker Compose configuration templates.

This module contains Docker deployment configuration for team/production use.
Development should use local uv/venv setup; Docker is for later deployment.
"""

# =============================================================================
# docker-compose.yml
# =============================================================================

DOCKER_COMPOSE_YAML = """
version: '3.8'

services:
  orchestrator:
    image: vdd-orchestrator:latest
    build:
      context: .
      dockerfile: Dockerfile
    environment:
      - ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY}
      - VDD_PROJECT_DIR=/projects/current
      - VDD_ORCHESTRATOR_DIR=/orchestrator
    volumes:
      - ./projects:/projects
      - ./orchestrator-data:/orchestrator
      - /var/run/docker.sock:/var/run/docker.sock  # For running tests in containers
    ports:
      - "8080:8080"  # API/GUI port
    user: "${UID}:${GID}"  # Match host user for file permissions

  # Optional: Use PostgreSQL instead of SQLite for tracker
  # postgres:
  #   image: postgres:15
  #   environment:
  #     POSTGRES_DB: vdd_tracker
  #     POSTGRES_USER: vdd
  #     POSTGRES_PASSWORD: ${DB_PASSWORD}
  #   volumes:
  #     - postgres-data:/var/lib/postgresql/data

volumes:
  postgres-data:
"""


# =============================================================================
# Dockerfile
# =============================================================================

DOCKERFILE = """
FROM python:3.11-slim

WORKDIR /app

# Install uv for fast dependency management
RUN pip install uv

# Copy dependency files
COPY pyproject.toml uv.lock ./

# Install dependencies
RUN uv sync --frozen

# Copy application
COPY src/ ./src/

# Create non-root user
RUN useradd -m vdd && chown -R vdd:vdd /app
USER vdd

ENTRYPOINT ["uv", "run", "vdd"]
CMD ["run"]
"""


# =============================================================================
# DEPLOYMENT NOTES
# =============================================================================

# Docker Compose is recommended for team deployments:
# - Strong isolation
# - Reproducible across machines
# - Easy service composition (SQLite → PostgreSQL, etc.)
# - Volume mounts for persistence
#
# For local development, use uv/venv instead (see Quacking_TDD.md section 4.12)
