#!/usr/bin/env python3
"""pda - Pi Docker Agent: Simple container management for pi-coding-agent workspaces."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import cyclopts
from docker import DockerClient
from docker.errors import NotFound
from rich.console import Console

app = cyclopts.App(
    name="pda",
    help="Pi Docker Agent - Manage pi-coding-agent containers",
)
console = Console()

# Container configuration
CONTAINER_PREFIX = "pda-"
WORKSPACE_MOUNT = "/workspace"


def _get_docker_client() -> DockerClient:
    """Get Docker client, exit gracefully if not available."""
    try:
        return DockerClient.from_env()
    except Exception as e:
        console.print(f"[red]Error:[/] Cannot connect to Docker: {e}")
        sys.exit(1)


def _get_host_agent_config_path() -> Path | None:
    """Get the host's pi agent config directory."""
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    if xdg_config:
        config_path = Path(xdg_config) / "pi" / "agent"
    else:
        config_path = Path.home() / ".config" / "pi" / "agent"

    if config_path.exists():
        return config_path
    return None


def _load_auth_env_vars() -> dict[str, str]:
    """Load auth from host's auth.json if available."""
    auth_vars = {}

    # First check if env vars are already set
    for key in ["OPENROUTER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"]:
        if value := os.environ.get(key):
            auth_vars[key] = value

    # Try to load from auth.json if not already in env
    if not auth_vars:
        config_path = _get_host_agent_config_path()
        if config_path:
            auth_file = config_path / "auth.json"
            if auth_file.exists():
                try:
                    import json
                    with open(auth_file) as f:
                        auth_data = json.load(f)

                    # Map common auth.json fields to env vars
                    if "openrouter" in auth_data:
                        auth_vars["OPENROUTER_API_KEY"] = auth_data["openrouter"]
                    if "openai" in auth_data:
                        auth_vars["OPENAI_API_KEY"] = auth_data["openai"]
                    if "anthropic" in auth_data:
                        auth_vars["ANTHROPIC_API_KEY"] = auth_data["anthropic"]
                    if "gemini" in auth_data:
                        auth_vars["GEMINI_API_KEY"] = auth_data["gemini"]
                except Exception:
                    pass

    return auth_vars


def _ensure_pi_sessions_ignored(repo_root: Path) -> None:
    """Ensure .pi-sessions/ is in .gitignore."""
    gitignore = repo_root / ".gitignore"
    ignore_pattern = ".pi-sessions/"

    if gitignore.exists():
        content = gitignore.read_text()
        if ignore_pattern in content:
            return

    console.print()
    console.print(f"[yellow]Warning:[/] {ignore_pattern} is not in .gitignore")
    console.print("[dim]Agent sessions will be tracked by git/jj otherwise.[/]")

    try:
        with open(gitignore, "a") as f:
            f.write(f"\n# Pi agent sessions\n{ignore_pattern}\n")
        console.print(f"[green]✓ Added {ignore_pattern} to .gitignore[/]")
    except Exception:
        console.print(f"[yellow]Please add '{ignore_pattern}' to your .gitignore manually[/]")


def _get_repo_info() -> tuple[str, Path]:
    """Get repository name and root path."""
    cwd = Path.cwd()

    # First, check if we're in a jj workspace
    jj_working_copy = cwd / ".jj" / "working_copy"
    if jj_working_copy.exists():
        jj_repo_link = cwd / ".jj" / "repo"
        if jj_repo_link.exists() and jj_repo_link.is_file():
            repo_root = Path(jj_repo_link.read_text().strip()).parent.parent
        else:
            repo_root = cwd
    else:
        # Not in a jj workspace, try to find git root
        repo_root = cwd
        while repo_root != repo_root.parent:
            if (repo_root / ".git").exists():
                break
            repo_root = repo_root.parent
        else:
            console.print("[red]Error:[/] Not in a git repository")
            sys.exit(1)

    # Verify it's a git repo
    try:
        subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--git-dir"],
            capture_output=True,
            text=True,
            check=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        console.print("[red]Error:[/] Not in a git repository")
        sys.exit(1)

    # Check for jj colocation
    if not (repo_root / ".jj").exists():
        console.print("[red]Error:[/] Repository is not colocated with jj")
        console.print("[dim]Run: jj git init --colocate[/]")
        sys.exit(1)

    repo_name = repo_root.name
    return repo_name, repo_root


def _get_workspace_name() -> str | None:
    """Get the jj workspace name from the checkout file."""
    checkout_path = Path(".jj/working_copy/checkout")
    if not checkout_path.exists():
        return None

    try:
        with open(checkout_path, "rb") as f:
            data = f.read()

        name = ""
        for i in range(len(data) - 1, -1, -1):
            b = data[i]
            if 32 <= b < 127:  # printable ASCII
                name = chr(b) + name
            else:
                break

        return name if name else "default"
    except Exception:
        return None


def _get_container_name(workspace_name: str) -> str:
    """Generate container name from workspace name."""
    return f"{CONTAINER_PREFIX}{workspace_name}"


def _container_exists(client: DockerClient, name: str) -> bool:
    """Check if a container exists."""
    try:
        client.containers.get(name)
        return True
    except NotFound:
        return False


def _is_container_running(client: DockerClient, name: str) -> bool:
    """Check if a container is running."""
    try:
        container = client.containers.get(name)
        return container.status == "running"
    except NotFound:
        return False


def _check_docker_image(client: DockerClient) -> bool:
    """Check if the pi-agent-base image exists locally."""
    try:
        client.images.get("pi-agent-base")
        return True
    except NotFound:
        return False


@app.command
def connect() -> None:
    """Connect to a pi-coding-agent container for the current repo."""
    # Get repo info
    repo_name, repo_root = _get_repo_info()
    console.print(f"[dim]Repository:[/] {repo_name}")
    console.print(f"[dim]Root:[/] {repo_root}")

    # Check workspace name
    workspace_name = _get_workspace_name()
    expected_workspace = f"{repo_name}_agent"

    if workspace_name is None:
        console.print("[red]Error:[/] Not in a jj workspace")
        console.print(f"[dim]Expected workspace name: {expected_workspace}[/]")
        sys.exit(1)

    if workspace_name != expected_workspace:
        console.print(f"[yellow]Warning:[/] Workspace is '{workspace_name}', expected '{expected_workspace}'")

    # Ensure .pi-sessions is gitignored
    _ensure_pi_sessions_ignored(repo_root)

    # Get Docker client
    client = _get_docker_client()

    # Check if Docker image exists
    if not _check_docker_image(client):
        console.print()
        console.print("[red]Error:[/] Docker image 'pi-agent-base' not found")
        console.print()
        console.print("[yellow]Please build the image first:[/]")
        console.print()
        docker_dir = Path(__file__).parent.parent.parent / "docker"
        console.print(f"  cd {docker_dir}")
        console.print("  docker build -t pi-agent-base .")
        console.print()
        sys.exit(1)

    # Check for container
    container_name = _get_container_name(workspace_name)
    console.print(f"[dim]Workspace:[/] {workspace_name}")
    console.print(f"[dim]Container:[/] {container_name}")

    if _container_exists(client, container_name):
        if _is_container_running(client, container_name):
            console.print("[green]Container is running, connecting...[/]")
        else:
            console.print("[yellow]Container exists but is stopped, starting...[/]")
            container = client.containers.get(container_name)
            container.start()
    else:
        console.print("[yellow]Creating new container...[/]")

        # Create workspace directory
        workspace_dir = repo_root / "workspaces" / "agent"
        workspace_dir.mkdir(parents=True, exist_ok=True)

        # Create sessions directory structure
        sessions_dir = repo_root / ".pi-sessions" / "sessions"
        sessions_dir.mkdir(parents=True, exist_ok=True)

        # Create empty settings.json if it doesn't exist
        settings_file = repo_root / ".pi-sessions" / "settings.json"
        if not settings_file.exists():
            settings_file.write_text("{}")

        # Find agent config path
        pda_config_path = Path(__file__).parent.parent.parent / "docker" / "config" / "pi" / "agent"
        host_agent_config = _get_host_agent_config_path()

        # Run docker compose
        compose_file = Path(__file__).parent.parent.parent / "docker" / "docker-compose.yml"
        if not compose_file.exists():
            console.print(f"[red]Error:[/] Compose file not found: {compose_file}")
            sys.exit(1)

        env = os.environ.copy()
        env["PDA_REPO_PATH"] = str(repo_root)
        env["PDA_CONTAINER_NAME"] = container_name
        env["PDA_WORKSPACE_PATH"] = str(workspace_dir)
        env["PDA_CONFIG_PATH"] = str(host_agent_config) if host_agent_config else str(pda_config_path)

        # Load auth from host
        auth_vars = _load_auth_env_vars()
        for key, value in auth_vars.items():
            env[key] = value

        # Warn if no auth available
        if not auth_vars:
            console.print("[yellow]Warning:[/] No API keys found in environment or auth.json")
            console.print("[dim]Set OPENROUTER_API_KEY, OPENAI_API_KEY, ANTHROPIC_API_KEY, or GEMINI_API_KEY[/]")

        result = subprocess.run(
            ["docker", "compose", "-f", str(compose_file), "-p", container_name, "up", "-d", "--no-build"],
            env=env,
            capture_output=True,
            text=True,
        )

        if result.returncode != 0:
            console.print(f"[red]Error creating container:[/] {result.stderr}")
            sys.exit(1)

        console.print("[green]Container created and started[/]")

    # Exec into container
    console.print()
    console.print("[dim]Connecting to container (exit with Ctrl+D or 'exit')[/]")
    console.print()

    subprocess.run(
        ["docker", "exec", "-it", container_name, "/bin/bash"],
    )

    console.print()
    console.print("[dim]Disconnected from container (container still running)[/]")
    console.print(f"[dim]To reconnect:[/] pda connect")
    console.print(f"[dim]To stop:[/] pda cleanup")


@app.command
def cleanup() -> None:
    """Remove the pi-coding-agent container for the current repo."""
    # Get repo info
    repo_name, repo_root = _get_repo_info()

    # Get workspace name
    workspace_name = _get_workspace_name()
    if workspace_name is None:
        console.print("[red]Error:[/] Not in a jj workspace")
        sys.exit(1)

    container_name = _get_container_name(workspace_name)

    console.print(f"[dim]Repository:[/] {repo_name}")
    console.print(f"[dim]Workspace:[/] {workspace_name}")
    console.print(f"[dim]Container:[/] {container_name}")

    # Get Docker client
    client = _get_docker_client()

    if not _container_exists(client, container_name):
        console.print("[yellow]Container does not exist, nothing to cleanup[/]")
        return

    try:
        container = client.containers.get(container_name)

        if container.status == "running":
            console.print("[yellow]Stopping container...[/]")
            container.stop()

        console.print("[yellow]Removing container...[/]")
        container.remove()

        console.print("[green]✓ Container removed[/]")

    except Exception as e:
        console.print(f"[red]Error:[/] {e}")
        sys.exit(1)

    console.print()
    console.print("[dim]Note: Workspace and session data are preserved[/]")
    console.print(f"[dim]Agent workspace:[/] {repo_root / 'workspaces' / 'agent'}")
    console.print(f"[dim]Agent sessions:[/] {repo_root / '.pi-sessions' / 'sessions'}")


def main() -> None:
    """Entry point for the CLI."""
    app()


if __name__ == "__main__":
    main()