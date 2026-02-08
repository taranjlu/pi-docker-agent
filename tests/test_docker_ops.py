"""Tests for pi_docker_agent.docker_ops module."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from docker.errors import APIError, ImageNotFound, NotFound

from pi_docker_agent.docker_ops import DockerManager
from pi_docker_agent.types import AgentConfig, AgentStatus


@pytest.fixture
def manager(mock_docker_client):
    """Create a DockerManager with mocked client."""
    with patch("docker.from_env", return_value=mock_docker_client):
        return DockerManager()


class TestDockerManagerInit:
    """Test DockerManager initialization."""

    def test_init_creates_client(self, mock_docker_client):
        """Should create Docker client from environment."""
        with patch("docker.from_env", return_value=mock_docker_client):
            mgr = DockerManager()
            assert mgr.client is mock_docker_client

    def test_class_attributes(self):
        """Should have expected class attributes."""
        assert DockerManager.IMAGE_NAME == "pi-agent-base"
        assert DockerManager.LABEL_PREFIX == "io.github.pi-docker-agent"
        assert DockerManager.LABEL_MANAGED == "io.github.pi-docker-agent.managed"


class TestMakeContainerName:
    """Test _make_container_name method."""

    def test_simple_name(self, manager):
        """Should prefix simple names."""
        assert manager._make_container_name("test") == "pda-test"

    def test_name_with_hyphens(self, manager):
        """Should preserve hyphens in names."""
        assert manager._make_container_name("my-test-agent") == "pda-my-test-agent"

    def test_name_with_underscores(self, manager):
        """Should preserve underscores in names."""
        assert manager._make_container_name("test_agent") == "pda-test_agent"


class TestContainerToInfo:
    """Test _container_to_info method."""

    def test_running_container(self, manager, mock_container):
        """Should convert running container to AgentInfo."""
        info = manager._container_to_info(mock_container)

        assert info.name == "test-agent"
        assert info.container_id == "abc123def456"
        assert info.status == AgentStatus.RUNNING
        assert info.workspace_path == Path("/tmp/workspaces/test-agent")
        assert info.model == "openrouter/free"
        assert info.ip_address == "172.17.0.2"

    def test_stopped_container(self, manager, mock_stopped_container):
        """Should convert stopped container to AgentInfo."""
        info = manager._container_to_info(mock_stopped_container)

        assert info.name == "stopped-agent"
        assert info.status == AgentStatus.STOPPED
        assert info.ip_address is None

    def test_paused_container(self, manager):
        """Should handle paused containers."""
        container = MagicMock()
        container.short_id = "paused123"
        container.name = "pda-paused-agent"
        container.status = "paused"
        container.labels = {
            "io.github.pi-docker-agent.managed": "true",
            "io.github.pi-docker-agent.name": "paused-agent",
            "io.github.pi-docker-agent.model": "test-model",
            "io.github.pi-docker-agent.workspace": "/tmp/paused",
        }
        container.attrs = {
            "Created": "2026-02-07T12:00:00.000000000Z",
            "NetworkSettings": {"IPAddress": ""},
        }

        info = manager._container_to_info(container)
        assert info.status == AgentStatus.PAUSED

    def test_container_without_labels(self, manager):
        """Should handle containers without labels."""
        container = MagicMock()
        container.short_id = "nolabel123"
        container.name = "pda-no-labels"
        container.status = "running"
        container.labels = None
        container.attrs = {
            "Created": "2026-02-07T12:00:00.000000000Z",
            "NetworkSettings": {"IPAddress": "172.17.0.10"},
        }

        info = manager._container_to_info(container)
        assert info.name == "no-labels"  # Falls back to container name
        assert info.model == "unknown"
        assert info.workspace_path == Path("/unknown")

    def test_timestamp_normalization(self, manager, mock_container):
        """Should normalize Docker timestamp format."""
        info = manager._container_to_info(mock_container)
        # Docker returns with nanoseconds, we strip to seconds
        assert info.created_at == "2026-02-07T12:00:00Z"


class TestSpawnAgent:
    """Test spawn_agent method."""

    def test_spawn_new_agent(self, manager, mock_docker_client, mock_container, temp_workspace):
        """Should spawn a new agent container."""
        # Setup mocks
        mock_docker_client.containers.get.side_effect = NotFound("Not found")
        mock_docker_client.images.get.return_value = MagicMock()
        mock_docker_client.containers.create.return_value = mock_container
        mock_container.start = MagicMock()
        mock_container.reload = MagicMock()

        config = AgentConfig(
            name="test-agent",
            workspace_path=temp_workspace,
        )

        info = manager.spawn_agent(config)

        assert info.name == "test-agent"
        mock_docker_client.containers.create.assert_called_once()
        mock_container.start.assert_called_once()

    def test_spawn_already_exists(self, manager, mock_docker_client, mock_container, temp_workspace):
        """Should raise error if agent already exists."""
        mock_docker_client.containers.get.return_value = mock_container

        config = AgentConfig(
            name="test-agent",
            workspace_path=temp_workspace,
        )

        with pytest.raises(ValueError, match="already exists"):
            manager.spawn_agent(config)

    def test_spawn_image_not_found(self, manager, mock_docker_client, temp_workspace):
        """Should raise error if image not found."""
        mock_docker_client.containers.get.side_effect = NotFound("Not found")
        mock_docker_client.images.get.side_effect = ImageNotFound("Not found")

        config = AgentConfig(
            name="test-agent",
            workspace_path=temp_workspace,
            image="nonexistent:latest",
        )

        with pytest.raises(RuntimeError, match="Image.*not found"):
            manager.spawn_agent(config)

    def test_spawn_with_custom_network(self, manager, mock_docker_client, mock_container, temp_workspace):
        """Should spawn agent with custom network."""
        mock_docker_client.containers.get.side_effect = NotFound("Not found")
        mock_docker_client.images.get.return_value = MagicMock()
        mock_docker_client.containers.create.return_value = mock_container
        mock_container.start = MagicMock()
        mock_container.reload = MagicMock()

        config = AgentConfig(
            name="networked-agent",
            workspace_path=temp_workspace,
            network="custom-network",
        )

        info = manager.spawn_agent(config)

        # Verify network was passed to create
        call_kwargs = mock_docker_client.containers.create.call_args[1]
        assert call_kwargs["network"] == "custom-network"

    def test_spawn_creates_workspace(self, manager, mock_docker_client, mock_container, tmp_path):
        """Should create workspace directory if it doesn't exist."""
        mock_docker_client.containers.get.side_effect = NotFound("Not found")
        mock_docker_client.images.get.return_value = MagicMock()
        mock_docker_client.containers.create.return_value = mock_container
        mock_container.start = MagicMock()
        mock_container.reload = MagicMock()

        workspace = tmp_path / "new_workspace"
        assert not workspace.exists()

        config = AgentConfig(
            name="test-agent",
            workspace_path=workspace,
        )

        manager.spawn_agent(config)
        assert workspace.exists()


class TestListAgents:
    """Test list_agents method."""

    def test_list_empty(self, manager, mock_docker_client):
        """Should return empty list when no agents."""
        mock_docker_client.containers.list.return_value = []
        agents = manager.list_agents()
        assert agents == []

    def test_list_multiple_agents(self, manager, mock_docker_client, mock_container, mock_stopped_container):
        """Should list all managed agents."""
        mock_docker_client.containers.list.return_value = [mock_container, mock_stopped_container]

        agents = manager.list_agents()

        assert len(agents) == 2
        assert agents[0].name == "test-agent"
        assert agents[1].name == "stopped-agent"

    def test_list_filters_by_label(self, manager, mock_docker_client):
        """Should filter containers by managed label."""
        mock_docker_client.containers.list.return_value = []

        manager.list_agents()

        call_args = mock_docker_client.containers.list.call_args
        assert call_args[1]["filters"]["label"] == "io.github.pi-docker-agent.managed=true"
        assert call_args[1]["all"] is True


class TestGetAgent:
    """Test get_agent method."""

    def test_get_existing_agent(self, manager, mock_docker_client, mock_container):
        """Should return agent info for existing agent."""
        mock_docker_client.containers.get.return_value = mock_container

        info = manager.get_agent("test-agent")

        assert info is not None
        assert info.name == "test-agent"

    def test_get_nonexistent_agent(self, manager, mock_docker_client):
        """Should return None for non-existent agent."""
        mock_docker_client.containers.get.side_effect = NotFound("Not found")

        info = manager.get_agent("nonexistent")

        assert info is None

    def test_get_uses_prefixed_name(self, manager, mock_docker_client, mock_container):
        """Should look up container with pda- prefix."""
        mock_docker_client.containers.get.return_value = mock_container

        manager.get_agent("test-agent")

        mock_docker_client.containers.get.assert_called_with("pda-test-agent")


class TestStopAgent:
    """Test stop_agent method."""

    def test_stop_running_agent(self, manager, mock_docker_client, mock_container):
        """Should stop a running agent."""
        mock_docker_client.containers.get.return_value = mock_container
        mock_container.stop = MagicMock()

        result = manager.stop_agent("test-agent")

        assert result is True
        mock_container.stop.assert_called_once()

    def test_stop_nonexistent_agent(self, manager, mock_docker_client):
        """Should return False for non-existent agent."""
        mock_docker_client.containers.get.side_effect = NotFound("Not found")

        result = manager.stop_agent("nonexistent")

        assert result is False


class TestStartAgent:
    """Test start_agent method."""

    def test_start_stopped_agent(self, manager, mock_docker_client, mock_stopped_container):
        """Should start a stopped agent."""
        mock_docker_client.containers.get.return_value = mock_stopped_container
        mock_stopped_container.start = MagicMock()

        result = manager.start_agent("stopped-agent")

        assert result is True
        mock_stopped_container.start.assert_called_once()

    def test_start_nonexistent_agent(self, manager, mock_docker_client):
        """Should return False for non-existent agent."""
        mock_docker_client.containers.get.side_effect = NotFound("Not found")

        result = manager.start_agent("nonexistent")

        assert result is False


class TestRemoveAgent:
    """Test remove_agent method."""

    def test_remove_stopped_agent(self, manager, mock_docker_client, mock_stopped_container):
        """Should remove a stopped agent."""
        mock_docker_client.containers.get.return_value = mock_stopped_container
        mock_stopped_container.remove = MagicMock()

        result = manager.remove_agent("stopped-agent")

        assert result is True
        mock_stopped_container.remove.assert_called_with(force=False)

    def test_remove_running_agent_force(self, manager, mock_docker_client, mock_container):
        """Should force remove a running agent."""
        mock_docker_client.containers.get.return_value = mock_container
        mock_container.remove = MagicMock()

        result = manager.remove_agent("test-agent", force=True)

        assert result is True
        mock_container.remove.assert_called_with(force=True)

    def test_remove_nonexistent_agent(self, manager, mock_docker_client):
        """Should return False for non-existent agent."""
        mock_docker_client.containers.get.side_effect = NotFound("Not found")

        result = manager.remove_agent("nonexistent")

        assert result is False


class TestGetAgentLogs:
    """Test get_agent_logs method."""

    def test_get_logs(self, manager, mock_docker_client, mock_container):
        """Should get logs from agent."""
        mock_docker_client.containers.get.return_value = mock_container
        mock_container.logs.return_value = b"Log line 1\nLog line 2\n"

        logs = manager.get_agent_logs("test-agent")

        assert logs == "Log line 1\nLog line 2\n"
        mock_container.logs.assert_called_with(follow=False, tail=100)

    def test_get_logs_with_options(self, manager, mock_docker_client, mock_container):
        """Should pass log options to Docker."""
        mock_docker_client.containers.get.return_value = mock_container
        mock_container.logs.return_value = b""

        manager.get_agent_logs("test-agent", follow=True, tail=50)

        mock_container.logs.assert_called_with(follow=True, tail=50)

    def test_get_logs_nonexistent_agent(self, manager, mock_docker_client):
        """Should raise ValueError for non-existent agent."""
        mock_docker_client.containers.get.side_effect = NotFound("Not found")

        with pytest.raises(ValueError, match="not found"):
            manager.get_agent_logs("nonexistent")


class TestExecInAgent:
    """Test exec_in_agent method."""

    def test_exec_interactive(self, manager, mock_docker_client, mock_container):
        """Should execute command with interactive TTY."""
        mock_docker_client.containers.get.return_value = mock_container

        with patch("shutil.which", return_value="/usr/bin/docker"):
            with patch("subprocess.run") as mock_run:
                mock_run.return_value = MagicMock(returncode=0)

                result = manager.exec_in_agent("test-agent", ["/bin/bash"])

                assert result == 0
                call_args = mock_run.call_args[0][0]
                assert "-it" in call_args

    def test_exec_non_interactive(self, manager, mock_docker_client, mock_container):
        """Should execute command without TTY."""
        mock_docker_client.containers.get.return_value = mock_container

        with patch("shutil.which", return_value="/usr/bin/docker"):
            with patch("subprocess.run") as mock_run:
                mock_run.return_value = MagicMock(returncode=0)

                manager.exec_in_agent("test-agent", ["echo", "hello"], interactive=False)

                call_args = mock_run.call_args[0][0]
                assert "-it" not in call_args

    def test_exec_docker_not_found(self, manager):
        """Should raise error if docker CLI not found."""
        with patch("shutil.which", return_value=None):
            with pytest.raises(RuntimeError, match="docker CLI not found"):
                manager.exec_in_agent("test-agent", ["ls"])


class TestNetworkOperations:
    """Test network-related methods."""

    def test_create_network(self, manager, mock_docker_client, mock_network):
        """Should create a new network."""
        mock_docker_client.networks.create.return_value = mock_network

        net_id = manager.create_network("test-network")

        assert net_id == "net123abc"
        mock_docker_client.networks.create.assert_called_once()

    def test_create_network_already_exists(self, manager, mock_docker_client, mock_network):
        """Should return existing network ID if network exists."""
        error = APIError("network already exists")
        mock_docker_client.networks.create.side_effect = error
        mock_docker_client.networks.get.return_value = mock_network

        net_id = manager.create_network("existing-network")

        assert net_id == "net123abc"

    def test_list_networks_empty(self, manager, mock_docker_client):
        """Should return empty list when no networks."""
        mock_docker_client.networks.list.return_value = []

        networks = manager.list_networks()

        assert networks == []

    def test_list_networks(self, manager, mock_docker_client, mock_network, mock_network_with_containers):
        """Should list all managed networks."""
        mock_network.reload = MagicMock()
        mock_network_with_containers.reload = MagicMock()
        mock_docker_client.networks.list.return_value = [mock_network, mock_network_with_containers]

        networks = manager.list_networks()

        assert len(networks) == 2
        assert networks[0]["name"] == "test-network"
        assert networks[1]["name"] == "fleet-test-fleet"
        assert len(networks[1]["containers"]) == 2

    def test_get_network(self, manager, mock_docker_client, mock_network):
        """Should get network by name."""
        mock_network.reload = MagicMock()
        mock_docker_client.networks.get.return_value = mock_network

        net = manager.get_network("test-network")

        assert net is not None
        assert net["name"] == "test-network"

    def test_get_network_not_found(self, manager, mock_docker_client):
        """Should return None for non-existent network."""
        mock_docker_client.networks.get.side_effect = NotFound("Not found")

        net = manager.get_network("nonexistent")

        assert net is None

    def test_remove_network(self, manager, mock_docker_client, mock_network):
        """Should remove a network."""
        mock_docker_client.networks.get.return_value = mock_network
        mock_network.remove = MagicMock()

        result = manager.remove_network("test-network")

        assert result is True
        mock_network.remove.assert_called_once()

    def test_remove_network_not_found(self, manager, mock_docker_client):
        """Should return False for non-existent network."""
        mock_docker_client.networks.get.side_effect = NotFound("Not found")

        result = manager.remove_network("nonexistent")

        assert result is False


class TestPruneAgents:
    """Test prune_agents method."""

    def test_prune_no_stopped_agents(self, manager, mock_docker_client, mock_container):
        """Should return empty lists when no stopped agents."""
        mock_container.status = "running"
        mock_docker_client.containers.list.return_value = [mock_container]

        removed_agents, removed_workspaces = manager.prune_agents()

        assert removed_agents == []
        assert removed_workspaces == []

    def test_prune_stopped_agents(self, manager, mock_docker_client, mock_stopped_container):
        """Should remove stopped agents."""
        mock_docker_client.containers.list.return_value = [mock_stopped_container]
        mock_docker_client.containers.get.return_value = mock_stopped_container
        mock_stopped_container.remove = MagicMock()

        removed_agents, removed_workspaces = manager.prune_agents()

        assert "stopped-agent" in removed_agents
        mock_stopped_container.remove.assert_called_once()

    def test_prune_with_workspaces(self, manager, mock_docker_client, mock_stopped_container, tmp_path):
        """Should remove workspace directories when requested."""
        workspace = tmp_path / "workspaces" / "stopped-agent"
        workspace.mkdir(parents=True)

        mock_stopped_container.labels["io.github.pi-docker-agent.workspace"] = str(workspace)
        mock_docker_client.containers.list.return_value = [mock_stopped_container]
        mock_docker_client.containers.get.return_value = mock_stopped_container
        mock_stopped_container.remove = MagicMock()

        removed_agents, removed_workspaces = manager.prune_agents(remove_workspaces=True)

        assert workspace in [Path(p) for p in removed_workspaces]
        assert not workspace.exists()
