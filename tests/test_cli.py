"""Tests for pi_docker_agent.cli module."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Import after path setup
from pi_docker_agent.cli import (
    _check_command,
    _get_config_db,
    _path_is_mapped,
)
from pi_docker_agent.config import ConfigDB


class TestCheckCommand:
    """Tests for the _check_command helper function."""

    def test_check_existing_command(self) -> None:
        """Test checking a command that exists."""
        name, ok, details = _check_command("python", ["--version"])
        assert name == "python"
        assert ok is True
        assert "python" in details.lower() or "Python" in details

    def test_check_nonexistent_command(self) -> None:
        """Test checking a command that doesn't exist."""
        name, ok, details = _check_command("nonexistent_command_xyz")
        assert name == "nonexistent_command_xyz"
        assert ok is False
        assert "not found" in details.lower()

    def test_check_command_without_args(self) -> None:
        """Test checking a command without running it."""
        name, ok, details = _check_command("python")
        assert name == "python"
        assert ok is True
        assert "python" in details.lower() or Path(details).name == "python"


class TestPathIsMapped:
    """Tests for the _path_is_mapped helper function."""

    def test_path_is_mapped_exact(self) -> None:
        """Test exact path matching."""
        from dataclasses import dataclass
        from pi_docker_agent.config import PathMapping
        from datetime import datetime
        
        mapping = PathMapping(
            id=1,
            local_path=Path("/host/config"),
            container_path_raw="/home/pi/.config",
            container_path=Path("/home/pi/.config"),
            mode="rw",
            scope="global",
            project_path=None,
            created_at=datetime.now(),
        )
        
        assert _path_is_mapped([mapping], "/home/pi/.config") is True
        assert _path_is_mapped([mapping], "/home/pi/.config/") is True  # Trailing slash

    def test_path_is_mapped_parent_directory(self) -> None:
        """Test that parent directory mapping covers child paths."""
        from dataclasses import dataclass
        from pi_docker_agent.config import PathMapping
        from datetime import datetime
        
        mapping = PathMapping(
            id=1,
            local_path=Path("/host/config"),
            container_path_raw="/home/pi/.config",
            container_path=Path("/home/pi/.config"),
            mode="rw",
            scope="global",
            project_path=None,
            created_at=datetime.now(),
        )
        
        # Child path should be covered by parent mapping
        assert _path_is_mapped([mapping], "/home/pi/.config/pi/agent") is True
        assert _path_is_mapped([mapping], "/home/pi/.config/auth.json") is True

    def test_path_not_mapped(self) -> None:
        """Test that unmapped paths return False."""
        from pi_docker_agent.config import PathMapping
        from datetime import datetime
        
        mapping = PathMapping(
            id=1,
            local_path=Path("/host/config"),
            container_path_raw="/home/pi/.config",
            container_path=Path("/home/pi/.config"),
            mode="rw",
            scope="global",
            project_path=None,
            created_at=datetime.now(),
        )
        
        assert _path_is_mapped([mapping], "/other/path") is False
        assert _path_is_mapped([], "/any/path") is False


class TestDebugFlag:
    """Tests for --db-path debug flag functionality."""

    def test_debug_flag_sets_db_path(self, tmp_path: Path, monkeypatch) -> None:
        """Test that --db-path flag sets the database path."""
        import pi_docker_agent.cli as cli_module
        
        # Reset the debug path
        cli_module._reset_config_db()
        
        db_file = tmp_path / "debug.db"
        
        # Simulate passing --db-path
        original_argv = sys.argv
        try:
            sys.argv = ["pda", "--db-path", str(db_file), "doctor"]
            cli_module._parse_debug_flags()
            
            assert cli_module._DEBUG_DB_PATH == db_file
        finally:
            sys.argv = original_argv
            cli_module._reset_config_db()

    def test_env_var_sets_db_path(self, tmp_path: Path, monkeypatch) -> None:
        """Test that PDA_DB_PATH environment variable sets the database path."""
        import pi_docker_agent.cli as cli_module
        
        # Reset state
        cli_module._reset_config_db()
        monkeypatch.setenv("PDA_DB_PATH", str(tmp_path / "env.db"))
        
        db = None
        try:
            db = cli_module._get_config_db()
            
            # The db should use the path from env var
            assert cli_module._DEBUG_DB_PATH == tmp_path / "env.db"
        finally:
            if db:
                db.close()
            # Cleanup
            cli_module._reset_config_db()

    def test_get_config_db_uses_debug_path(self, tmp_path: Path) -> None:
        """Test _get_config_db returns ConfigDB with debug path."""
        import pi_docker_agent.cli as cli_module
        
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        try:
            db = cli_module._get_config_db()
            assert isinstance(db, ConfigDB)
            assert db.db_path == db_path
        finally:
            cli_module._reset_config_db()

    def test_get_config_db_without_debug_path(self) -> None:
        """Test _get_config_db returns default ConfigDB when no debug path."""
        import pi_docker_agent.cli as cli_module
        
        # Ensure no debug path
        cli_module._reset_config_db()
        
        # Clear any env var
        original_env = os.environ.pop("PDA_DB_PATH", None)
        
        db = None
        try:
            db = cli_module._get_config_db()
            assert isinstance(db, ConfigDB)
            # Should use default platform-specific path
            assert "pda" in str(db.db_path)
        finally:
            if db:
                db.close()
            if original_env:
                os.environ["PDA_DB_PATH"] = original_env


class TestCLIMain:
    """Tests for main CLI entry point."""

    def test_main_exists(self) -> None:
        """Test that main() function exists and is callable."""
        from pi_docker_agent.cli import main
        
        assert callable(main)


class TestIntegration:
    """Integration tests for CLI commands."""

    def test_cli_help_shows_debug_options(self) -> None:
        """Test that help shows debug options."""
        result = subprocess.run(
            [sys.executable, "-m", "pi_docker_agent.cli", "--help"],
            capture_output=True,
            text=True,
            cwd="/home/taran/tl/src/github.com/pi-docker-agent_agent",
        )
        
        assert result.returncode == 0
        assert "--db-path" in result.stdout or "Debug" in result.stdout

    def test_cli_version(self) -> None:
        """Test that --version works."""
        result = subprocess.run(
            [sys.executable, "-m", "pi_docker_agent.cli", "--version"],
            capture_output=True,
            text=True,
            cwd="/home/taran/tl/src/github.com/pi-docker-agent_agent",
        )
        
        assert result.returncode == 0
        # Should show version info

    def test_doctor_command_exists(self) -> None:
        """Test that doctor command is available."""
        result = subprocess.run(
            [sys.executable, "-m", "pi_docker_agent.cli", "--help"],
            capture_output=True,
            text=True,
            cwd="/home/taran/tl/src/github.com/pi-docker-agent_agent",
        )
        
        assert result.returncode == 0
        assert "doctor" in result.stdout

    def test_config_subcommand_exists(self) -> None:
        """Test that config subcommand is available."""
        result = subprocess.run(
            [sys.executable, "-m", "pi_docker_agent.cli", "--help"],
            capture_output=True,
            text=True,
            cwd="/home/taran/tl/src/github.com/pi-docker-agent_agent",
        )
        
        assert result.returncode == 0
        assert "config" in result.stdout
