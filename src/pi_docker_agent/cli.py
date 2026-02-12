#!/usr/bin/env python3
"""pda - Pi Docker Agent: Simple container management for pi-coding-agent workspaces."""

from __future__ import annotations

import concurrent.futures
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Annotated, Literal

import cyclopts
from cyclopts import Group, Parameter
from docker import DockerClient
from docker.errors import NotFound
from rich.console import Console
from rich.table import Table

from pi_docker_agent.config import ConfigDB, Mode, Scope, resolve_container_path

app = cyclopts.App(
    name="pda",
    help=(
        "Pi Docker Agent - Manage pi-coding-agent containers\n\n"
        "Debug Options:\n"
        "  --db-path PATH    Path to config SQLite database (for testing)\n"
        "  PDA_DB_PATH       Environment variable alternative to --db-path"
    ),
)
console = Console(width=9999)

# Debug configuration from environment
_DEBUG_DB_PATH: Path | None = None
_config_db_instance: ConfigDB | None = None


def _get_config_db() -> ConfigDB:
    """Get ConfigDB instance, using debug path if set via PDA_DB_PATH env var."""
    global _DEBUG_DB_PATH, _config_db_instance
    if _config_db_instance is not None:
        return _config_db_instance
    if _DEBUG_DB_PATH is None:
        env_path = os.environ.get("PDA_DB_PATH")
        if env_path:
            _DEBUG_DB_PATH = Path(env_path)
    if _DEBUG_DB_PATH is not None:
        _config_db_instance = ConfigDB(db_path=_DEBUG_DB_PATH)
    else:
        _config_db_instance = ConfigDB()
    return _config_db_instance


def _cleanup_config_db() -> None:
    """Close the global ConfigDB instance on exit."""
    global _config_db_instance
    if _config_db_instance is not None:
        _config_db_instance.close()
        _config_db_instance = None


def _reset_config_db() -> None:
    """Reset the global ConfigDB instance (for testing)."""
    global _config_db_instance, _DEBUG_DB_PATH
    if _config_db_instance is not None:
        _config_db_instance.close()
        _config_db_instance = None
    _DEBUG_DB_PATH = None


import atexit
atexit.register(_cleanup_config_db)


# Parse debug flags before cyclopts handles the rest
def _parse_debug_flags() -> None:
    """Parse --db-path flag from sys.argv before main parsing."""
    global _DEBUG_DB_PATH
    args = sys.argv[1:]
    i = 0
    while i < len(args):
        if args[i] == "--db-path" and i + 1 < len(args):
            _DEBUG_DB_PATH = Path(args[i + 1])
            # Remove these from sys.argv so cyclopts doesn't see them
            sys.argv.pop(i + 1)
            sys.argv.pop(i)
            break
        elif args[i].startswith("--db-path="):
            _DEBUG_DB_PATH = Path(args[i].split("=", 1)[1])
            sys.argv.pop(i)
            break
        i += 1


# Run flag parsing at import time
_parse_debug_flags()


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


def _is_ignored(repo_root: Path, path: Path) -> bool:
    """Check if a path is already in .gitignore.

    Args:
        repo_root: Repository root containing .gitignore
        path: Path to check (relative to repo_root or absolute)

    Returns:
        True if path is in .gitignore, False otherwise
    """
    gitignore = repo_root / ".gitignore"
    if not gitignore.exists():
        return False

    # Get relative path from repo_root
    try:
        rel_path = path.relative_to(repo_root)
    except ValueError:
        # path is not under repo_root
        return False

    content = gitignore.read_text()
    patterns = [line.strip() for line in content.splitlines() if line.strip() and not line.startswith("#")]

    # Check exact match or directory pattern
    path_str = str(rel_path)
    for pattern in patterns:
        if pattern == path_str or pattern == f"{path_str}/":
            return True
        # Also check if pattern matches as a prefix (for directory ignores)
        if path_str.startswith(pattern.rstrip("/")):
            return True

    return False


def _add_to_gitignore(repo_root: Path, path: Path) -> bool:
    """Add a path to .gitignore.

    Args:
        repo_root: Repository root containing .gitignore
        path: Path to add (relative to repo_root or absolute)

    Returns:
        True if successfully added, False otherwise
    """
    gitignore = repo_root / ".gitignore"

    # Get relative path from repo_root
    try:
        rel_path = path.relative_to(repo_root)
    except ValueError:
        console.print(f"[yellow]Warning:[/] Path {path} is not under repo root, cannot add to .gitignore")
        return False

    # Check if already ignored
    if _is_ignored(repo_root, path):
        return True

    path_str = str(rel_path)
    # Add trailing slash if it's a directory
    if path.is_dir() and not path_str.endswith("/"):
        path_str += "/"

    try:
        with open(gitignore, "a") as f:
            # Add a newline before if file doesn't end with one
            if gitignore.exists() and gitignore.stat().st_size > 0:
                f.seek(0, 2)  # Seek to end
                f.seek(f.tell() - 1, 0)
                last_char = f.read(1)
                if last_char != "\n":
                    f.write("\n")
            f.write(f"{path_str}\n")
        return True
    except Exception as e:
        console.print(f"[yellow]Warning:[/] Could not add to .gitignore: {e}")
        return False


def _path_is_mapped(path_mappings: list, container_path: str | Path) -> bool:
    """Check if a container path is already mapped.

    Args:
        path_mappings: List of PathMapping objects
        container_path: The container path to check for

    Returns:
        True if the path is mapped, False otherwise
    """
    container_path_str = str(container_path).rstrip("/")
    for m in path_mappings:
        mapped_path = str(m.container_path).rstrip("/") if m.container_path else f"/workspace/{m.local_path.name}"
        # Exact match
        if mapped_path == container_path_str:
            return True
        # Check if parent directory is mapped (e.g., /home/pi/.config/pi/agent covers /home/pi/.config/pi/agent/auth.json)
        if container_path_str.startswith(mapped_path + "/"):
            return True
    return False


def _remove_from_gitignore(repo_root: Path, path: Path) -> bool:
    """Remove a path from .gitignore.

    Args:
        repo_root: Repository root containing .gitignore
        path: Path to remove (relative to repo_root or absolute)

    Returns:
        True if successfully removed or not present, False on error
    """
    gitignore = repo_root / ".gitignore"
    if not gitignore.exists():
        return True

    # Get relative path from repo_root
    try:
        rel_path = path.relative_to(repo_root)
    except ValueError:
        return False

    path_str = str(rel_path)

    try:
        content = gitignore.read_text()
        lines = content.splitlines(keepends=True)

        # Find and remove matching lines
        new_lines = []
        removed = False
        for line in lines:
            stripped = line.strip()
            # Check if this line matches our path (with or without trailing slash)
            if stripped == path_str or stripped == f"{path_str}/":
                removed = True
                continue
            new_lines.append(line)

        if removed:
            gitignore.write_text("".join(new_lines))

        return True
    except Exception as e:
        console.print(f"[yellow]Warning:[/] Could not update .gitignore: {e}")
        return False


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


def _get_repo_info_silent() -> tuple[str, Path] | None:
    """Get repository name and root path, returning None if not in a repo."""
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
            return None

    # Verify it's a git repo
    try:
        subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--git-dir"],
            capture_output=True,
            text=True,
            check=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None

    # Check for jj colocation
    if not (repo_root / ".jj").exists():
        return None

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


def _get_expected_workspace_name(repo_name: str, db: ConfigDB) -> str:
    """Get the expected workspace name using the configured suffix.
    
    Args:
        repo_name: Name of the repository
        db: ConfigDB instance
        
    Returns:
        Expected workspace name in format {repo_name}_{suffix}
    """
    suffix = db.get_setting("workspace_suffix") or "agent"
    return f"{repo_name}_{suffix}"


def _is_default_or_single_workspace() -> bool:
    """Check if we're in the default workspace or there's only one workspace.
    
    Returns:
        True if current workspace is 'default' or there's only one workspace
    """
    current = _get_workspace_name()
    if current == "default":
        return True
    
    # Check if there are multiple workspaces
    try:
        result = subprocess.run(
            ["jj", "workspace", "list"],
            capture_output=True,
            text=True,
            check=True,
        )
        workspaces = [line.strip() for line in result.stdout.strip().split("\n") if line.strip()]
        return len(workspaces) <= 1
    except (subprocess.CalledProcessError, FileNotFoundError):
        return True  # Can't determine, assume default case


def _create_agent_workspace(expected_name: str, repo_root: Path) -> bool:
    """Create the agent workspace using jj workspace add.
    
    The workspace is created as a sibling to the original repo (same parent directory).
    
    Args:
        expected_name: Name for the new workspace
        repo_root: Repository root path
        
    Returns:
        True if workspace was created successfully
    """
    try:
        # Create the workspace directory as a sibling to repo_root
        workspace_dir = repo_root.parent / expected_name
        workspace_dir.mkdir(parents=True, exist_ok=True)
        
        # Create the jj workspace
        result = subprocess.run(
            ["jj", "workspace", "add", str(workspace_dir)],
            capture_output=True,
            text=True,
            check=True,
        )
        return True
    except subprocess.CalledProcessError as e:
        console.print(f"[red]Error creating workspace:[/] {e.stderr}")
        return False


def _resolve_workspace(
    repo_name: str,
    repo_root: Path,
    current_workspace: str,
    db: ConfigDB,
    skip_workspace_check: bool,
) -> tuple[str, Path]:
    """Resolve which workspace to use, handling creation and warnings.
    
    The expected workspace is located as a sibling to the repo root.
    
    Returns:
        Tuple of (workspace_name, workspace_root_path)
    """
    expected_workspace = _get_expected_workspace_name(repo_name, db)
    # Expected workspace is a sibling to repo_root, not inside it
    expected_path = repo_root.parent / expected_workspace
    
    if skip_workspace_check:
        # Use current workspace, just warn if not expected
        if current_workspace != expected_workspace:
            console.print(f"[yellow]Warning:[/] Using current workspace '{current_workspace}' (expected '{expected_workspace}')")
        # Determine workspace root from current location
        if current_workspace == "default":
            workspace_root = repo_root
        else:
            workspace_root = repo_root / "workspaces" / current_workspace
        return current_workspace, workspace_root
    
    # Check if expected workspace exists
    if expected_path.exists():
        # Use expected workspace
        if current_workspace != expected_workspace:
            console.print(f"[yellow]Warning:[/] Connecting to '{expected_workspace}' from '{current_workspace}'")
        return expected_workspace, expected_path
    
    # Expected workspace doesn't exist
    if current_workspace == expected_workspace:
        # We're already in the expected workspace name but dir doesn't exist
        # This shouldn't happen, but handle it
        console.print(f"[red]Error:[/] Workspace directory not found: {expected_path}")
        sys.exit(1)
    
    # We're not in expected workspace and it doesn't exist
    if _is_default_or_single_workspace():
        # Prompt to create
        console.print(f"[yellow]Agent workspace not found:[/] {expected_workspace}")
        console.print()
        console.print("[dim]Create the agent workspace now?[/]")
        response = input("Create workspace? [Y/n]: ").strip().lower()
        if response in ("", "y", "yes"):
            if _create_agent_workspace(expected_workspace, repo_root):
                console.print(f"[green]Workspace '{expected_workspace}' created[/]")
                # Show warning about connecting from current workspace
                if current_workspace != expected_workspace:
                    console.print(f"[yellow]Warning:[/] Connecting to '{expected_workspace}' from '{current_workspace}'")
                return expected_workspace, expected_path
            else:
                sys.exit(1)
        else:
            console.print("[yellow]Aborted[/]")
            sys.exit(1)
    else:
        # In a non-default workspace that isn't the expected one
        console.print(f"[red]Error:[/] Agent workspace '{expected_workspace}' not found")
        console.print(f"[dim]Current workspace:[/] {current_workspace}")
        console.print()
        console.print("[dim]Create it with:[/]")
        console.print(f"  mkdir -p {expected_path}")
        console.print(f"  jj workspace add {expected_path}")
        sys.exit(1)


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


def _generate_compose_file(
    db: ConfigDB,
    image: str,
    repo_root: Path,
    workspace_name: str,
    container_name: str,
    path_mappings: list,
) -> str:
    """Generate a complete docker-compose file for the agent.

    Args:
        db: ConfigDB instance
        image: Docker image to use
        repo_root: Repository root path
        workspace_name: Workspace name
        container_name: Container name
        path_mappings: List of PathMapping objects

    Returns:
        Complete docker-compose YAML content
    """
    # Get configuration values
    workdir = db.get_setting("container_workdir", scope="project", project_path=repo_root) or db.get_setting("container_workdir", scope="global") or "/workspace"
    timezone = db.get_setting("container_timezone", scope="project", project_path=repo_root) or db.get_setting("container_timezone", scope="global") or "UTC"
    shell = db.get_setting("container_shell", scope="project", project_path=repo_root) or db.get_setting("container_shell", scope="global") or "/bin/bash"

    # Build volumes list
    volumes = []
    for m in path_mappings:
        if not m.local_path.exists():
            continue
        container_path = str(m.container_path) if m.container_path else f"/workspace/{m.local_path.name}"
        ro_suffix = ":ro" if m.mode == "ro" else ""
        volumes.append(f"      - {m.local_path}:{container_path}{ro_suffix}")

    volumes_yaml = "\n".join(volumes) if volumes else "      # No additional volumes"

    # Calculate workspace path - agent workspaces are siblings to repo_root
    db_for_suffix = db
    suffix = db_for_suffix.get_setting("workspace_suffix") or "agent"
    repo_name = repo_root.name
    expected_workspace = f"{repo_name}_{suffix}"
    workspace_path = repo_root.parent / expected_workspace

    return f"""services:
  agent:
    image: {image}
    container_name: {container_name}
    hostname: {workspace_name}
    working_dir: {workdir}
    environment:
      - TZ={timezone}
      - SHELL={shell}
      - PDA_REPO_PATH={repo_root}
      - PDA_WORKSPACE_PATH=/workspace
    volumes:
{volumes_yaml}
      - {workspace_path}:/workspace
    stdin_open: true
    tty: true
    command: ["{shell}"]
"""


def _generate_compose_overrides(
    path_mappings: list,
    repo_root: Path,
) -> str:
    """Generate a docker-compose override file for path mappings.

    Args:
        path_mappings: List of PathMapping objects
        repo_root: The repository root path

    Returns:
        YAML content for the override file
    """
    if not path_mappings:
        return ""

    volumes = []
    for m in path_mappings:
        if not m.local_path.exists():
            continue
        container_path = str(m.container_path) if m.container_path else f"/workspace/{m.local_path.name}"
        ro_suffix = ":ro" if m.mode == "ro" else ""
        volumes.append(f"      - {m.local_path}:{container_path}{ro_suffix}")

    if not volumes:
        return ""

    return f"""services:
  agent:
    volumes:
{"\n".join(volumes)}
"""


def _get_docker_image(db: ConfigDB, project_path: Path) -> str:
    """Get the configured Docker image, failing if not set."""
    image = db.get_docker_image(project_path, default="")
    if not image:
        console.print("[red]Error:[/] docker_image not configured")
        console.print()
        console.print("[yellow]Please set the Docker image to use:[/]")
        console.print()
        console.print("  # Set globally (for all projects)")
        console.print("  pda config set docker_image <your-image>:<tag> --global")
        console.print()
        console.print("  # Or set for current project only")
        console.print("  pda config set docker_image <your-image>:<tag>")
        console.print()
        sys.exit(1)
    return image


def _ensure_container_running(
    repo_root: Path,
    workspace_name: str,
    bypass_mode: bool = False,
) -> str:
    """Ensure the container exists and is running, returning the container name.
    
    Args:
        repo_root: Path to the repository root
        workspace_name: Name of the jj workspace
        bypass_mode: If True, this is a bypass container (different workspace than expected)
        
    Returns:
        The container name
    """
    # Get Docker client
    client = _get_docker_client()

    # Get configured path mappings and docker image
    db = _get_config_db()
    
    # Check docker_image is configured
    image = _get_docker_image(db, repo_root)
    console.print(f"[dim]Docker image:[/] {image}")
    
    # Check if Docker image exists locally
    try:
        client.images.get(image)
    except NotFound:
        console.print()
        console.print(f"[red]Error:[/] Docker image '{image}' not found locally")
        console.print()
        console.print("[yellow]Please pull the image first:[/]")
        console.print(f"  docker pull {image}")
        console.print()
        sys.exit(1)

    path_mappings = db.get_paths_for_project(repo_root)

    # Check for container
    container_name = _get_container_name(workspace_name)
    console.print(f"[dim]Workspace:[/] {workspace_name}")
    console.print(f"[dim]Container:[/] {container_name}")

    if path_mappings:
        console.print(f"[dim]Path mappings:[/] {len(path_mappings)} configured")
        for m in path_mappings:
            mode_str = "(ro)" if m.mode == "ro" else ""
            console.print(f"  [dim]{m.local_path} -> {m.container_path or f'/workspace/{m.local_path.name}'}{mode_str}[/]")

    # Validate required paths are mapped
    # Either: full config dir, OR both auth.json AND sessions
    pi_agent_dir_mapped = _path_is_mapped(path_mappings, "/home/pi/.config/pi/agent")
    auth_mapped = _path_is_mapped(path_mappings, "/home/pi/.config/pi/agent/auth.json")
    sessions_mapped = _path_is_mapped(path_mappings, "/home/pi/.config/pi/agent/sessions")

    if not pi_agent_dir_mapped and not (auth_mapped and sessions_mapped):
        console.print()
        console.print("[red]Error:[/] Required pi agent paths not mapped")
        console.print()
        console.print("[dim]Option 1: Map the entire config directory[/]")
        console.print("  pda config add-path ~/.config/pi/agent /home/pi/.config/pi/agent --mode ro")
        console.print()
        console.print("[dim]Option 2: Map auth and sessions separately[/]")
        console.print("  pda config add-path ~/.config/pi/agent/auth.json /home/pi/.config/pi/agent/auth.json --mode ro")
        console.print("  pda config add-path ~/.config/pi/agent/sessions /home/pi/.config/pi/agent/sessions --mode ro")
        console.print()
        sys.exit(1)

    # Warn about APPEND_SYSTEM.md
    append_system_mapped = _path_is_mapped(path_mappings, "/home/pi/.config/pi/agent/APPEND_SYSTEM.md")
    if not append_system_mapped:
        console.print()
        console.print("[yellow]Warning:[/] APPEND_SYSTEM.md is not mapped")
        console.print("[dim]Expected at:[/] /home/pi/.config/pi/agent/APPEND_SYSTEM.md")
        console.print()
        console.print("[dim]To add it:[/]")
        console.print("  pda config add-path ~/.config/pi/agent/APPEND_SYSTEM.md /home/pi/.config/pi/agent/APPEND_SYSTEM.md --mode ro")
        console.print()

    # Create workspace directory
    workspace_dir = repo_root / "workspaces" / "agent"
    workspace_dir.mkdir(parents=True, exist_ok=True)

    # Generate and store compose file
    compose_yaml = _generate_compose_file(
        db, image, repo_root, workspace_name, container_name, path_mappings
    )
    db.store_compose_file(repo_root, compose_yaml)
    
    # Write compose file to temp location (required for docker compose -f)
    import tempfile
    with tempfile.NamedTemporaryFile(mode='w', suffix='.yml', delete=False) as f:
        f.write(compose_yaml)
        compose_file = Path(f.name)

    if _container_exists(client, container_name):
        if _is_container_running(client, container_name):
            console.print("[green]Container is running[/]")
        else:
            console.print("[yellow]Container exists but is stopped, starting...[/]")
            container = client.containers.get(container_name)
            container.start()
    else:
        console.print("[yellow]Creating new container...[/]")

        # Run docker compose
        compose_args = [
            "docker", "compose",
            "-f", str(compose_file),
            "-p", container_name,
            "up", "-d", "--no-build"
        ]

        env = os.environ.copy()
        env["PDA_REPO_PATH"] = str(repo_root)
        env["PDA_CONTAINER_NAME"] = container_name
        env["PDA_WORKSPACE_PATH"] = str(workspace_dir)

        # Load auth from host
        auth_vars = _load_auth_env_vars()
        for key, value in auth_vars.items():
            env[key] = value

        result = subprocess.run(
            compose_args,
            env=env,
            capture_output=True,
            text=True,
        )

        # Clean up temp compose file
        compose_file.unlink(missing_ok=True)

        if result.returncode != 0:
            console.print(f"[red]Error creating container:[/] {result.stderr}")
            sys.exit(1)

        console.print("[green]Container created and started[/]")

        # Track bypass containers for cleanup
        if bypass_mode:
            db.store_bypass_container(repo_root, container_name, workspace_name)
            console.print(f"[dim]Note:[/] Container tracked as bypass container for cleanup")

    return container_name


@app.command
def shell(
    *,
    skip_workspace_check: Annotated[bool, Parameter(name="--skip-workspace-check")] = False,
) -> None:
    """Open an interactive shell in the pi-coding-agent container.
    
    Args:
        skip_workspace_check: Use current workspace even if not the expected agent workspace
    """
    # Get repo info
    repo_name, repo_root = _get_repo_info()
    console.print(f"[dim]Repository:[/] {repo_name}")
    console.print(f"[dim]Root:[/] {repo_root}")

    db = _get_config_db()

    # Check workspace name
    current_workspace = _get_workspace_name()

    if current_workspace is None:
        console.print("[red]Error:[/] Not in a jj workspace")
        sys.exit(1)

    # Resolve which workspace to use
    workspace_name, workspace_root = _resolve_workspace(
        repo_name, repo_root, current_workspace, db, skip_workspace_check
    )

    # Ensure container is running (pass bypass_mode if using non-standard workspace)
    bypass_mode = skip_workspace_check and (current_workspace != _get_expected_workspace_name(repo_name, db))
    container_name = _ensure_container_running(repo_root, workspace_name, bypass_mode)

    # Interactive shell
    console.print()
    console.print("[dim]Connecting to container (exit with Ctrl+D or 'exit')][/]")
    console.print()

    subprocess.run(
        ["docker", "exec", "-it", container_name, "/bin/bash"],
    )

    console.print()
    console.print("[dim]Disconnected from container (container still running)[/]")
    console.print(f"[dim]To reconnect:[/] pda shell")
    console.print(f"[dim]To run a command:[/] pda run <command>")
    console.print(f"[dim]To stop:[/] pda cleanup")


@app.command
def run(
    command: Annotated[list[str], Parameter(name="--")],
    *,
    skip_workspace_check: Annotated[bool, Parameter(name="--skip-workspace-check")] = False,
) -> None:
    """Run a command in the pi-coding-agent container and exit.
    
    The container stays running after the command completes.
    
    Args:
        command: Command and arguments to execute inside the container
        skip_workspace_check: Use current workspace even if not the expected agent workspace
    """
    # Get repo info
    repo_name, repo_root = _get_repo_info()
    console.print(f"[dim]Repository:[/] {repo_name}")
    console.print(f"[dim]Root:[/] {repo_root}")

    db = _get_config_db()

    # Check workspace name
    current_workspace = _get_workspace_name()

    if current_workspace is None:
        console.print("[red]Error:[/] Not in a jj workspace")
        sys.exit(1)

    # Resolve which workspace to use
    workspace_name, workspace_root = _resolve_workspace(
        repo_name, repo_root, current_workspace, db, skip_workspace_check
    )

    # Ensure container is running (pass bypass_mode if using non-standard workspace)
    bypass_mode = skip_workspace_check and (current_workspace != _get_expected_workspace_name(repo_name, db))
    container_name = _ensure_container_running(repo_root, workspace_name, bypass_mode)

    # Execute command and exit
    console.print()
    console.print(f"[dim]Running:[/] {' '.join(command)}")
    console.print()

    cmd = ["docker", "exec", container_name] + command
    result = subprocess.run(cmd)
    sys.exit(result.returncode)


# Alias for backwards compatibility
@app.command(name="connect")
def _connect_alias() -> None:
    """Alias for 'pda shell' (deprecated, use 'pda shell' instead)."""
    console.print("[yellow]Note:[/] 'pda connect' is deprecated, use 'pda shell' instead")
    console.print()
    shell()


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
    db = _get_config_db()

    # Clean up main container
    if _container_exists(client, container_name):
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
    else:
        console.print("[yellow]Container does not exist, nothing to cleanup[/]")

    # Check for bypass containers and prompt to clean them up
    bypass_containers = db.get_bypass_containers(repo_root)
    if bypass_containers:
        console.print()
        console.print(f"[yellow]Found {len(bypass_containers)} bypass container(s):[/]")
        for bc in bypass_containers:
            console.print(f"  - {bc['container_name']} (workspace: {bc['workspace_name']})")
        console.print()
        response = input("Also clean up bypass containers? [y/N]: ").strip().lower()
        if response in ("y", "yes"):
            for bc in bypass_containers:
                bc_name = bc["container_name"]
                if _container_exists(client, bc_name):
                    try:
                        container = client.containers.get(bc_name)
                        if container.status == "running":
                            console.print(f"[yellow]  Stopping {bc_name}...[/]")
                            container.stop()
                        console.print(f"[yellow]  Removing {bc_name}...[/]")
                        container.remove()
                        console.print(f"[green]  ✓ Removed {bc_name}[/]")
                    except Exception as e:
                        console.print(f"[red]  ✗ Error removing {bc_name}: {e}[/]")
                else:
                    console.print(f"[dim]  {bc_name} does not exist[/]")
                # Remove from tracking regardless of whether it existed
                db.remove_bypass_container(repo_root, bc_name)

    console.print()
    console.print("[dim]Note: Workspace data is preserved[/]")
    console.print(f"[dim]Agent workspace:[/] {repo_root.parent / (repo_name + '_agent')}")


# =============================================================================
# Config subcommands
# =============================================================================

# Command groups for config subcommand
_config_commands_group = cyclopts.Group("Configuration", sort_key=1)
_container_commands_group = cyclopts.Group("Container Configuration", sort_key=2)
_image_config_group = cyclopts.Group("Image Configuration", sort_key=3)

config_app = cyclopts.App(
    name="config",
    help="Manage pda configuration.",
)


@config_app.command(name="add-path", group=_container_commands_group)
def config_add_path(
    LOCAL_PATH: Path,
    CONTAINER_PATH: str | None = None,
    /,
    *,
    mode: Mode = "rw",
    global_: Annotated[bool, Parameter(negative=False)] = False,
    ignore: Annotated[bool, Parameter(negative=False)] = False,
) -> None:
    """Add a path mapping for container bind mounts.

    Args:
        LOCAL_PATH: Path on the host to map into the container
        CONTAINER_PATH: Path inside the container (default: /workspace/<basename>)
        mode: 'rw' for read-write, 'ro' for read-only
        --global: Make this mapping available to all projects (default: project-specific, i.e. local to the repo)
        --ignore: Add LOCAL_PATH to .gitignore (only valid for project-scoped paths)
    """
    LOCAL_PATH = LOCAL_PATH.resolve()

    if not LOCAL_PATH.exists():
        console.print(f"[red]Error:[/] Path does not exist: {LOCAL_PATH}")
        sys.exit(1)

    # Determine scope from --global flag
    scope: Scope = "global" if global_ else "project"

    # For project scope, get the current project
    project_path = None
    if scope == "project":
        try:
            _, project_path = _get_repo_info()
        except SystemExit:
            console.print("[red]Error:[/] Must be in a git repository for project-scoped paths")
            sys.exit(1)

    db = _get_config_db()
    
    # Store container path
    container_path_raw = CONTAINER_PATH or f"/workspace/{LOCAL_PATH.name}"
    
    # Look up image schema for env var resolution
    image = db.get_docker_image(project_path)
    schema = db.get_image_schema_by_name(image)
    
    # Resolve env vars using schema if available
    container_path_resolved, unresolved_vars = resolve_container_path(
        container_path_raw, schema=schema
    )
    if unresolved_vars:
        console.print(f"[yellow]Warning:[/] Unknown environment variable(s) in path: {', '.join(unresolved_vars)}")
        console.print(f"[dim]  Import schema with 'pda config import-image-schema {image}'[/]")
        console.print(f"[dim]  The path will be resolved at container runtime[/]")
    
    # Use resolved path for storage (if fully resolved), otherwise raw
    container_path_for_storage = container_path_resolved if not unresolved_vars else container_path_raw
    
    # Check if this would override existing mappings (global or project)
    if scope == "project":
        overridden = []
        for m in db.list_paths(scope="global"):
            m_container = str(m.container_path) if m.container_path else f"/workspace/{m.local_path.name}"
            if m_container == container_path_for_storage:
                overridden.append((m.id, m.local_path, m.scope))
        for m in db.list_paths(scope="project", project_path=project_path):
            m_container = str(m.container_path) if m.container_path else f"/workspace/{m.local_path.name}"
            if m_container == container_path_for_storage:
                overridden.append((m.id, m.local_path, m.scope))
        if overridden:
            console.print(f"[yellow]Warning:[/] This project mapping will override existing mapping(s):")
            for mid, mpath, mscope in overridden:
                console.print(f"  ID {mid} [{mscope}]: {mpath}")
    
    mapping_id = db.add_path(
        local_path=LOCAL_PATH,
        container_path=container_path_for_storage,
        container_path_raw=container_path_raw,
        mode=mode,
        scope=scope,
        project_path=project_path,
    )

    console.print(f"[green]✓ Added path mapping (ID: {mapping_id})[/]")
    console.print(f"  Local: {LOCAL_PATH}")
    if container_path_raw != container_path_for_storage:
        console.print(f"  Container: {container_path_raw} ({container_path_for_storage})")
    else:
        console.print(f"  Container: {container_path_raw}")
    console.print(f"  Mode: {mode}")
    console.print(f"  Scope: {scope}")

    # Handle --ignore flag for project-scoped paths
    if ignore:
        if scope == "global":
            console.print("[yellow]Warning:[/] --ignore only applies to project-scoped paths, ignoring")
        elif project_path:
            if _is_ignored(project_path, LOCAL_PATH):
                console.print(f"[dim]Path already in .gitignore[/]")
            else:
                if _add_to_gitignore(project_path, LOCAL_PATH):
                    console.print(f"[green]✓ Added {LOCAL_PATH.name} to .gitignore[/]")


@config_app.command(name="remove-path", group=_container_commands_group)
def config_remove_path(
    identifier: Path,
    /,
) -> None:
    """Remove a path mapping by ID or local path.

    Args:
        identifier: The ID (number) or local path of the mapping to remove
    """
    db = _get_config_db()
    
    # Try to parse as ID first, otherwise treat as path
    mapping = None
    try:
        mapping_id = int(str(identifier))
        mapping = db.get_path_by_id(mapping_id)
    except ValueError:
        # Not an integer, treat as path
        mapping_id = None
        all_mappings = db.list_paths(scope="global")
        project_path = _get_repo_info()[1] if _get_repo_info_silent() else None
        if project_path:
            all_mappings.extend(db.list_paths(scope="project", project_path=project_path))
        for m in all_mappings:
            if m.local_path == identifier.resolve():
                mapping = m
                mapping_id = m.id
                break
    
    if mapping is None:
        console.print(f"[red]Error:[/] No mapping found with ID or path: {identifier}")
        sys.exit(1)

    console.print("[yellow]Removing path mapping:[/]")
    console.print(f"  ID: {mapping.id}")
    console.print(f"  Local: {mapping.local_path}")
    console.print(f"  Container: {mapping.container_path}")

    # Check if path is in .gitignore (only for project-scoped paths)
    if mapping.scope == "project" and mapping.local_path.exists():
        # Try to find the project root from the database
        # We need to query the DB to get the project_path
        with sqlite3.connect(db.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT project_path FROM path_mappings WHERE id = ?",
                (mapping_id,),
            ).fetchone()
            project_path = Path(row["project_path"]) if row and row["project_path"] else None

        if project_path and _is_ignored(project_path, mapping.local_path):
            console.print()
            console.print(f"[yellow]Note:[/] {mapping.local_path.name} is in .gitignore")
            # Prompt for removal
            response = input("Remove from .gitignore? [y/N]: ").strip().lower()
            if response in ("y", "yes"):
                if _remove_from_gitignore(project_path, mapping.local_path):
                    console.print(f"[green]✓ Removed from .gitignore[/]")
                else:
                    console.print(f"[yellow]Warning:[/] Could not remove from .gitignore")

    if db.remove_path(mapping_id):
        console.print("[green]✓ Removed[/]")
    else:
        console.print("[red]Error:[/] Failed to remove mapping")


def _get_override_indicator(mapping, global_mappings: list, project_mappings: list) -> str:
    """Get visual indicator for path override status.
    
    For multiple mappings to the same container path, the newest one (highest ID) wins.
    
    Returns:
        "OVERRIDE" if this project mapping overrides a global one
        "overridden" if this global is overridden by a project mapping
        "" for normal mappings
    """
    mapping_container = str(mapping.container_path) if mapping.container_path else f"/workspace/{mapping.local_path.name}"
    
    # Get all mappings that target this container path
    all_mappings = list(global_mappings) + list(project_mappings)
    conflicting = [m for m in all_mappings 
                   if (str(m.container_path) if m.container_path else f"/workspace/{m.local_path.name}") == mapping_container]
    
    if len(conflicting) <= 1:
        return ""
    
    # Find the newest (highest ID)
    newest = max(conflicting, key=lambda m: m.id)
    
    if mapping.id == newest.id:
        # This is the newest - it overrides others
        if mapping.scope == "project" and any(m.scope == "global" for m in conflicting if m.id != mapping.id):
            return "OVERRIDE"
        return ""
    else:
        # This is not the newest - it's overridden by the newer one
        return "overridden"


@config_app.command(name="list-image-env", group=_container_commands_group)
def config_list_image_env(
    *,
    refresh: Annotated[bool, Parameter(name="--refresh", negative=False)] = False,
) -> None:
    """Show environment variables from the configured Docker image.
    
    Checks for a cached schema first. If not found or --refresh is used,
    inspects the image and stores the schema.
    
    Args:
        --refresh: Force refresh from image, ignoring cached schema
    """
    db = _get_config_db()
    
    # Get project path if in a repo
    project_path = None
    try:
        _, project_path = _get_repo_info()
    except SystemExit:
        pass
    
    image = db.get_docker_image(project_path)
    console.print(f"[bold]Docker image:[/] {image}")
    console.print()
    
    # Check if we have a cached schema
    schema = None
    if not refresh:
        schema = db.get_image_schema_by_name(image)
        if schema:
            console.print("[dim](Using cached schema)[/]")
            console.print()
    
    # If no cached schema or refresh requested, inspect the image
    if schema is None:
        try:
            import subprocess
            import json
            from pi_docker_agent.config import ImageEnvSchema, ImageEnvVar
            
            # Get image ID
            id_result = subprocess.run(
                ["docker", "inspect", "--format", "{{json .Id}}", image],
                capture_output=True,
                text=True,
                check=True,
            )
            image_id = json.loads(id_result.stdout)
            
            # Get env vars
            env_result = subprocess.run(
                ["docker", "inspect", "--format", "{{json .Config.Env}}", image],
                capture_output=True,
                text=True,
                check=True,
            )
            env_list = json.loads(env_result.stdout)
            
            if not env_list:
                console.print("[dim]No environment variables defined in image[/]")
                return
            
            # Build schema
            schema = ImageEnvSchema(image_name=image)
            for env in sorted(env_list):
                if "=" in env:
                    key, value = env.split("=", 1)
                    if "$" in value:
                        schema.vars[key] = ImageEnvVar(name=key, derived_from=value)
                    else:
                        schema.vars[key] = ImageEnvVar(name=key, default_value=value)
            
            # Store the schema
            db.store_image_schema(image_id, image, schema)
            console.print(f"[green]✓ Stored schema for {image}[/]")
            console.print()
            
        except subprocess.CalledProcessError as e:
            console.print(f"[red]Error:[/] Could not inspect image: {e.stderr.strip()}")
            console.print("[dim]Make sure the image is available locally (docker pull <image>)[/]")
            sys.exit(1)
        except FileNotFoundError:
            console.print("[red]Error:[/] Docker not found in PATH")
            sys.exit(1)
    
    # Display the schema
    if schema and schema.vars:
        console.print("[dim]Environment variables:[/]")
        for key in sorted(schema.vars.keys()):
            var = schema.vars[key]
            if var.default_value:
                console.print(f"  {key}={var.default_value}")
            elif var.derived_from:
                # Show resolved value if possible
                resolved = schema.get_resolved_vars()
                if key in resolved:
                    console.print(f"  {key}={resolved[key]} [dim]({var.derived_from})[/]")
                else:
                    console.print(f"  {key}={var.derived_from}")


@config_app.command(name="import-image-schema", group=_image_config_group)
def config_import_image_schema(
    image: str | None = None,
    /,
) -> None:
    """Import environment variable schema from a Docker image.
    
    Inspects the image and stores its environment variables in the database
    for use in path resolution. Uses image ID (hash) as the key.
    
    Args:
        image: Docker image name (default: use configured image)
    """
    db = _get_config_db()
    
    # Get image name
    if image is None:
        project_path = None
        try:
            _, project_path = _get_repo_info()
        except SystemExit:
            pass
        image = db.get_docker_image(project_path)
    
    console.print(f"[bold]Importing schema from:[/] {image}")
    
    # Inspect image to get both ID and env vars
    try:
        import subprocess
        import json
        
        # Get image ID
        id_result = subprocess.run(
            ["docker", "inspect", "--format", "{{json .Id}}", image],
            capture_output=True,
            text=True,
            check=True,
        )
        image_id = json.loads(id_result.stdout)
        
        # Get env vars
        env_result = subprocess.run(
            ["docker", "inspect", "--format", "{{json .Config.Env}}", image],
            capture_output=True,
            text=True,
            check=True,
        )
        from pi_docker_agent.config import ImageEnvSchema, ImageEnvVar
        
        env_list = json.loads(env_result.stdout)
        
        # Build schema
        schema = ImageEnvSchema(image_name=image)
        
        for env in sorted(env_list):
            if "=" in env:
                key, value = env.split("=", 1)
                # Check if value references other vars
                if "$" in value:
                    schema.vars[key] = ImageEnvVar(
                        name=key,
                        derived_from=value,
                    )
                else:
                    schema.vars[key] = ImageEnvVar(
                        name=key,
                        default_value=value,
                    )
        
        # Store schema with image_id as key
        db.store_image_schema(image_id, image, schema)
        
        console.print(f"[green]✓ Stored schema for {image}[/]")
        console.print(f"  Image ID: {image_id[:19]}...")
        console.print(f"  Variables: {len(schema.vars)}")
        
        # Show resolved vars
        resolved = schema.get_resolved_vars()
        if resolved:
            console.print()
            console.print("[dim]Resolved paths:[/]")
            for key in sorted(resolved.keys())[:5]:  # Show first 5
                console.print(f"  {key}={resolved[key]}")
            if len(resolved) > 5:
                console.print(f"  ... and {len(resolved) - 5} more")
                
    except subprocess.CalledProcessError as e:
        console.print(f"[red]Error:[/] Could not inspect image: {e.stderr.strip()}")
        sys.exit(1)
    except FileNotFoundError:
        console.print("[red]Error:[/] Docker not found in PATH")
        sys.exit(1)


@config_app.command(name="list-image-schemas", group=_image_config_group)
def config_list_image_schemas() -> None:
    """List stored image environment schemas."""
    db = _get_config_db()
    schemas = db.list_image_schemas()
    
    if not schemas:
        console.print("[dim]No image schemas stored[/]")
        console.print("[dim]Use 'pda config import-image-schema <image>' to import[/]")
        return
    
    table = Table(width=None, pad_edge=False)
    table.add_column("Image Name", overflow="ignore")
    table.add_column("Image ID", overflow="ignore")
    table.add_column("Schema Version", justify="center", overflow="ignore")
    
    for image_id, image_name, version in schemas:
        table.add_row(image_name, image_id, f"v{version}")
    
    console.print(table)


@config_app.command(name="set", group=_config_commands_group)
def config_set(
    key: str,
    value: str,
    /,
    *,
    global_: Annotated[bool, Parameter(name="--global", negative=False)] = False,
    force: Annotated[bool, Parameter(name="--force", negative=False)] = False,
) -> None:
    """Set a configuration value.

    Common keys:
      - docker_image: The Docker image to use (e.g., ghcr.io/mariozechner/pi-coding-agent:latest)

    Args:
        key: The configuration key
        value: The value to set
        --global: Set globally (default: project-specific)
        --force: Allow setting unknown keys without validation
    """
    db = _get_config_db()
    
    # Validate the key against schema
    is_valid, message = db.validate_config_key(key)
    if not is_valid and not force:
        console.print(f"[red]Error:[/] {message}")
        console.print("[dim]Use --force to set this key anyway[/]")
        sys.exit(1)
    if not is_valid and force:
        console.print(f"[yellow]Warning:[/] {message}")
        console.print(f"[dim]Setting anyway due to --force[/]")
    elif is_valid:
        # Show description for known keys
        console.print(f"[dim]{message}[/]")
    
    scope: Scope = "global" if global_ else "project"
    project_path = None
    
    if scope == "project":
        try:
            _, project_path = _get_repo_info()
        except SystemExit:
            console.print("[red]Error:[/] Must be in a git repository for project-scoped settings")
            sys.exit(1)
    
    db.set_setting(key, value, scope=scope, project_path=project_path)
    
    if scope == "global":
        console.print(f"[green]✓ Set globally:[/] {key} = {value}")
    else:
        console.print(f"[green]✓ Set for project:[/] {key} = {value}")


@config_app.command(name="list-keys", group=_config_commands_group)
def config_list_keys() -> None:
    """List all valid configuration keys and their current values."""
    from pi_docker_agent.config import CURRENT_CONFIG_SCHEMA
    
    db = _get_config_db()
    
    # Get project path if in a repo
    project_path = None
    try:
        _, project_path = _get_repo_info()
    except SystemExit:
        pass
    
    console.print(f"[bold]Configuration keys (schema v{CURRENT_CONFIG_SCHEMA.version}):[/]")
    
    if not CURRENT_CONFIG_SCHEMA.keys:
        console.print("[dim]No configuration keys defined[/]")
        return
    
    table = Table(width=None, pad_edge=False)
    table.add_column("Key", overflow="ignore")
    table.add_column("Value", overflow="ignore")
    table.add_column("Scope", justify="center", overflow="ignore")
    table.add_column("Default", overflow="ignore")
    table.add_column("Description", overflow="ignore")
    
    for key_name in CURRENT_CONFIG_SCHEMA.get_valid_keys():
        key_def = CURRENT_CONFIG_SCHEMA.get_key(key_name)
        if not key_def:
            continue
        
        # Check if key is set (project first, then global)
        value = None
        scope_str = ""
        if project_path:
            value = db.get_setting(key_name, scope="project", project_path=project_path)
            if value:
                scope_str = "project"
        if value is None:
            value = db.get_setting(key_name, scope="global")
            if value:
                scope_str = "global"
        
        if value:
            value_display = f"[green]{value}[/]"
        else:
            value_display = "[dim]UNSET[/]"
        
        default_display = key_def.default_value or "[dim]UNSET[/]"
        
        table.add_row(
            key_name,
            value_display,
            scope_str,
            default_display,
            f"[dim]{key_def.description}[/]",
        )
    
    console.print(table)


@config_app.command(name="get", group=_config_commands_group)
def config_get(
    key: str,
    /,
) -> None:
    """Get a configuration value.

    Checks project scope first, then falls back to global.

    Args:
        key: The configuration key
    """
    db = _get_config_db()
    
    project_path = None
    try:
        _, project_path = _get_repo_info()
    except SystemExit:
        pass
    
    # Check project scope first
    if project_path:
        project_value = db.get_setting(key, scope="project", project_path=project_path)
        if project_value:
            global_value = db.get_setting(key, scope="global")
            console.print(f"[bold]{key}:[/] {project_value}")
            if global_value and global_value != project_value:
                console.print(f"[dim](overrides global: {global_value})[/]")
            return
    
    # Show global value
    global_value = db.get_setting(key, scope="global")
    if global_value:
        console.print(f"[bold]{key}:[/] {global_value}")
    else:
        console.print(f"[dim]{key}: not set[/]")


@config_app.command(name="list", group=_config_commands_group)
def config_list(
    *,
    filter_scope: Scope | None = None,
) -> None:
    """List all configuration (settings and path mappings).

    Args:
        filter_scope: Filter by scope (global or project)
    """
    db = _get_config_db()

    # For project scope filter, get current project
    project_path = None
    try:
        _, project_path = _get_repo_info()
    except SystemExit:
        pass  # Not in a repo, that's ok
    
    # Show Settings section
    console.print("[bold]Settings[/]")
    
    settings_data = []
    
    # Check docker_image setting
    for check_scope in (["project", "global"] if filter_scope is None else [filter_scope]):
        if check_scope == "project" and project_path:
            value = db.get_setting("docker_image", scope="project", project_path=project_path)
            if value:
                settings_data.append(("docker_image", value, "project"))
        elif check_scope == "global":
            value = db.get_setting("docker_image", scope="global")
            if value:
                settings_data.append(("docker_image", value, "global"))
    
    if settings_data:
        from pi_docker_agent.config import CURRENT_CONFIG_SCHEMA
        
        settings_table = Table(width=None, pad_edge=False)
        settings_table.add_column("Key", overflow="ignore")
        settings_table.add_column("Value", overflow="ignore")
        settings_table.add_column("Scope", justify="center", overflow="ignore")
        settings_table.add_column("Description", overflow="ignore")
        
        for key, value, scope in settings_data:
            # Get description from schema
            config_key = CURRENT_CONFIG_SCHEMA.get_key(key)
            description = config_key.description if config_key else ""
            
            settings_table.add_row(key, value, scope, f"[dim]{description}[/]")
        
        console.print(settings_table)
    else:
        console.print("  [dim]No settings configured[/]")
    
    console.print()
    
    # Show Path Mappings section
    console.print("[bold]Path Mappings[/]")
    
    # Get filtered mappings for display
    if filter_scope == "project":
        mappings = db.list_paths(scope="project", project_path=project_path)
    elif filter_scope == "global":
        mappings = db.list_paths(scope="global")
    else:
        # No scope filter - show all applicable (global + current project)
        if project_path:
            mappings = db.get_paths_for_project(project_path)
        else:
            mappings = db.list_paths(scope="global")
    
    if not mappings:
        console.print("  [dim]No path mappings configured[/]")
        console.print("  [dim]Add one with: pda config add-path <local_path>[/]")
        return

    # Get all mappings for override detection
    global_mappings = db.list_paths(scope="global")
    project_mappings = db.list_paths(scope="project", project_path=project_path) if project_path else []
    
    table = Table(width=None, pad_edge=False)
    table.add_column("ID", justify="right", overflow="ignore")
    table.add_column("Local Path", overflow="ignore")
    table.add_column("Container Path", overflow="ignore")
    table.add_column("Mode", justify="center", overflow="ignore")
    table.add_column("Scope", justify="center", overflow="ignore")

    for m in mappings:
        # Determine override status
        override_status = _get_override_indicator(m, global_mappings, project_mappings)
        
        # Color paths based on override status
        local_path_str = str(m.local_path)
        container_path_str = str(m.container_path) if m.container_path else "-"
        
        if override_status == "OVERRIDE":
            # This project mapping is overriding a global
            local_path_display = f"[green]{local_path_str}[/green]"
            container_path_display = f"[green]{container_path_str}*[/green]"
        elif override_status == "overridden":
            # This global mapping is being overridden
            local_path_display = f"[red]{local_path_str}[/red]"
            container_path_display = f"[red]{container_path_str}[/red]"
        else:
            # Normal mapping - no color
            local_path_display = local_path_str
            # Show container path with resolved value in parens if different
            raw_path = m.container_path_raw or ""
            resolved_path = str(m.container_path) if m.container_path else ""
            
            if raw_path and resolved_path and raw_path != resolved_path:
                container_path_display = f"{raw_path} ({resolved_path})"
            elif raw_path:
                container_path_display = raw_path
            elif resolved_path:
                container_path_display = resolved_path
            else:
                container_path_display = "-"

        # Mode styling (consistent: ro = yellow, rw = no special color)
        if m.mode == "ro":
            mode_display = f"[yellow]{m.mode}[/yellow]"
        else:
            mode_display = m.mode

        # Scope - no special coloring
        scope_display = m.scope

        table.add_row(
            str(m.id),
            local_path_display,
            container_path_display,
            mode_display,
            scope_display,
        )

    console.print(table)


# =============================================================================
# Doctor command
# =============================================================================


def _check_command(cmd: str, args: list[str] | None = None) -> tuple[str, bool, str]:
    """Check if a command exists and optionally runs.

    Returns:
        Tuple of (command_name, success, details)
    """
    path = shutil.which(cmd)
    if path is None:
        return cmd, False, "not found in PATH"

    if args:
        try:
            result = subprocess.run(
                [cmd] + args,
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                return cmd, True, f"{path} ({result.stdout.strip()[:30]})"
            return cmd, False, f"exited with code {result.returncode}"
        except subprocess.TimeoutExpired:
            return cmd, False, "timed out"
        except Exception as e:
            return cmd, False, str(e)

    return cmd, True, path


@app.command
def doctor(*, verbose: bool = False) -> None:
    """Run health checks on pda configuration and environment.

    Checks the following:
      - Required commands are available (docker, git, jj, python)
      - Docker daemon is accessible
      - Required configuration is set (docker_image)
      - Image schema is stored for the configured image
      - Path mappings are valid

    Args:
        --verbose: Show detailed output for all checks
    """
    console.print("[bold]Running pda health checks...[/]")
    console.print()

    all_checks_passed = True
    check_results: list[tuple[str, bool, str]] = []

    # Run command checks in parallel
    commands_to_check: list[tuple[str, list[str] | None]] = [
        ("docker", ["--version"]),
        ("git", ["--version"]),
        ("jj", ["--version"]),
        ("python", ["--version"]),
        ("bash", ["--version"]),
    ]

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(_check_command, cmd, args) for cmd, args in commands_to_check]
        for future in concurrent.futures.as_completed(futures):
            name, ok, details = future.result()
            check_results.append((f"Command: {name}", ok, details))

    # Check Docker connectivity
    docker_ok = False
    docker_details = ""
    try:
        client = _get_docker_client()
        version = client.version()
        docker_ok = True
        server_version = version.get("Version", "unknown")
        api_version = version.get("ApiVersion", "unknown")
        docker_details = f"Server {server_version}, API {api_version}"
    except Exception as e:
        docker_details = str(e)
    check_results.append(("Docker connection", docker_ok, docker_details))

    # Check configuration
    db = _get_config_db()

    # Get project path if in a repo
    project_path: Path | None = None
    try:
        _, project_path = _get_repo_info()
    except SystemExit:
        pass

    # Check docker_image is configured
    image = db.get_docker_image(project_path, default="")
    if image:
        check_results.append(("Config: docker_image", True, image))
    else:
        check_results.append(("Config: docker_image", False, "not configured"))
        all_checks_passed = False

    # Only check image availability if we have an image configured
    if image and docker_ok:
        try:
            client = _get_docker_client()
            client.images.get(image)
            check_results.append((f"Docker image: {image}", True, "available locally"))
        except NotFound:
            check_results.append((f"Docker image: {image}", False, "not found locally - run 'docker pull'"))
            all_checks_passed = False
        except Exception as e:
            check_results.append((f"Docker image: {image}", False, str(e)))
            all_checks_passed = False

        # Check image schema
        schema = db.get_image_schema_by_name(image)
        if schema:
            check_results.append(("Image schema", True, f"stored for {image}"))
        else:
            check_results.append(("Image schema", False, f"not stored - run 'pda config import-image-schema {image}'"))
            all_checks_passed = False

    # Check repository state if in a repo
    if project_path:
        # Check git repo
        git_ok = (project_path / ".git").exists()
        check_results.append(("Git repository", git_ok, str(project_path) if git_ok else "not a git repo"))
        if not git_ok:
            all_checks_passed = False

        # Check jj colocation
        jj_ok = (project_path / ".jj").exists()
        check_results.append(("JJ colocation", jj_ok, "colocated" if jj_ok else "not colocated"))
        if not jj_ok:
            all_checks_passed = False

        # Check agent workspace exists
        workspace_name = _get_workspace_name()
        if workspace_name:
            repo_name = project_path.name
            expected_workspace = _get_expected_workspace_name(repo_name, db)
            if workspace_name == expected_workspace:
                check_results.append(("Agent workspace", True, f"{workspace_name}"))
            else:
                workspace_path = project_path / "workspaces" / expected_workspace
                if workspace_path.exists():
                    check_results.append(("Agent workspace", False, f"exists but not active (run 'cd {workspace_path}')"))
                else:
                    check_results.append(("Agent workspace", False, f"missing - expected {expected_workspace}"))
                all_checks_passed = False
        else:
            check_results.append(("Agent workspace", False, "not in a jj workspace"))
            all_checks_passed = False

        # Check path mappings
        path_mappings = db.get_paths_for_project(project_path)
        if path_mappings:
            check_results.append(("Path mappings", True, f"{len(path_mappings)} configured"))
            # Check for required mappings
            pi_agent_dir_mapped = _path_is_mapped(path_mappings, "/home/pi/.config/pi/agent")
            auth_mapped = _path_is_mapped(path_mappings, "/home/pi/.config/pi/agent/auth.json")
            sessions_mapped = _path_is_mapped(path_mappings, "/home/pi/.config/pi/agent/sessions")
            required_ok = pi_agent_dir_mapped or (auth_mapped and sessions_mapped)
            required_details = []
            if pi_agent_dir_mapped:
                required_details.append("full config dir mapped")
            else:
                if auth_mapped:
                    required_details.append("auth.json mapped")
                else:
                    required_details.append("auth.json NOT mapped")
                if sessions_mapped:
                    required_details.append("sessions mapped")
                else:
                    required_details.append("sessions NOT mapped")

            check_results.append(("Required paths", required_ok, ", ".join(required_details)))
            if not required_ok:
                all_checks_passed = False
        else:
            check_results.append(("Path mappings", False, "none configured"))
            check_results.append(("Required paths", False, "pi agent paths not mapped"))
            all_checks_passed = False

    # Check pi agent config directory exists on host
    host_config_path = _get_host_agent_config_path()
    if host_config_path:
        check_results.append(("Host config dir", True, str(host_config_path)))
        # Check for auth.json
        auth_path = host_config_path / "auth.json"
        if auth_path.exists():
            check_results.append(("Host auth.json", True, "exists"))
        else:
            check_results.append(("Host auth.json", False, "not found - API keys may not be available"))
    else:
        check_results.append(("Host config dir", False, "~/.config/pi/agent not found"))

    # Display results
    status_table = Table(width=None, pad_edge=False, show_header=False)
    status_table.add_column("Check", overflow="ignore")
    status_table.add_column("Status", overflow="ignore")
    status_table.add_column("Details", overflow="ignore")

    for name, ok, details in check_results:
        if ok:
            status_icon = "[green]✓[/]"
        else:
            status_icon = "[red]✗[/]"
            all_checks_passed = False
        if verbose or not ok:
            status_table.add_row(name, status_icon, details)

    console.print(status_table)

    console.print()
    if all_checks_passed:
        console.print("[green]All checks passed![/]")
    else:
        console.print("[red]Some checks failed.[/] Run with --verbose for details.")
        sys.exit(1)


# Register the config subcommand
app.command(config_app)


def main() -> None:
    """Entry point for the CLI."""
    app()


if __name__ == "__main__":
    main()
