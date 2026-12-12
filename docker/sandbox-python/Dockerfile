# Python sandbox: the agent's SDK session and its tools run here.
# Build context is the repo root (see .dockerignore).
FROM python:3.12-slim

RUN useradd --create-home --uid 1000 agent

# Install Gauntlet (and with it the Agent SDK, which bundles the Claude Code CLI).
COPY pyproject.toml README.md /opt/gauntlet/
COPY src /opt/gauntlet/src
RUN pip install --no-cache-dir /opt/gauntlet && rm -rf /opt/gauntlet

# The only outbound path is the egress proxy; keep the CLI from trying anything
# but the model API.
ENV CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
    DISABLE_AUTOUPDATER=1 \
    DISABLE_TELEMETRY=1 \
    DISABLE_ERROR_REPORTING=1 \
    PYTHONUNBUFFERED=1

USER agent
WORKDIR /workspace
