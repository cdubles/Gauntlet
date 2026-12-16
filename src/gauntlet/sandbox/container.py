"""Start, exec in, and tear down the run's container.

Network layout:

    sandbox container --(gauntlet-sandbox, internal)--> egress proxy --(gauntlet-egress)--> internet

The sandbox network is created with --internal, so containers on it have no
route out. The proxy is the only container on both networks, and it only
tunnels to hosts in docker/egress-proxy/allowed_hosts.txt.
"""

import shutil
import subprocess
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path

from gauntlet import config


class DockerError(RuntimeError):
    """A docker command failed."""


def _docker_path() -> str:
    path = shutil.which("docker")
    if path is None:
        raise DockerError("docker was not found on PATH")
    return path


def docker(
    *args: str, check: bool = True, timeout_s: float | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a docker CLI command and capture its output.

    Raises subprocess.TimeoutExpired if timeout_s passes first.
    """
    result = subprocess.run(  # noqa: S603 - resolved docker binary, no shell
        [_docker_path(), *args], capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=timeout_s,
    )
    if check and result.returncode != 0:
        raise DockerError(f"docker {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result


def build_image(
    tag: str, dockerfile: Path, context: Path, *, labels: Mapping[str, str] | None = None
) -> None:
    """Build an image from a Dockerfile."""
    label_args = [arg for k, v in (labels or {}).items() for arg in ("--label", f"{k}={v}")]
    docker("build", "--tag", tag, "--file", str(dockerfile), *label_args, str(context))


def ensure_network(name: str, *, internal: bool) -> None:
    """Create a network if it does not exist, and check an existing one's isolation."""
    found = docker("network", "inspect", "--format", "{{.Internal}}", name, check=False)
    if found.returncode == 0:
        if (found.stdout.strip() == "true") != internal:
            raise DockerError(
                f"network {name} exists with internal={found.stdout.strip()}; "
                f"expected internal={str(internal).lower()}. Remove it and retry."
            )
        return
    args = ["network", "create"]
    if internal:
        args.append("--internal")
    docker(*args, name)


def ensure_proxy() -> None:
    """Start the egress proxy on both networks, replacing a stopped one."""
    ensure_network(config.EGRESS_NETWORK, internal=False)
    ensure_network(config.SANDBOX_NETWORK, internal=True)

    state = docker(
        "container", "inspect", "--format", "{{.State.Running}}", config.PROXY_CONTAINER,
        check=False,
    )
    if state.returncode == 0 and state.stdout.strip() == "true":
        return
    if state.returncode == 0:
        docker("rm", "--force", config.PROXY_CONTAINER)

    docker(
        "run", "--detach",
        "--name", config.PROXY_CONTAINER,
        "--network", config.EGRESS_NETWORK,
        "--restart", "unless-stopped",
        config.PROXY_IMAGE,
    )
    docker(
        "network", "connect", "--alias", config.PROXY_ALIAS,
        config.SANDBOX_NETWORK, config.PROXY_CONTAINER,
    )


def run_in_sandbox(
    image: str, command: Sequence[str], *, pass_env: Sequence[str] = ()
) -> subprocess.CompletedProcess[str]:
    """Run a one-off command in a sandbox container on the internal network.

    Variables in pass_env are forwarded by name only (`-e NAME`), so their
    values come from this process's environment and never appear on a command line.
    """
    proxy_url = f"http://{config.PROXY_ALIAS}:{config.PROXY_PORT}"
    args = [
        "run", "--rm",
        "--network", config.SANDBOX_NETWORK,
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--env", f"HTTPS_PROXY={proxy_url}",
        "--env", f"https_proxy={proxy_url}",
        "--env", "NO_PROXY=",
    ]
    for name in pass_env:
        args += ["--env", name]
    return docker(*args, image, *command, check=False)


def proxy_logs(since: str) -> str:
    """Return the proxy's access log lines since a timestamp (RFC 3339 or Unix)."""
    return docker("logs", "--since", since, config.PROXY_CONTAINER).stdout


# Resource limits for every sandbox container.
_LIMITS = (
    "--cap-drop", "ALL",
    "--security-opt", "no-new-privileges",
    "--memory", "4g",
    "--cpus", "2",
    "--pids-limit", "512",
)


def _run_with_timeout(
    name: str, args: list[str], timeout_s: float
) -> subprocess.CompletedProcess[str]:
    """docker run a named container; kill it if it outlives timeout_s."""
    try:
        return docker("run", "--rm", "--name", name, *args, check=False, timeout_s=timeout_s)
    except subprocess.TimeoutExpired:
        docker("kill", name, check=False)
        docker("rm", "--force", name, check=False)
        return subprocess.CompletedProcess(args, 124, "", f"timed out after {timeout_s:.0f}s")


def run_agent(
    *, run_id: str, image: str, repo: Path, out_dir: Path, command: Sequence[str],
    timeout_s: float,
) -> subprocess.CompletedProcess[str]:
    """Run an agent container: repo at /workspace, run output at /out, egress via the proxy.

    The API key is forwarded by name only, so it never appears on a command line.
    """
    ensure_proxy()
    proxy_url = f"http://{config.PROXY_ALIAS}:{config.PROXY_PORT}"
    args = [
        "--network", config.SANDBOX_NETWORK,
        *_LIMITS,
        "--env", f"HTTPS_PROXY={proxy_url}",
        "--env", f"https_proxy={proxy_url}",
        "--env", "NO_PROXY=",
        "--env", "ANTHROPIC_API_KEY",
        "--volume", f"{repo.resolve()}:/workspace",
        "--volume", f"{out_dir.resolve()}:/out",
        "--workdir", "/workspace",
        image, *command,
    ]
    return _run_with_timeout(f"gauntlet-run-{run_id}", args, timeout_s)


def run_offline(
    image: str, repo: Path, command: Sequence[str], *, timeout_s: float
) -> subprocess.CompletedProcess[str]:
    """Run a command against a repo with networking off and the repo read-only."""
    args = [
        "--network", "none",
        *_LIMITS,
        "--volume", f"{repo.resolve()}:/workspace:ro",
        "--workdir", "/workspace",
        image, *command,
    ]
    return _run_with_timeout(f"gauntlet-offline-{uuid.uuid4().hex[:12]}", args, timeout_s)
