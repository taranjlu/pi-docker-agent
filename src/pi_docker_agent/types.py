"""Types and data structures for pi-docker-agent."""

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class AgentStatus(str, Enum):
    """Status of an agent container."""

    RUNNING = "running"
    STOPPED = "stopped"
    PAUSED = "paused"
    ERROR = "error"


@dataclass
class AgentConfig:
    """Configuration for an agent container."""

    name: str
    workspace_path: Path
    model: str = "openrouter/free"
    image: str = "pi-agent-base"

    # Optional configuration
    env_vars: dict[str, str] = field(default_factory=dict)
    mount_config: bool = True
    network: str | None = None


@dataclass
class AgentInfo:
    """Runtime information about an agent container."""

    name: str
    container_id: str
    status: AgentStatus
    workspace_path: Path
    model: str
    created_at: str
    ip_address: str | None = None
    ports: dict[int, int] = field(default_factory=dict)


@dataclass
class FleetConfig:
    """Configuration for a fleet of agents."""

    name: str
    agents: list[AgentConfig]
    shared_volume: Path | None = None
    network_name: str | None = None
