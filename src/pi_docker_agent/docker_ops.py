"""Docker operations for pi-docker-agent."""

import shutil
import subprocess
from pathlib import Path

import docker
from docker.errors import APIError, ImageNotFound, NotFound
from docker.models.containers import Container

from pi_docker_agent.types import AgentConfig, AgentInfo, AgentStatus


class DockerManager:
    """Manages Docker operations for agent containers."""

    IMAGE_NAME = "pi-agent-base"
    LABEL_PREFIX = "io.github.pi-docker-agent"
    LABEL_MANAGED = f"{LABEL_PREFIX}.managed"
    LABEL_NAME = f"{LABEL_PREFIX}.name"
    LABEL_MODEL = f"{LABEL_PREFIX}.model"
    LABEL_WORKSPACE = f"{LABEL_PREFIX}.workspace"

    def __init__(self) -> None:
        """Initialize the Docker manager."""
        self.client = docker.from_env()

    def _make_container_name(self, name: str) -> str:
        """Generate container name from agent name."""
        return f"pda-{name}"

    def _container_to_info(self, container: Container) -> AgentInfo:
        """Convert a Docker container to AgentInfo."""
        labels = container.labels or {}
        status = AgentStatus.STOPPED
        if container.status == "running":
            status = AgentStatus.RUNNING
        elif container.status == "paused":
            status = AgentStatus.PAUSED

        # Get IP address if running
        ip_address = None
        if container.status == "running":
            try:
                ip_address = container.attrs["NetworkSettings"]["IPAddress"]
            except (KeyError, TypeError):
                pass

        # Get created timestamp
        created_str = container.attrs.get("Created", "")
        if created_str:
            # Docker returns ISO format with nanoseconds, strip them
            created_str = created_str.split(".")[0] + "Z"

        return AgentInfo(
            name=labels.get(self.LABEL_NAME, container.name.removeprefix("pda-")),
            container_id=container.short_id,
            status=status,
            workspace_path=Path(labels.get(self.LABEL_WORKSPACE, "/unknown")),
            model=labels.get(self.LABEL_MODEL, "unknown"),
            created_at=created_str,
            ip_address=ip_address,
        )

    def spawn_agent(self, config: AgentConfig) -> AgentInfo:
        """Spawn a new agent container.

        Args:
            config: Agent configuration.

        Returns:
            Agent runtime information.
        """
        container_name = self._make_container_name(config.name)

        # Check if container already exists
        try:
            existing = self.client.containers.get(container_name)
            raise ValueError(f"Agent '{config.name}' already exists (container: {existing.short_id})")
        except NotFound:
            pass

        # Ensure image exists
        try:
            self.client.images.get(config.image)
        except ImageNotFound:
            raise RuntimeError(
                f"Image '{config.image}' not found. Build it with: docker build -t {config.image} ."
            )

        # Ensure workspace directory exists
        config.workspace_path.mkdir(parents=True, exist_ok=True)

        # Build volume mounts
        volumes = {
            str(config.workspace_path.resolve()): {
                "bind": "/home/pi/workspace",
                "mode": "rw",
            },
        }

        # Mount config if requested
        if config.mount_config:
            # Look for config in standard location relative to repo root
            repo_root = Path(__file__).parent.parent.parent.parent
            config_path = repo_root / "config" / "pi" / "agent"
            if config_path.exists():
                volumes[str(config_path)] = {
                    "bind": "/home/pi/.config/pi/agent",
                    "mode": "rw",
                }

        # Build labels
        labels = {
            self.LABEL_MANAGED: "true",
            self.LABEL_NAME: config.name,
            self.LABEL_MODEL: config.model,
            self.LABEL_WORKSPACE: str(config.workspace_path),
        }

        # Build environment variables
        environment = [
            "TZ=America/Los_Angeles",
            f"PI_MODEL={config.model}",
            *([f"{k}={v}" for k, v in config.env_vars.items()]),
        ]

        # Create and start container
        container = self.client.containers.create(
            image=config.image,
            name=container_name,
            labels=labels,
            environment=environment,
            working_dir="/home/pi",
            stdin_open=True,
            tty=True,
            volumes=volumes,
            privileged=True,  # Required for nix, fuse, etc.
            devices=["/dev/fuse"],
            cap_add=["SYS_ADMIN"],
            security_opt=["apparmor:unconfined"],
            entrypoint="/usr/local/bin/entrypoint.sh",
            command="/bin/bash",
            network=config.network,
        )

        container.start()
        container.reload()  # Refresh status after start

        return self._container_to_info(container)

    def list_agents(self) -> list[AgentInfo]:
        """List all agent containers.

        Returns:
            List of agent information.
        """
        containers = self.client.containers.list(
            all=True,
            filters={"label": f"{self.LABEL_MANAGED}=true"},
        )
        return [self._container_to_info(c) for c in containers]

    def get_agent(self, name: str) -> AgentInfo | None:
        """Get information about a specific agent.

        Args:
            name: Agent name.

        Returns:
            Agent information or None if not found.
        """
        try:
            container = self.client.containers.get(self._make_container_name(name))
            return self._container_to_info(container)
        except NotFound:
            return None

    def stop_agent(self, name: str) -> bool:
        """Stop an agent container.

        Args:
            name: Agent name.

        Returns:
            True if stopped successfully.
        """
        try:
            container = self.client.containers.get(self._make_container_name(name))
            container.stop()
            return True
        except NotFound:
            return False

    def start_agent(self, name: str) -> bool:
        """Start a stopped agent container.

        Args:
            name: Agent name.

        Returns:
            True if started successfully.
        """
        try:
            container = self.client.containers.get(self._make_container_name(name))
            container.start()
            return True
        except NotFound:
            return False

    def remove_agent(self, name: str, *, force: bool = False) -> bool:
        """Remove an agent container.

        Args:
            name: Agent name.
            force: Force removal even if running.

        Returns:
            True if removed successfully.
        """
        try:
            container = self.client.containers.get(self._make_container_name(name))
            container.remove(force=force)
            return True
        except NotFound:
            return False

    def get_agent_logs(self, name: str, *, follow: bool = False, tail: int = 100) -> str:
        """Get logs from an agent container.

        Args:
            name: Agent name.
            follow: Follow log output.
            tail: Number of lines to show from end.

        Returns:
            Container logs.
        """
        try:
            container = self.client.containers.get(self._make_container_name(name))
            return container.logs(follow=follow, tail=tail).decode("utf-8")
        except NotFound:
            raise ValueError(f"Agent '{name}' not found")

    def exec_in_agent(self, name: str, command: list[str], *, interactive: bool = True) -> int:
        """Execute a command in an agent container.

        Args:
            name: Agent name.
            command: Command to execute.
            interactive: Use interactive TTY mode (-it flag).

        Returns:
            Exit code of the command.
        """
        container_name = self._make_container_name(name)

        # Use subprocess to properly handle interactive TTY
        docker_path = shutil.which("docker")
        if not docker_path:
            raise RuntimeError("docker CLI not found in PATH")

        if interactive:
            cmd = [docker_path, "exec", "-it", container_name, *command]
        else:
            cmd = [docker_path, "exec", container_name, *command]

        try:
            result = subprocess.run(cmd)
            return result.returncode
        except subprocess.SubprocessError as e:
            raise RuntimeError(f"Failed to exec in container: {e}")

    def create_network(self, name: str) -> str:
        """Create a Docker network for agent communication.

        Args:
            name: Network name.

        Returns:
            Network ID.
        """
        try:
            network = self.client.networks.create(
                name,
                driver="bridge",
                labels={f"{self.LABEL_PREFIX}.network": "true"},
            )
            return network.short_id
        except APIError as e:
            if "already exists" in str(e):
                existing = self.client.networks.get(name)
                return existing.short_id
            raise

    def prune_agents(self, *, remove_workspaces: bool = False) -> tuple[list[str], list[str]]:
        """Remove all stopped agents.

        Args:
            remove_workspaces: Also delete workspace directories.

        Returns:
            Tuple of (removed_agents, removed_workspaces).
        """
        removed_agents: list[str] = []
        removed_workspaces: list[str] = []

        for agent in self.list_agents():
            if agent.status == AgentStatus.STOPPED:
                # Get workspace path before removing
                workspace = agent.workspace_path

                if self.remove_agent(agent.name):
                    removed_agents.append(agent.name)

                    if remove_workspaces and workspace.exists():
                        import shutil as shutil_module
                        shutil_module.rmtree(workspace)
                        removed_workspaces.append(str(workspace))

        return removed_agents, removed_workspaces

    def list_networks(self) -> list[dict]:
        """List all pda-managed networks.

        Returns:
            List of network info dicts.
        """
        networks = self.client.networks.list(
            filters={"label": f"{self.LABEL_PREFIX}.network=true"}
        )
        result = []
        for net in networks:
            # Reload to get full attrs including containers
            net.reload()
            # Get connected containers
            containers = []
            for container_id, container_info in net.attrs.get("Containers", {}).items():
                containers.append({
                    "id": container_id[:12],
                    "name": container_info["Name"].removeprefix("pda-"),
                    "ip": container_info.get("IPv4Address", "").split("/")[0],
                })
            result.append({
                "id": net.short_id,
                "name": net.name,
                "driver": net.attrs.get("Driver", "bridge"),
                "containers": containers,
            })
        return result

    def get_network(self, name: str) -> dict | None:
        """Get information about a specific network.

        Args:
            name: Network name.

        Returns:
            Network info or None if not found.
        """
        try:
            net = self.client.networks.get(name)
            net.reload()  # Get full attrs including containers
            containers = []
            for container_id, container_info in net.attrs.get("Containers", {}).items():
                containers.append({
                    "id": container_id[:12],
                    "name": container_info["Name"].removeprefix("pda-"),
                    "ip": container_info.get("IPv4Address", "").split("/")[0],
                })
            return {
                "id": net.short_id,
                "name": net.name,
                "driver": net.attrs.get("Driver", "bridge"),
                "containers": containers,
            }
        except NotFound:
            return None

    def remove_network(self, name: str) -> bool:
        """Remove a Docker network.

        Args:
            name: Network name.

        Returns:
            True if removed successfully.
        """
        try:
            net = self.client.networks.get(name)
            net.remove()
            return True
        except NotFound:
            return False
