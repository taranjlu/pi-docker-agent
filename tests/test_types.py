"""Tests for pi_docker_agent.types module."""

from __future__ import annotations

from pathlib import Path

import pytest

from pi_docker_agent.types import AgentConfig, AgentInfo, AgentStatus, FleetConfig


class TestAgentStatus:
    """Test AgentStatus enum."""

    def test_status_values(self):
        """Should have expected status values."""
        assert AgentStatus.RUNNING.value == "running"
        assert AgentStatus.STOPPED.value == "stopped"
        assert AgentStatus.PAUSED.value == "paused"
        assert AgentStatus.ERROR.value == "error"

    def test_status_is_string_enum(self):
        """Should be a string enum."""
        assert isinstance(AgentStatus.RUNNING, str)
        assert AgentStatus.RUNNING == "running"


class TestAgentConfig:
    """Test AgentConfig dataclass."""

    def test_minimal_config(self):
        """Should create config with minimal required fields."""
        config = AgentConfig(
            name="test-agent",
            workspace_path=Path("/tmp/test"),
        )

        assert config.name == "test-agent"
        assert config.workspace_path == Path("/tmp/test")
        assert config.model == "openrouter/free"
        assert config.image == "pi-agent-base"
        assert config.env_vars == {}
        assert config.mount_config is True
        assert config.network is None

    def test_full_config(self):
        """Should create config with all fields."""
        config = AgentConfig(
            name="custom-agent",
            workspace_path=Path("/custom/workspace"),
            model="claude-3",
            image="custom-image:latest",
            env_vars={"API_KEY": "secret", "DEBUG": "true"},
            mount_config=False,
            network="custom-network",
        )

        assert config.name == "custom-agent"
        assert config.workspace_path == Path("/custom/workspace")
        assert config.model == "claude-3"
        assert config.image == "custom-image:latest"
        assert config.env_vars == {"API_KEY": "secret", "DEBUG": "true"}
        assert config.mount_config is False
        assert config.network == "custom-network"

    def test_config_equality(self):
        """Should compare configs by value."""
        config1 = AgentConfig(
            name="test",
            workspace_path=Path("/tmp"),
        )
        config2 = AgentConfig(
            name="test",
            workspace_path=Path("/tmp"),
        )
        config3 = AgentConfig(
            name="different",
            workspace_path=Path("/tmp"),
        )

        assert config1 == config2
        assert config1 != config3


class TestAgentInfo:
    """Test AgentInfo dataclass."""

    def test_minimal_info(self):
        """Should create info with minimal required fields."""
        info = AgentInfo(
            name="test-agent",
            container_id="abc123",
            status=AgentStatus.RUNNING,
            workspace_path=Path("/tmp/test"),
            model="openrouter/free",
            created_at="2026-02-07T12:00:00Z",
        )

        assert info.name == "test-agent"
        assert info.container_id == "abc123"
        assert info.status == AgentStatus.RUNNING
        assert info.workspace_path == Path("/tmp/test")
        assert info.model == "openrouter/free"
        assert info.created_at == "2026-02-07T12:00:00Z"
        assert info.ip_address is None
        assert info.ports == {}

    def test_full_info(self):
        """Should create info with all fields."""
        info = AgentInfo(
            name="full-agent",
            container_id="xyz789",
            status=AgentStatus.RUNNING,
            workspace_path=Path("/full/workspace"),
            model="claude-3",
            created_at="2026-02-07T13:00:00Z",
            ip_address="172.17.0.5",
            ports={8080: 8080, 3000: 3000},
        )

        assert info.name == "full-agent"
        assert info.ip_address == "172.17.0.5"
        assert info.ports == {8080: 8080, 3000: 3000}

    def test_different_statuses(self):
        """Should support all status values."""
        for status in AgentStatus:
            info = AgentInfo(
                name=f"agent-{status.value}",
                container_id="test",
                status=status,
                workspace_path=Path("/tmp"),
                model="test",
                created_at="2026-02-07T12:00:00Z",
            )
            assert info.status == status


class TestFleetConfig:
    """Test FleetConfig dataclass."""

    def test_minimal_fleet_config(self):
        """Should create fleet config with minimal fields."""
        config = FleetConfig(
            name="test-fleet",
            agents=[],
        )

        assert config.name == "test-fleet"
        assert config.agents == []
        assert config.shared_volume is None
        assert config.network_name is None

    def test_full_fleet_config(self):
        """Should create fleet config with all fields."""
        agent_config = AgentConfig(
            name="fleet-agent",
            workspace_path=Path("/tmp/fleet"),
        )
        fleet_config = FleetConfig(
            name="production-fleet",
            agents=[agent_config],
            shared_volume=Path("/shared"),
            network_name="fleet-network",
        )

        assert fleet_config.name == "production-fleet"
        assert len(fleet_config.agents) == 1
        assert fleet_config.agents[0].name == "fleet-agent"
        assert fleet_config.shared_volume == Path("/shared")
        assert fleet_config.network_name == "fleet-network"
