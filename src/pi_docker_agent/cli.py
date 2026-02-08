"""CLI interface for pi-docker-agent using cyclopts."""

from __future__ import annotations

import sys
from pathlib import Path

import cyclopts
from rich.console import Console
from rich.table import Table

from pi_docker_agent.docker_ops import DockerManager
from pi_docker_agent.types import AgentStatus
from pi_docker_agent.version import __version__

app = cyclopts.App(
    name="pda",
    help="Pi Docker Agent - Manage pi-coding-agent containers",
    version=f"pda {__version__}",
)
console = Console()


def _get_docker_manager() -> DockerManager:
    """Get a Docker manager instance."""
    try:
        return DockerManager()
    except Exception as e:
        console.print(f"[red]Error connecting to Docker:[/] {e}")
        sys.exit(1)


@app.command
def spawn(
    name: str,
    *,
    workspace: Path | None = None,
    model: str = "openrouter/free",
    image: str = DockerManager.IMAGE_NAME,
    no_config: bool = False,
) -> None:
    """Spawn a new agent container.

    Args:
        name: Unique name for the agent container.
        workspace: Path to workspace directory (defaults to ./workspaces/<name>).
        model: Model to use for the agent.
        image: Docker image to use.
        no_config: Don't mount the pi config directory.
    """
    mgr = _get_docker_manager()

    # Default workspace path
    if workspace is None:
        workspace = Path.cwd() / "workspaces" / name

    from pi_docker_agent.types import AgentConfig
    config = AgentConfig(
        name=name,
        workspace_path=workspace,
        model=model,
        image=image,
        mount_config=not no_config,
    )

    try:
        info = mgr.spawn_agent(config)
        console.print(f"[green]✓[/] Spawned agent '{name}'")
        console.print(f"  Container: {info.container_id}")
        console.print(f"  Workspace: {info.workspace_path}")
        console.print(f"  Model:     {info.model}")
        console.print(f"  Status:    {info.status.value}")
        console.print()
        console.print(f"[dim]Open shell with:[/] pda shell {name}")
    except ValueError as e:
        console.print(f"[red]Error:[/] {e}")
        sys.exit(1)
    except RuntimeError as e:
        console.print(f"[red]Error:[/] {e}")
        sys.exit(1)


@app.command(name="list")
def ls() -> None:
    """List all agent containers."""
    mgr = _get_docker_manager()
    agents = mgr.list_agents()

    if not agents:
        console.print("[dim]No agent containers found[/]")
        console.print("[dim]Spawn one with: pda spawn <name>[/]")
        return

    table = Table(title="Agent Containers")
    table.add_column("Name", style="cyan")
    table.add_column("Status", style="green")
    table.add_column("Container", style="dim")
    table.add_column("Workspace")
    table.add_column("Model")
    table.add_column("IP")

    for agent in agents:
        status_style = {
            AgentStatus.RUNNING: "green",
            AgentStatus.STOPPED: "red",
            AgentStatus.PAUSED: "yellow",
            AgentStatus.ERROR: "red",
        }.get(agent.status, "white")

        table.add_row(
            agent.name,
            f"[{status_style}]{agent.status.value}[/{status_style}]",
            agent.container_id,
            str(agent.workspace_path),
            agent.model,
            agent.ip_address or "-",
        )

    console.print(table)


@app.command
def info(name: str) -> None:
    """Show detailed information about an agent.

    Args:
        name: Name of the agent container.
    """
    mgr = _get_docker_manager()

    agent = mgr.get_agent(name)
    if agent is None:
        console.print(f"[red]Error:[/] Agent '{name}' not found")
        sys.exit(1)

    status_style = {
        AgentStatus.RUNNING: "green",
        AgentStatus.STOPPED: "red",
        AgentStatus.PAUSED: "yellow",
        AgentStatus.ERROR: "red",
    }.get(agent.status, "white")

    console.print(f"[cyan]Agent:[/] {agent.name}")
    console.print(f"[cyan]Container:[/] {agent.container_id}")
    console.print(f"[cyan]Status:[/] [{status_style}]{agent.status.value}[/{status_style}]")
    console.print(f"[cyan]Workspace:[/] {agent.workspace_path}")
    console.print(f"[cyan]Model:[/] {agent.model}")
    console.print(f"[cyan]Created:[/] {agent.created_at}")
    if agent.ip_address:
        console.print(f"[cyan]IP Address:[/] {agent.ip_address}")


@app.command
def shell(name: str) -> None:
    """Open a shell in an agent container.

    Args:
        name: Name of the agent container.
    """
    mgr = _get_docker_manager()

    agent = mgr.get_agent(name)
    if agent is None:
        console.print(f"[red]Error:[/] Agent '{name}' not found")
        sys.exit(1)

    if agent.status != AgentStatus.RUNNING:
        console.print(f"[yellow]Agent '{name}' is not running (status: {agent.status.value})[/]")
        console.print(f"[dim]Start it with: pda start {name}[/]")
        sys.exit(1)

    # This will attach to the container's TTY
    exit_code = mgr.exec_in_agent(name, ["/bin/bash"])
    sys.exit(exit_code)


@app.command
def logs(name: str, *, follow: bool = False, tail: int = 100) -> None:
    """Show logs from an agent container.

    Args:
        name: Name of the agent container.
        follow: Follow log output.
        tail: Number of lines to show from end.
    """
    mgr = _get_docker_manager()

    try:
        logs_output = mgr.get_agent_logs(name, follow=follow, tail=tail)
        console.print(logs_output, end="")
    except ValueError as e:
        console.print(f"[red]Error:[/] {e}")
        sys.exit(1)


@app.command
def start(name: str) -> None:
    """Start a stopped agent container.

    Args:
        name: Name of the agent container.
    """
    mgr = _get_docker_manager()

    agent = mgr.get_agent(name)
    if agent is None:
        console.print(f"[red]Error:[/] Agent '{name}' not found")
        sys.exit(1)

    if agent.status == AgentStatus.RUNNING:
        console.print(f"[yellow]Agent '{name}' is already running[/]")
        return

    if mgr.start_agent(name):
        console.print(f"[green]✓[/] Started agent '{name}'")
    else:
        console.print(f"[red]Error:[/] Failed to start agent '{name}'")
        sys.exit(1)


@app.command
def stop(name: str) -> None:
    """Stop an agent container.

    Args:
        name: Name of the agent container.
    """
    mgr = _get_docker_manager()

    agent = mgr.get_agent(name)
    if agent is None:
        console.print(f"[red]Error:[/] Agent '{name}' not found")
        sys.exit(1)

    if agent.status == AgentStatus.STOPPED:
        console.print(f"[yellow]Agent '{name}' is already stopped[/]")
        return

    if mgr.stop_agent(name):
        console.print(f"[green]✓[/] Stopped agent '{name}'")
    else:
        console.print(f"[red]Error:[/] Failed to stop agent '{name}'")
        sys.exit(1)


@app.command
def rm(name: str, *, force: bool = False) -> None:
    """Remove an agent container.

    Args:
        name: Name of the agent container.
        force: Force removal even if running.
    """
    mgr = _get_docker_manager()

    agent = mgr.get_agent(name)
    if agent is None:
        console.print(f"[red]Error:[/] Agent '{name}' not found")
        sys.exit(1)

    if agent.status == AgentStatus.RUNNING and not force:
        console.print(f"[red]Error:[/] Agent '{name}' is running. Use --force to remove.")
        sys.exit(1)

    if mgr.remove_agent(name, force=force):
        console.print(f"[green]✓[/] Removed agent '{name}'")
    else:
        console.print(f"[red]Error:[/] Failed to remove agent '{name}'")
        sys.exit(1)


@app.command(name="exec")
def exec_cmd(name: str, command: list[str], *, no_tty: bool = False) -> None:
    """Execute a command in an agent container.

    Args:
        name: Name of the agent container.
        command: Command to execute.
        no_tty: Don't allocate a TTY (for scripting).
    """
    mgr = _get_docker_manager()

    agent = mgr.get_agent(name)
    if agent is None:
        console.print(f"[red]Error:[/] Agent '{name}' not found")
        sys.exit(1)

    if agent.status != AgentStatus.RUNNING:
        console.print(f"[yellow]Agent '{name}' is not running (status: {agent.status.value})[/]")
        console.print(f"[dim]Start it with: pda start {name}[/]")
        sys.exit(1)

    # This will attach to the container's stdio for interactive use
    exit_code = mgr.exec_in_agent(name, command, interactive=not no_tty)
    sys.exit(exit_code)


@app.command
def prune(*, workspaces: bool = False) -> None:
    """Remove all stopped agents and optionally their workspaces.

    Args:
        workspaces: Also delete workspace directories.
    """
    mgr = _get_docker_manager()

    removed_agents, removed_workspaces = mgr.prune_agents(remove_workspaces=workspaces)

    if not removed_agents:
        console.print("[dim]No stopped agents to remove[/]")
        return

    console.print(f"[green]✓[/] Removed {len(removed_agents)} stopped agent(s):")
    for name in removed_agents:
        console.print(f"  - {name}")

    if removed_workspaces:
        console.print(f"[green]✓[/] Removed {len(removed_workspaces)} workspace(s):")
        for path in removed_workspaces:
            console.print(f"  - {path}")


@app.command
def network(
    name: str | None = None,
    *,
    create: bool = False,
    list: bool = False,
    delete: bool = False,
) -> None:
    """Manage Docker networks for inter-agent communication.

    Args:
        name: Network name (required for create/delete).
        create: Create a new network.
        list: List all pda-managed networks.
        delete: Delete a network.
    """
    mgr = _get_docker_manager()

    if list:
        networks = mgr.list_networks()
        if not networks:
            console.print("[dim]No pda-managed networks found[/]")
            console.print("[dim]Create one with: pda network <name> --create[/]")
            return

        table = Table(title="PDA Networks")
        table.add_column("Name", style="cyan")
        table.add_column("ID", style="dim")
        table.add_column("Driver")
        table.add_column("Agents")

        for net in networks:
            agents = ", ".join(c["name"] for c in net["containers"]) or "-"
            table.add_row(net["name"], net["id"], net["driver"], agents)

        console.print(table)
        return

    if create:
        if not name:
            console.print("[red]Error:[/] Network name required for creation")
            sys.exit(1)

        net_id = mgr.create_network(name)
        console.print(f"[green]✓[/] Created network '{name}' (ID: {net_id})")
        console.print(f"[dim]Use with: pda spawn <agent> --network {name}[/]")
        return

    if delete:
        if not name:
            console.print("[red]Error:[/] Network name required for deletion")
            sys.exit(1)

        if mgr.remove_network(name):
            console.print(f"[green]✓[/] Removed network '{name}'")
        else:
            console.print(f"[red]Error:[/] Network '{name}' not found")
            sys.exit(1)
        return

    # Show network details if name provided
    if name:
        net = mgr.get_network(name)
        if not net:
            console.print(f"[red]Error:[/] Network '{name}' not found")
            sys.exit(1)

        console.print(f"[cyan]Network:[/] {net['name']}")
        console.print(f"[cyan]ID:[/] {net['id']}")
        console.print(f"[cyan]Driver:[/] {net['driver']}")
        if net["containers"]:
            console.print("[cyan]Connected Agents:[/]")
            for c in net["containers"]:
                console.print(f"  - {c['name']} ({c['ip']})")
        else:
            console.print("[cyan]Connected Agents:[/] none")
    else:
        # Default to list
        console.print("[dim]Use --list to show networks, --create/--delete to manage[/]")


@app.command
def fleet(
    name: str | None = None,
    *,
    create: bool = False,
    list: bool = False,
    delete: bool = False,
    agents: list[str] | None = None,
    network: str | None = None,
) -> None:
    """Manage fleets of agents for multi-agent coordination.

    A fleet is a group of agents that share a network for communication.

    Args:
        name: Fleet name.
        create: Create a new fleet.
        list: List all fleets.
        delete: Delete a fleet (stops and removes agents).
        agents: Agent names to include in fleet (for create).
        network: Existing network to use (creates one if not specified).
    """
    from pi_docker_agent.types import AgentConfig
    mgr = _get_docker_manager()

    if list:
        # List fleets by grouping agents by network
        networks = mgr.list_networks()
        if not networks:
            console.print("[dim]No fleets found[/]")
            console.print("[dim]Create one with: pda fleet <name> --create --agents agent1 agent2[/]")
            return

        table = Table(title="Fleets (Networks)")
        table.add_column("Network", style="cyan")
        table.add_column("Agents")
        table.add_column("Status")

        for net in networks:
            agent_names = [c["name"] for c in net["containers"]]
            agents_str = ", ".join(agent_names) or "-"
            status = f"{len(agent_names)} agent(s)"
            table.add_row(net["name"], agents_str, status)

        console.print(table)
        return

    if create:
        if not name:
            console.print("[red]Error:[/] Fleet name required for creation")
            sys.exit(1)

        if not agents:
            console.print("[red]Error:[/] At least one agent required (--agents)")
            sys.exit(1)

        # Create or use existing network
        net_name = network or f"fleet-{name}"
        existing_net = mgr.get_network(net_name)
        if not existing_net:
            mgr.create_network(net_name)
            console.print(f"[green]✓[/] Created network '{net_name}'")
        else:
            console.print(f"[dim]Using existing network '{net_name}'[/]")

        # Spawn agents on the network
        spawned = []
        for agent_name in agents:
            agent = mgr.get_agent(agent_name)
            if agent:
                console.print(f"[yellow]Agent '{agent_name}' already exists, skipping[/]")
                continue

            config = AgentConfig(
                name=agent_name,
                workspace_path=Path.cwd() / "workspaces" / agent_name,
                network=net_name,
            )
            try:
                info = mgr.spawn_agent(config)
                spawned.append(agent_name)
                console.print(f"[green]✓[/] Spawned '{agent_name}' ({info.container_id})")
            except Exception as e:
                console.print(f"[red]Error spawning '{agent_name}':[/] {e}")

        console.print()
        console.print(f"[green]✓[/] Fleet '{name}' created with {len(spawned)} agent(s)")
        console.print(f"[dim]Network: {net_name}[/]")
        console.print(f"[dim]Agents can communicate via container names: pda-{', pda-'.join(spawned)}[/]")
        return

    if delete:
        if not name:
            console.print("[red]Error:[/] Fleet name required for deletion")
            sys.exit(1)

        # Try to find and delete the network
        net_name = f"fleet-{name}"
        net = mgr.get_network(name) or mgr.get_network(net_name)
        if not net:
            console.print(f"[red]Error:[/] Fleet '{name}' not found")
            sys.exit(1)

        # Optionally stop/remove agents
        for c in net["containers"]:
            agent_name = c["name"]
            console.print(f"[dim]Stopping agent '{agent_name}'...[/]")
            mgr.stop_agent(agent_name)
            mgr.remove_agent(agent_name, force=True)

        mgr.remove_network(net["name"])
        console.print(f"[green]✓[/] Deleted fleet '{name}'")
        return

    # Show fleet details
    if name:
        net_name = f"fleet-{name}"
        net = mgr.get_network(name) or mgr.get_network(net_name)
        if not net:
            console.print(f"[red]Error:[/] Fleet '{name}' not found")
            sys.exit(1)

        console.print(f"[cyan]Fleet:[/] {name}")
        console.print(f"[cyan]Network:[/] {net['name']} ({net['id']})")
        if net["containers"]:
            console.print("[cyan]Agents:[/]")
            for c in net["containers"]:
                console.print(f"  - {c['name']} ({c['ip']})")
        else:
            console.print("[cyan]Agents:[/] none")
    else:
        console.print("[dim]Use --list to show fleets, --create/--delete to manage[/]")


if __name__ == "__main__":
    app()
