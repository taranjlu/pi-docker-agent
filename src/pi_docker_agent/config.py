"""Configuration management for pi-docker-agent."""

import json
from dataclasses import asdict
from pathlib import Path

from pi_docker_agent.types import AgentConfig, AgentInfo, FleetConfig


class ConfigManager:
    """Manages persistent configuration for pi-docker-agent."""

    DEFAULT_CONFIG_DIR = Path.home() / ".config" / "pi-docker-agent"
    SESSIONS_FILE = "sessions.json"
    FLEETS_FILE = "fleets.json"

    def __init__(self, config_dir: Path | None = None) -> None:
        """Initialize the config manager.

        Args:
            config_dir: Custom config directory (defaults to ~/.config/pi-docker-agent).
        """
        self.config_dir = config_dir or self.DEFAULT_CONFIG_DIR
        self.config_dir.mkdir(parents=True, exist_ok=True)

    @property
    def sessions_path(self) -> Path:
        """Path to the sessions file."""
        return self.config_dir / self.SESSIONS_FILE

    @property
    def fleets_path(self) -> Path:
        """Path to the fleets file."""
        return self.config_dir / self.FLEETS_FILE

    def save_session(self, info: AgentInfo) -> None:
        """Save agent session information.

        Args:
            info: Agent runtime information.
        """
        sessions = self.load_sessions()
        sessions[info.name] = asdict(info)
        self._write_json(self.sessions_path, sessions)

    def load_sessions(self) -> dict[str, dict]:
        """Load all saved sessions.

        Returns:
            Dictionary of session name to session data.
        """
        if not self.sessions_path.exists():
            return {}
        return self._read_json(self.sessions_path)

    def remove_session(self, name: str) -> bool:
        """Remove a saved session.

        Args:
            name: Session name.

        Returns:
            True if session was removed.
        """
        sessions = self.load_sessions()
        if name in sessions:
            del sessions[name]
            self._write_json(self.sessions_path, sessions)
            return True
        return False

    def save_fleet(self, fleet: FleetConfig) -> None:
        """Save fleet configuration.

        Args:
            fleet: Fleet configuration.
        """
        fleets = self.load_fleets()
        fleets[fleet.name] = asdict(fleet)
        self._write_json(self.fleets_path, fleets)

    def load_fleets(self) -> dict[str, dict]:
        """Load all saved fleets.

        Returns:
            Dictionary of fleet name to fleet data.
        """
        if not self.fleets_path.exists():
            return {}
        return self._read_json(self.fleets_path)

    def remove_fleet(self, name: str) -> bool:
        """Remove a saved fleet.

        Args:
            name: Fleet name.

        Returns:
            True if fleet was removed.
        """
        fleets = self.load_fleets()
        if name in fleets:
            del fleets[name]
            self._write_json(self.fleets_path, fleets)
            return True
        return False

    def _read_json(self, path: Path) -> dict:
        """Read JSON file."""
        try:
            return json.loads(path.read_text())
        except (json.JSONDecodeError, FileNotFoundError):
            return {}

    def _write_json(self, path: Path, data: dict) -> None:
        """Write JSON file."""
        path.write_text(json.dumps(data, indent=2, default=str))
