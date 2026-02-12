"""Pytest configuration and fixtures for pda tests."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from pi_docker_agent.config import ConfigDB


@pytest.fixture
def temp_db_path() -> Path:
    """Create a temporary database path."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        path = Path(f.name)
    yield path
    # Cleanup
    if path.exists():
        path.unlink()


@pytest.fixture
def config_db(temp_db_path: Path) -> ConfigDB:
    """Create a ConfigDB instance with a temporary database."""
    db = ConfigDB(db_path=temp_db_path)
    yield db
    db.close()


@pytest.fixture
def mock_project_path(tmp_path: Path) -> Path:
    """Create a mock project directory with git and jj structure."""
    project_dir = tmp_path / "test_project"
    project_dir.mkdir()
    (project_dir / ".git").mkdir()
    (project_dir / ".jj").mkdir()
    return project_dir
