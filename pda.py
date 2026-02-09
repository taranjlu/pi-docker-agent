#!/usr/bin/env -S uv run --script
# /// script
# dependencies = [
#     "cyclopts>=4.5.1",
#     "docker>=7.1.0",
#     "rich>=14.3.2",
# ]
# ///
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
CONTAINER_SUFFIX = "-agent"
WORKSPACE_MOUNT = "/workspace"


def _get_docker_client() -> DockerClient:
    """Get Docker client, exit gracefully if not available."""
    try:
        return DockerClient.from_env()
    except Exception as e:
        console.print(f"[red]Error:[/] Cannot connect to Docker: {e}")
        sys.exit(1)


def _get_repo_info() -> tuple[str, Path]:
    """Get repository name and root path.

    Returns:
        Tuple of (repo_name, repo_root_path)

    Raises:
        SystemExit: If not in a git repository.
    """
    cwd = Path.cwd()

    # Find git root
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=True,
        )
        repo_root = Path(result.stdout.strip())
    except subprocess.CalledProcessError:
        console.print("[red]Error:[/] Not in a git repository")
        sys.exit(1)
    except FileNotFoundError:
        console.print("[red]Error:[/] git not found in PATH")
        sys.exit(1)

    # Check for jj colocation
    jj_dir = repo_root / ".jj"
    if not jj_dir.exists():
        console.print("[red]Error:[/] Repository is not colocated with jj")
        console.print("[dim]Run: jj git init --colocate[/]")
        sys.exit(1)

    # Get repo name from directory
    repo_name = repo_root.name

    return repo_name, repo_root


def _get_workspace_name(repo_name: str) -> str:
    """Get the jj workspace name.

    Returns:
        Workspace name or empty string if not in a workspace.
    """
    try:
        result = subprocess.run(
            ["jj", "workspace", "name"],
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def _get_container_name(repo_name: str) -> str:
    """Generate container name from repo name."""
    return f"{CONTAINER_PREFIX}{repo_name}{CONTAINER_SUFFIX}"


def _container_exists(client: DockerClient, name: str) -> bool:
    """Check if a container exists (running or stopped)."""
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
    """Check if the pi-agent-base image exists locally.

    Returns:
        True if image exists, False otherwise.
    """
    try:
        client.images.get("pi-agent-base")
        return True
    except NotFound:
        return False


@app.command
def connect() -> None:
    """Connect to a pi-coding-agent container for the current repo.

    This command will:
    1. Verify you're in a jj-colocated git repository
    2. Check if a container already exists for this repo
    3. Create and start the container if needed
    4. Exec into the container (leaves it running on exit)
    """
    # Get repo info
    repo_name, repo_root = _get_repo_info()
    console.print(f"[dim]Repository:[/] {repo_name}")
    console.print(f"[dim]Root:[/] {repo_root}")

    # Check workspace name (optional warning)
    workspace_name = _get_workspace_name(repo_name)
    expected_workspace = f"{repo_name}_agent"
    if workspace_name and workspace_name != expected_workspace:
        console.print(f"[yellow]Warning:[/] Workspace is '{workspace_name}', expected '{expected_workspace}'")
    elif workspace_name == expected_workspace:
        console.print(f"[dim]Workspace:[/] {workspace_name}")

    # Get Docker client
    client = _get_docker_client()

    # Check if Docker image exists
    if not _check_docker_image(client):
        console.print()
        console.print("[red]Error:[/] Docker image 'pi-agent-base' not found")
        console.print()
        console.print("[yellow]Please build the image first:[/]")
        console.print()
        docker_dir = Path(__file__).parent / "docker"
        console.print(f"  cd {docker_dir}")
        console.print("  docker build -t pi-agent-base .")
        console.print()
        sys.exit(1)

    # Check for container
    container_name = _get_container_name(repo_name)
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

        # Create workspace directory if it doesn't exist
        workspace_dir = repo_root / "workspaces" / "agent"
        workspace_dir.mkdir(parents=True, exist_ok=True)

        # Create sessions directory for persistence
        sessions_dir = repo_root / ".pi-sessions"
        sessions_dir.mkdir(parents=True, exist_ok=True)

        # Run docker compose
        compose_file = Path(__file__).parent / "docker" / "docker-compose.yml"
        if not compose_file.exists():
            console.print(f"[red]Error:[/] Compose file not found: {compose_file}")
            sys.exit(1)

        env = os.environ.copy()
        env["PDA_REPO_PATH"] = str(repo_root)
        env["PDA_CONTAINER_NAME"] = container_name
        env["PDA_WORKSPACE_PATH"] = str(workspace_dir)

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

    # Use docker exec for interactive shell
    result = subprocess.run(
        ["docker", "exec", "-it", container_name, "/bin/bash"],
    )

    console.print()
    console.print("[dim]Disconnected from container (container still running)[/]")
    console.print(f"[dim]To reconnect:[/] pda connect")
    console.print(f"[dim]To stop:[/] pda cleanup")


@app.command
def cleanup() -> None:
    """Remove the pi-coding-agent container for the current repo.

    This will stop and remove the container associated with the current
    repository. It does NOT remove the workspace or session data.
    """
    # Get repo info
    repo_name, repo_root = _get_repo_info()
    container_name = _get_container_name(repo_name)

    console.print(f"[dim]Repository:[/] {repo_name}")
    console.print(f"[dim]Container:[/] {container_name}")

    # Get Docker client
    client = _get_docker_client()

    # Check if container exists
    if not _container_exists(client, container_name):
        console.print("[yellow]Container does not exist, nothing to cleanup[/]")
        return

    # Stop and remove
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
    console.print(f"[dim]Workspace:[/] {repo_root / 'workspaces' / 'agent'}")
    console.print(f"[dim]Sessions:[/] {repo_root / '.pi-sessions'}")


if __name__ == "__main__":
    app()
