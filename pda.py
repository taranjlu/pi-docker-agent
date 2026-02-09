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

    # First, check if we're in a jj workspace
    jj_working_copy = cwd / ".jj" / "working_copy"
    if jj_working_copy.exists():
        # We're in a jj workspace - find the git repo from the workspace root
        # Look for .jj/repo file (additional workspace) or .jj/repo/ directory (main repo)
        jj_repo_link = cwd / ".jj" / "repo"
        if jj_repo_link.exists() and jj_repo_link.is_file():
            # Additional workspace - repo link points to main repo
            repo_root = Path(jj_repo_link.read_text().strip()).parent.parent
        else:
            # Main/colocated repo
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
        result = subprocess.run(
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

    # Get repo name from directory
    repo_name = repo_root.name

    return repo_name, repo_root


def _get_workspace_name() -> str | None:
    """Get the jj workspace name from the checkout file.

    Returns:
        Workspace name or None if not in a jj workspace.
    """
    checkout_path = Path(".jj/working_copy/checkout")
    if not checkout_path.exists():
        return None

    try:
        with open(checkout_path, "rb") as f:
            data = f.read()

        # Extract workspace name from end of binary file
        # Name is stored as printable ASCII at the very end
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
    """Generate container name from workspace name.

    Args:
        workspace_name: The jj workspace name.

    Returns:
        Container name with pda- prefix.
    """
    return f"{CONTAINER_PREFIX}{workspace_name}"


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

    # Check workspace name
    workspace_name = _get_workspace_name()
    expected_workspace = f"{repo_name}_agent"

    if workspace_name is None:
        console.print("[red]Error:[/] Not in a jj workspace")
        console.print(f"[dim]Expected workspace name: {expected_workspace}[/]")
        sys.exit(1)

    if workspace_name != expected_workspace:
        console.print(f"[yellow]Warning:[/] Workspace is '{workspace_name}', expected '{expected_workspace}'")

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
