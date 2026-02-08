"""Pytest configuration and fixtures for pi-docker-agent tests."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def mock_docker_client():
    """Create a mock Docker client."""
    with patch("docker.from_env") as mock_from_env:
        client = MagicMock()
        mock_from_env.return_value = client
        yield client


@pytest.fixture
def mock_container():
    """Create a mock Docker container."""
    container = MagicMock()
    container.short_id = "abc123def456"
    container.name = "pda-test-agent"
    container.status = "running"
    container.labels = {
        "io.github.pi-docker-agent.managed": "true",
        "io.github.pi-docker-agent.name": "test-agent",
        "io.github.pi-docker-agent.model": "openrouter/free",
        "io.github.pi-docker-agent.workspace": "/tmp/workspaces/test-agent",
    }
    container.attrs = {
        "Created": "2026-02-07T12:00:00.123456789Z",
        "NetworkSettings": {
            "IPAddress": "172.17.0.2",
        },
    }
    return container


@pytest.fixture
def mock_stopped_container():
    """Create a mock stopped Docker container."""
    container = MagicMock()
    container.short_id = "xyz789abc012"
    container.name = "pda-stopped-agent"
    container.status = "exited"
    container.labels = {
        "io.github.pi-docker-agent.managed": "true",
        "io.github.pi-docker-agent.name": "stopped-agent",
        "io.github.pi-docker-agent.model": "openrouter/free",
        "io.github.pi-docker-agent.workspace": "/tmp/workspaces/stopped-agent",
    }
    container.attrs = {
        "Created": "2026-02-07T11:00:00.123456789Z",
        "NetworkSettings": {
            "IPAddress": "",
        },
    }
    return container


@pytest.fixture
def mock_network():
    """Create a mock Docker network."""
    network = MagicMock()
    network.short_id = "net123abc"
    network.name = "test-network"
    network.attrs = {
        "Driver": "bridge",
        "Containers": {},
    }
    return network


@pytest.fixture
def mock_network_with_containers():
    """Create a mock Docker network with connected containers."""
    network = MagicMock()
    network.short_id = "net456def"
    network.name = "fleet-test-fleet"
    network.attrs = {
        "Driver": "bridge",
        "Containers": {
            "container1abc123": {
                "Name": "pda-agent-a",
                "IPv4Address": "172.19.0.2/16",
            },
            "container2def456": {
                "Name": "pda-agent-b",
                "IPv4Address": "172.19.0.3/16",
            },
        },
    }
    return network


@pytest.fixture
def temp_workspace(tmp_path: Path) -> Path:
    """Create a temporary workspace directory."""
    workspace = tmp_path / "workspaces" / "test-agent"
    workspace.mkdir(parents=True, exist_ok=True)
    return workspace


@pytest.fixture
def temp_workspaces(tmp_path: Path) -> Path:
    """Create a temporary workspaces root directory."""
    workspaces = tmp_path / "workspaces"
    workspaces.mkdir(parents=True, exist_ok=True)
    return workspaces


@pytest.fixture
def test_app():
    """Create a callable to run CLI commands for testing."""
    from pi_docker_agent.cli import app

    def _run(*args, **kwargs):
        """Run CLI with given arguments.

        Args:
            *args: Command line arguments (strings)
        """
        return app(list(args))

    return _run
