"""Tests for specific CLI commands."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


class TestDoctorCommand:
    """Tests for the doctor command."""

    def test_doctor_shows_health_checks(self, tmp_path: Path) -> None:
        """Test that doctor command runs health checks."""
        import pi_docker_agent.cli as cli_module
        
        # Set up a temp database
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        try:
            # Capture output by mocking console
            from pi_docker_agent.cli import doctor, console
            
            # We can't easily capture rich console output, so we just verify it runs
            # without error (it will fail some checks since docker isn't available)
            try:
                doctor(verbose=True)
            except SystemExit as e:
                # Doctor exits with 1 if checks fail, which is expected in test env
                assert e.code in (0, 1)
        finally:
            cli_module._reset_config_db()

    @patch("pi_docker_agent.cli._get_docker_client")
    @patch("pi_docker_agent.cli._get_repo_info")
    def test_doctor_checks_docker_connection(
        self, mock_repo_info: MagicMock, mock_docker: MagicMock, tmp_path: Path
    ) -> None:
        """Test that doctor checks Docker connectivity."""
        import pi_docker_agent.cli as cli_module
        from pi_docker_agent.cli import doctor
        
        # Mock Docker client
        mock_client = MagicMock()
        mock_client.version.return_value = {"Version": "24.0.0", "ApiVersion": "1.43"}
        mock_docker.return_value = mock_client
        
        # Mock repo info to return a temp path
        mock_repo_info.return_value = ("test_repo", tmp_path)
        (tmp_path / ".git").mkdir(exist_ok=True)
        (tmp_path / ".jj").mkdir(exist_ok=True)
        
        # Set temp database
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        try:
            os.chdir(tmp_path)
            # Should run without error when Docker is mocked
            try:
                doctor(verbose=False)
            except SystemExit:
                pass  # Expected due to other failing checks
        finally:
            cli_module._reset_config_db()


class TestConfigCommands:
    """Tests for config subcommands."""

    def test_config_list_shows_settings(self, tmp_path: Path) -> None:
        """Test that config list shows settings."""
        import pi_docker_agent.cli as cli_module
        from pi_docker_agent.cli import config_list
        
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        db = None
        try:
            # Set up some test data
            db = cli_module._get_config_db()
            db.set_setting("docker_image", "test-image:latest", scope="global")
            
            # Should run without error
            config_list()
        finally:
            if db:
                db.close()
            cli_module._reset_config_db()

    def test_config_set_and_get(self, tmp_path: Path) -> None:
        """Test setting and getting config values."""
        import pi_docker_agent.cli as cli_module
        from pi_docker_agent.cli import config_set, config_get
        
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        db = None
        try:
            # Set a value
            config_set("docker_image", "my-image:latest", global_=True)
            
            # Get it back (config_get prints, doesn't return, but we can check db)
            db = cli_module._get_config_db()
            value = db.get_setting("docker_image", scope="global")
            assert value == "my-image:latest"
        finally:
            if db:
                db.close()
            cli_module._reset_config_db()

    def test_config_list_keys(self, tmp_path: Path) -> None:
        """Test config list-keys command."""
        import pi_docker_agent.cli as cli_module
        from pi_docker_agent.cli import config_list_keys
        
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        try:
            # Should list all valid keys
            config_list_keys()
        finally:
            # Close any opened db connection
            if hasattr(cli_module, '_DEBUG_DB_PATH') and cli_module._DEBUG_DB_PATH:
                db = cli_module._get_config_db()
                db.close()
            cli_module._reset_config_db()


class TestPathConfigCommands:
    """Tests for path-related config commands."""

    def test_config_add_path(self, tmp_path: Path) -> None:
        """Test adding a path mapping."""
        import pi_docker_agent.cli as cli_module
        from pi_docker_agent.cli import config_add_path
        
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        test_dir = tmp_path / "test_dir"
        test_dir.mkdir()
        
        db = None
        try:
            config_add_path(test_dir, "/workspace/test", mode="rw", global_=True)
            
            # Verify it was added
            db = cli_module._get_config_db()
            mappings = db.list_paths(scope="global")
            assert len(mappings) == 1
            assert str(mappings[0].local_path) == str(test_dir)
        finally:
            if db:
                db.close()
            cli_module._reset_config_db()

    def test_config_remove_path(self, tmp_path: Path) -> None:
        """Test removing a path mapping."""
        import pi_docker_agent.cli as cli_module
        from pi_docker_agent.cli import config_add_path, config_remove_path
        
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        test_dir = tmp_path / "test_dir"
        test_dir.mkdir()
        
        db = None
        try:
            # Add then remove
            config_add_path(test_dir, "/workspace/test", mode="rw", global_=True)
            
            db = cli_module._get_config_db()
            mappings = db.list_paths(scope="global")
            mapping_id = mappings[0].id
            
            # Remove by ID (as string, since that's how CLI receives it)
            config_remove_path(str(mapping_id))
            
            # Verify it was removed
            mappings = db.list_paths(scope="global")
            assert len(mappings) == 0
        finally:
            if db:
                db.close()
            cli_module._reset_config_db()


class TestImageSchemaCommands:
    """Tests for image schema commands."""

    def test_config_list_image_schemas_empty(self, tmp_path: Path) -> None:
        """Test listing image schemas when none exist."""
        import pi_docker_agent.cli as cli_module
        from pi_docker_agent.cli import config_list_image_schemas
        
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        db = None
        try:
            # Should handle empty list gracefully
            config_list_image_schemas()
            db = cli_module._get_config_db()
        finally:
            if db:
                db.close()
            cli_module._reset_config_db()

    @patch("subprocess.run")
    def test_config_import_image_schema(
        self, mock_run: MagicMock, tmp_path: Path
    ) -> None:
        """Test importing an image schema."""
        import json
        import pi_docker_agent.cli as cli_module
        from pi_docker_agent.cli import config_import_image_schema
        
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        # Mock docker inspect responses
        mock_run.side_effect = [
            MagicMock(stdout='"sha256:abc123"', returncode=0),
            MagicMock(stdout='["HOME=/home/pi", "XDG_CONFIG_HOME=/home/pi/.config"]', returncode=0),
        ]
        
        db = None
        try:
            config_import_image_schema("test-image:latest")
            
            # Verify schema was stored
            db = cli_module._get_config_db()
            schema = db.get_image_schema("sha256:abc123")
            assert schema is not None
            assert schema.image_name == "test-image:latest"
        finally:
            if db:
                db.close()
            cli_module._reset_config_db()


class TestRunCommand:
    """Tests for the run command."""

    @patch("pi_docker_agent.cli._get_docker_client")
    @patch("pi_docker_agent.cli._get_repo_info")
    @patch("pi_docker_agent.cli._get_workspace_name")
    @patch("pi_docker_agent.cli._container_exists")
    @patch("pi_docker_agent.cli._is_container_running")
    @patch("pi_docker_agent.cli.subprocess.run")
    def test_run_executes_command(
        self,
        mock_run: MagicMock,
        mock_running: MagicMock,
        mock_exists: MagicMock,
        mock_workspace: MagicMock,
        mock_repo: MagicMock,
        mock_docker: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Test run command executes command without interactive shell."""
        import pi_docker_agent.cli as cli_module
        from pi_docker_agent.cli import run
        
        # Set up mocks
        mock_repo.return_value = ("test_repo", tmp_path)
        mock_workspace.return_value = "test_repo_agent"
        mock_exists.return_value = True
        mock_running.return_value = True
        
        mock_client = MagicMock()
        mock_client.images.get.return_value = MagicMock()
        mock_docker.return_value = mock_client
        
        # Mock subprocess.run to return success
        mock_run.return_value = MagicMock(returncode=0)
        
        # Create expected workspace directory (as sibling to repo root)
        (tmp_path.parent / "test_repo_agent").mkdir(parents=True, exist_ok=True)
        
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        db = None
        try:
            db = cli_module._get_config_db()
            # Set required docker_image
            db.set_setting("docker_image", "test-image:latest")
            # Add required path mapping
            (tmp_path / "config").mkdir(exist_ok=True)
            db.add_path(
                local_path=tmp_path / "config",
                container_path="/home/pi/.config/pi/agent",
                mode="ro",
                scope="global",
            )
            
            with pytest.raises(SystemExit) as exc_info:
                run(["ls", "-la"])
            
            # Should exit with subprocess return code
            assert exc_info.value.code == 0
            
            # Verify docker exec was called with the command
            mock_run.assert_called_once()
            call_args = mock_run.call_args[0][0]
            assert call_args[0:3] == ["docker", "exec", "pda-test_repo_agent"]
            assert call_args[3:] == ["ls", "-la"]
        finally:
            if db:
                db.close()
            cli_module._reset_config_db()

    @patch("pi_docker_agent.cli._get_docker_client")
    @patch("pi_docker_agent.cli._get_repo_info")
    @patch("pi_docker_agent.cli._get_workspace_name")
    @patch("pi_docker_agent.cli._container_exists")
    @patch("pi_docker_agent.cli._is_container_running")
    @patch("pi_docker_agent.cli.subprocess.run")
    def test_run_returns_error_code(
        self,
        mock_run: MagicMock,
        mock_running: MagicMock,
        mock_exists: MagicMock,
        mock_workspace: MagicMock,
        mock_repo: MagicMock,
        mock_docker: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Test run returns the command's exit code on failure."""
        import pi_docker_agent.cli as cli_module
        from pi_docker_agent.cli import run
        
        # Set up mocks
        mock_repo.return_value = ("test_repo", tmp_path)
        mock_workspace.return_value = "test_repo_agent"
        mock_exists.return_value = True
        mock_running.return_value = True
        
        mock_client = MagicMock()
        mock_client.images.get.return_value = MagicMock()
        mock_docker.return_value = mock_client
        
        # Mock subprocess.run to return failure
        mock_run.return_value = MagicMock(returncode=1)
        
        # Create expected workspace directory (as sibling to repo root)
        (tmp_path.parent / "test_repo_agent").mkdir(parents=True, exist_ok=True)
        
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        db = None
        try:
            db = cli_module._get_config_db()
            db.set_setting("docker_image", "test-image:latest")
            (tmp_path / "config2").mkdir(exist_ok=True)
            db.add_path(
                local_path=tmp_path / "config2",
                container_path="/home/pi/.config/pi/agent",
                mode="ro",
                scope="global",
            )
            
            with pytest.raises(SystemExit) as exc_info:
                run(["false"])
            
            # Should exit with error code
            assert exc_info.value.code == 1
        finally:
            if db:
                db.close()
            cli_module._reset_config_db()


class TestCleanupCommand:
    """Tests for the cleanup command."""

    @patch("pi_docker_agent.cli._get_docker_client")
    @patch("pi_docker_agent.cli._get_repo_info")
    @patch("pi_docker_agent.cli._get_workspace_name")
    def test_cleanup_removes_container(
        self,
        mock_workspace: MagicMock,
        mock_repo: MagicMock,
        mock_docker: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Test cleanup removes the main container."""
        import pi_docker_agent.cli as cli_module
        from pi_docker_agent.cli import cleanup
        
        mock_repo.return_value = ("test_repo", tmp_path)
        mock_workspace.return_value = "test_repo_agent"
        
        mock_client = MagicMock()
        mock_container = MagicMock()
        mock_container.status = "running"
        mock_client.containers.get.return_value = mock_container
        mock_docker.return_value = mock_client
        
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        db = None
        try:
            db = cli_module._get_config_db()
            
            cleanup()
            
            # Verify container was stopped and removed
            mock_container.stop.assert_called_once()
            mock_container.remove.assert_called_once()
        finally:
            if db:
                db.close()
            cli_module._reset_config_db()

    @patch("pi_docker_agent.cli._get_docker_client")
    @patch("pi_docker_agent.cli._get_repo_info")
    @patch("pi_docker_agent.cli._get_workspace_name")
    def test_cleanup_no_container(
        self,
        mock_workspace: MagicMock,
        mock_repo: MagicMock,
        mock_docker: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Test cleanup when container doesn't exist."""
        import pi_docker_agent.cli as cli_module
        from pi_docker_agent.cli import cleanup
        from docker.errors import NotFound
        
        mock_repo.return_value = ("test_repo", tmp_path)
        mock_workspace.return_value = "test_repo_agent"
        
        mock_client = MagicMock()
        mock_client.containers.get.side_effect = NotFound("Container not found")
        mock_docker.return_value = mock_client
        
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        db = None
        try:
            db = cli_module._get_config_db()
            
            # Should not raise an error
            cleanup()
        finally:
            if db:
                db.close()
            cli_module._reset_config_db()


class TestShellCommand:
    """Tests for the shell command."""

    @patch("pi_docker_agent.cli._get_docker_client")
    @patch("pi_docker_agent.cli._get_repo_info")
    @patch("pi_docker_agent.cli._get_workspace_name")
    @patch("pi_docker_agent.cli._container_exists")
    @patch("pi_docker_agent.cli._is_container_running")
    @patch("pi_docker_agent.cli.subprocess.run")
    def test_shell_starts_container_if_not_running(
        self,
        mock_run: MagicMock,
        mock_running: MagicMock,
        mock_exists: MagicMock,
        mock_workspace: MagicMock,
        mock_repo: MagicMock,
        mock_docker: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Test shell starts container if it exists but is stopped."""
        import pi_docker_agent.cli as cli_module
        from pi_docker_agent.cli import shell
        
        mock_repo.return_value = ("test_repo", tmp_path)
        mock_workspace.return_value = "test_repo_agent"
        mock_exists.return_value = True
        mock_running.return_value = False  # Container exists but stopped
        
        mock_client = MagicMock()
        mock_container = MagicMock()
        mock_client.containers.get.return_value = mock_container
        mock_client.images.get.return_value = MagicMock()
        mock_docker.return_value = mock_client
        
        # Create expected workspace directory (as sibling to repo root)
        (tmp_path.parent / "test_repo_agent").mkdir(parents=True, exist_ok=True)
        
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        db = None
        try:
            db = cli_module._get_config_db()
            db.set_setting("docker_image", "test-image:latest")
            (tmp_path / "config").mkdir(exist_ok=True)
            db.add_path(
                local_path=tmp_path / "config",
                container_path="/home/pi/.config/pi/agent",
                mode="ro",
                scope="global",
            )
            
            # Mock the interactive bash exec
            mock_run.return_value = MagicMock(returncode=0)
            
            shell()
            
            # Verify container was started
            mock_container.start.assert_called_once()
            # Verify docker exec was called for interactive shell
            mock_run.assert_called_once()
            call_args = mock_run.call_args[0][0]
            assert call_args[0:4] == ["docker", "exec", "-it", "pda-test_repo_agent"]
        finally:
            if db:
                db.close()
            cli_module._reset_config_db()

    @patch("pi_docker_agent.cli._get_docker_client")
    @patch("pi_docker_agent.cli._get_repo_info")
    @patch("pi_docker_agent.cli._get_workspace_name")
    @patch("pi_docker_agent.cli._container_exists")
    @patch("pi_docker_agent.cli.subprocess.run")
    def test_shell_creates_container_if_not_exists(
        self,
        mock_run: MagicMock,
        mock_exists: MagicMock,
        mock_workspace: MagicMock,
        mock_repo: MagicMock,
        mock_docker: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Test shell creates container if it doesn't exist."""
        import pi_docker_agent.cli as cli_module
        from pi_docker_agent.cli import shell
        
        mock_repo.return_value = ("test_repo", tmp_path)
        mock_workspace.return_value = "test_repo_agent"
        mock_exists.return_value = False  # Container doesn't exist
        
        mock_client = MagicMock()
        mock_client.images.get.return_value = MagicMock()
        mock_docker.return_value = mock_client
        
        # Mock docker compose up command
        mock_run.return_value = MagicMock(returncode=0)
        
        # Create expected workspace directory (as sibling to repo root)
        (tmp_path.parent / "test_repo_agent").mkdir(parents=True, exist_ok=True)
        
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        db = None
        try:
            db = cli_module._get_config_db()
            db.set_setting("docker_image", "test-image:latest")
            (tmp_path / "config").mkdir(exist_ok=True)
            db.add_path(
                local_path=tmp_path / "config",
                container_path="/home/pi/.config/pi/agent",
                mode="ro",
                scope="global",
            )
            
            shell()
            
            # Verify docker compose up was called
            mock_run.assert_called()
            # Check that one of the calls was docker compose up
            compose_calls = [call for call in mock_run.call_args_list 
                           if len(call[0][0]) > 2 and call[0][0][0:2] == ["docker", "compose"]]
            assert len(compose_calls) > 0
        finally:
            if db:
                db.close()
            cli_module._reset_config_db()


class TestEnsureContainerRunning:
    """Tests for _ensure_container_running function."""

    @patch("pi_docker_agent.cli._get_docker_client")
    def test_ensure_container_image_not_found(
        self,
        mock_docker: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Test _ensure_container_running exits if image not found locally."""
        import pi_docker_agent.cli as cli_module
        from pi_docker_agent.cli import _ensure_container_running
        from docker.errors import NotFound
        
        mock_client = MagicMock()
        mock_client.images.get.side_effect = NotFound("Image not found")
        mock_docker.return_value = mock_client
        
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        db = None
        try:
            db = cli_module._get_config_db()
            db.set_setting("docker_image", "test-image:latest")
            
            with pytest.raises(SystemExit) as exc_info:
                _ensure_container_running(tmp_path, "test_workspace")
            
            assert exc_info.value.code == 1
        finally:
            if db:
                db.close()
            cli_module._reset_config_db()

    @patch("pi_docker_agent.cli._get_docker_client")
    def test_ensure_container_missing_required_paths(
        self,
        mock_docker: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Test _ensure_container_running exits if required paths not mapped."""
        import pi_docker_agent.cli as cli_module
        from pi_docker_agent.cli import _ensure_container_running
        
        mock_client = MagicMock()
        mock_client.images.get.return_value = MagicMock()
        mock_docker.return_value = mock_client
        
        db_path = tmp_path / "test.db"
        cli_module._reset_config_db()
        cli_module._DEBUG_DB_PATH = db_path
        
        db = None
        try:
            db = cli_module._get_config_db()
            db.set_setting("docker_image", "test-image:latest")
            # No path mappings added - should fail
            
            with pytest.raises(SystemExit) as exc_info:
                _ensure_container_running(tmp_path, "test_workspace")
            
            assert exc_info.value.code == 1
        finally:
            if db:
                db.close()
            cli_module._reset_config_db()
