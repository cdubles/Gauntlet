# Python sandbox: the agent's SDK session and its tools run here.
# Build context is the repo root (see .dockerignore).
FROM python:3.12-slim

RUN useradd --create-home --uid 1000 agent

# Install Gauntlet (and with it the Agent SDK, which bundles the Claude Code CLI).
COPY pyproject.toml README.md /opt/gauntlet/
COPY src /opt/gauntlet/src
RUN pip install --no-cache-dir /opt/gauntlet && rm -rf /opt/gauntlet

# Bake in the Python fixture repo's dependencies (including dev tools: pytest, httpx,
# mypy), so runs never need to install packages. Only the dependencies stay installed;
# the fixture itself is mounted into /workspace per run.
COPY fixtures/python-api /opt/fixture
RUN pip install --no-cache-dir "/opt/fixture[dev]" \
    && pip uninstall --yes issue-tracker \
    && rm -rf /opt/fixture

# Security scanners for config C's gate, in their own virtualenv so their pinned
# dependencies never clash with the SDK's or the fixture's. Agents have no shell, so
# only the orchestrator runs them (offline, repo read-only).
# The Semgrep registry is unreachable from an offline run, so the public p/python
# ruleset is fetched here, at build time, and its checksum recorded. Rebuilding the
# image may pick up a newer ruleset: compare python.yml.sha256 across benchmark runs.
RUN python -m venv /opt/scanners \
    && /opt/scanners/bin/pip install --no-cache-dir bandit==1.9.4 semgrep==1.189.0 \
    && mkdir -p /opt/semgrep-rules \
    && python -c "import urllib.request; urllib.request.urlretrieve('https://semgrep.dev/c/p/python', '/opt/semgrep-rules/python.yml')" \
    && sha256sum /opt/semgrep-rules/python.yml > /opt/semgrep-rules/python.yml.sha256 \
    && /opt/scanners/bin/semgrep --version > /opt/semgrep-rules/semgrep.version
ENV SEMGREP_SEND_METRICS=off \
    SEMGREP_ENABLE_VERSION_CHECK=0

# The only outbound path is the egress proxy; keep the CLI from trying anything
# but the model API.
ENV CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
    DISABLE_AUTOUPDATER=1 \
    DISABLE_TELEMETRY=1 \
    DISABLE_ERROR_REPORTING=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER agent
WORKDIR /workspace
