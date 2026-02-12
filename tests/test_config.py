"""Tests for pi_docker_agent.config module."""

from __future__ import annotations

from pathlib import Path

import pytest

from pi_docker_agent.config import (
    ConfigDB,
    ConfigKey,
    ConfigSchema,
    CURRENT_CONFIG_SCHEMA,
    ImageEnvSchema,
    ImageEnvVar,
    PathMapping,
    resolve_container_path,
)


class TestPathMapping:
    """Tests for PathMapping dataclass and operations."""

    def test_add_path_mapping(self, config_db: ConfigDB, tmp_path: Path) -> None:
        """Test adding a path mapping."""
        local_path = tmp_path / "test_dir"
        local_path.mkdir()
        
        mapping_id = config_db.add_path(
            local_path=local_path,
            container_path=Path("/workspace/test"),
            mode="rw",
            scope="global",
        )
        
        assert mapping_id > 0
        
        # Verify it was stored
        mappings = config_db.list_paths(scope="global")
        assert len(mappings) == 1
        assert mappings[0].local_path == local_path
        assert str(mappings[0].container_path) == "/workspace/test"
        assert mappings[0].mode == "rw"
        assert mappings[0].scope == "global"

    def test_add_path_with_env_vars(self, config_db: ConfigDB, tmp_path: Path) -> None:
        """Test adding a path with environment variable references."""
        local_path = tmp_path / "config"
        local_path.mkdir()
        
        mapping_id = config_db.add_path(
            local_path=local_path,
            container_path_raw="$XDG_CONFIG_HOME/pi/agent",
            container_path=Path("/home/pi/.config/pi/agent"),
            mode="ro",
            scope="project",
            project_path=tmp_path,
        )
        
        assert mapping_id > 0
        
        # Verify raw path is preserved
        mappings = config_db.list_paths(scope="project", project_path=tmp_path)
        assert len(mappings) == 1
        assert mappings[0].container_path_raw == "$XDG_CONFIG_HOME/pi/agent"
        assert str(mappings[0].container_path) == "/home/pi/.config/pi/agent"

    def test_remove_path_mapping(self, config_db: ConfigDB, tmp_path: Path) -> None:
        """Test removing a path mapping by ID."""
        local_path = tmp_path / "test_dir"
        local_path.mkdir()
        
        mapping_id = config_db.add_path(
            local_path=local_path,
            container_path=Path("/workspace/test"),
            mode="rw",
            scope="global",
        )
        
        # Remove it
        result = config_db.remove_path(mapping_id)
        assert result is True
        
        # Verify it's gone
        mappings = config_db.list_paths(scope="global")
        assert len(mappings) == 0
        
        # Removing non-existent should return False
        result = config_db.remove_path(99999)
        assert result is False

    def test_get_path_by_id(self, config_db: ConfigDB, tmp_path: Path) -> None:
        """Test getting a path mapping by ID."""
        local_path = tmp_path / "test_dir"
        local_path.mkdir()
        
        mapping_id = config_db.add_path(
            local_path=local_path,
            container_path=Path("/workspace/test"),
            mode="rw",
            scope="global",
        )
        
        mapping = config_db.get_path_by_id(mapping_id)
        assert mapping is not None
        assert mapping.id == mapping_id
        assert mapping.local_path == local_path
        
        # Non-existent ID
        mapping = config_db.get_path_by_id(99999)
        assert mapping is None

    def test_list_paths_filter_by_scope(self, config_db: ConfigDB, tmp_path: Path) -> None:
        """Test listing paths filtered by scope."""
        # Create paths
        global_path = tmp_path / "global_dir"
        global_path.mkdir()
        project_path = tmp_path / "project_dir"
        project_path.mkdir()
        
        config_db.add_path(
            local_path=global_path,
            container_path=Path("/workspace/global"),
            scope="global",
        )
        config_db.add_path(
            local_path=project_path,
            container_path=Path("/workspace/project"),
            scope="project",
            project_path=tmp_path,
        )
        
        # Filter by global scope
        global_mappings = config_db.list_paths(scope="global")
        assert len(global_mappings) == 1
        assert global_mappings[0].scope == "global"
        
        # Filter by project scope
        project_mappings = config_db.list_paths(scope="project", project_path=tmp_path)
        assert len(project_mappings) == 1
        assert project_mappings[0].scope == "project"
        
        # No filter
        all_mappings = config_db.list_paths()
        assert len(all_mappings) == 2

    def test_get_paths_for_project(self, config_db: ConfigDB, tmp_path: Path) -> None:
        """Test getting paths for a specific project (global + project-specific)."""
        global_path = tmp_path / "global_dir"
        global_path.mkdir()
        project_path = tmp_path / "project_dir"
        project_path.mkdir()
        
        config_db.add_path(
            local_path=global_path,
            container_path=Path("/workspace/global"),
            scope="global",
        )
        config_db.add_path(
            local_path=project_path,
            container_path=Path("/workspace/project"),
            scope="project",
            project_path=tmp_path,
        )
        
        # Get paths for project should include both
        paths = config_db.get_paths_for_project(tmp_path)
        assert len(paths) == 2


class TestSettings:
    """Tests for settings operations."""

    def test_set_and_get_setting(self, config_db: ConfigDB, tmp_path: Path) -> None:
        """Test setting and getting a configuration value."""
        config_db.set_setting("docker_image", "test-image:latest", scope="global")
        
        value = config_db.get_setting("docker_image", scope="global")
        assert value == "test-image:latest"

    def test_set_project_setting(self, config_db: ConfigDB, tmp_path: Path) -> None:
        """Test setting a project-specific setting."""
        config_db.set_setting(
            "docker_image",
            "project-image:latest",
            scope="project",
            project_path=tmp_path,
        )
        
        value = config_db.get_setting("docker_image", scope="project", project_path=tmp_path)
        assert value == "project-image:latest"
        
        # Global should not have this value
        global_value = config_db.get_setting("docker_image", scope="global")
        assert global_value is None

    def test_get_docker_image_with_default(self, config_db: ConfigDB, tmp_path: Path) -> None:
        """Test getting docker_image with fallback logic."""
        # No setting set - should return default
        image = config_db.get_docker_image(tmp_path, default="default-image:latest")
        assert image == "default-image:latest"
        
        # Set global
        config_db.set_setting("docker_image", "global-image:latest", scope="global")
        image = config_db.get_docker_image(tmp_path, default="default-image:latest")
        assert image == "global-image:latest"
        
        # Set project-specific (should override global)
        config_db.set_setting(
            "docker_image",
            "project-image:latest",
            scope="project",
            project_path=tmp_path,
        )
        image = config_db.get_docker_image(tmp_path, default="default-image:latest")
        assert image == "project-image:latest"


class TestImageSchema:
    """Tests for Docker image environment schema."""

    def test_store_and_get_image_schema(self, config_db: ConfigDB) -> None:
        """Test storing and retrieving an image schema."""
        schema = ImageEnvSchema(
            image_name="test-image:latest",
            vars={
                "XDG_CONFIG_HOME": ImageEnvVar(name="XDG_CONFIG_HOME", default_value="/home/pi/.config"),
                "HOME": ImageEnvVar(name="HOME", default_value="/home/pi"),
            },
        )
        
        config_db.store_image_schema("sha256:abc123", "test-image:latest", schema)
        
        # Retrieve by image ID
        retrieved = config_db.get_image_schema("sha256:abc123")
        assert retrieved is not None
        assert retrieved.image_name == "test-image:latest"
        assert "XDG_CONFIG_HOME" in retrieved.vars
        assert retrieved.vars["XDG_CONFIG_HOME"].default_value == "/home/pi/.config"
        
        # Retrieve by image name
        retrieved = config_db.get_image_schema_by_name("test-image:latest")
        assert retrieved is not None
        assert retrieved.image_name == "test-image:latest"

    def test_list_image_schemas(self, config_db: ConfigDB) -> None:
        """Test listing stored image schemas."""
        schema1 = ImageEnvSchema(image_name="image1:latest")
        schema2 = ImageEnvSchema(image_name="image2:latest")
        
        config_db.store_image_schema("sha256:abc", "image1:latest", schema1)
        config_db.store_image_schema("sha256:def", "image2:latest", schema2)
        
        schemas = config_db.list_image_schemas()
        assert len(schemas) == 2
        image_names = [s[1] for s in schemas]
        assert "image1:latest" in image_names
        assert "image2:latest" in image_names

    def test_image_schema_resolved_vars(self) -> None:
        """Test resolving derived environment variables."""
        schema = ImageEnvSchema(
            image_name="test-image",
            vars={
                "HOME": ImageEnvVar(name="HOME", default_value="/home/pi"),
                "XDG_CONFIG_HOME": ImageEnvVar(name="XDG_CONFIG_HOME", derived_from="$HOME/.config"),
                "APP_PATH": ImageEnvVar(name="APP_PATH", derived_from="$XDG_CONFIG_HOME/myapp"),
            },
        )
        
        resolved = schema.get_resolved_vars()
        assert resolved["HOME"] == "/home/pi"
        assert resolved["XDG_CONFIG_HOME"] == "/home/pi/.config"
        assert resolved["APP_PATH"] == "/home/pi/.config/myapp"


class TestResolveContainerPath:
    """Tests for path resolution with environment variables."""

    def test_resolve_simple_path(self) -> None:
        """Test resolving a path without variables."""
        resolved, warnings = resolve_container_path("/home/pi/.config", schema=None)
        assert resolved == "/home/pi/.config"
        assert warnings == []

    def test_resolve_with_schema(self) -> None:
        """Test resolving a path using a schema."""
        schema = ImageEnvSchema(
            image_name="test",
            vars={
                "XDG_CONFIG_HOME": ImageEnvVar(name="XDG_CONFIG_HOME", default_value="/home/pi/.config"),
            },
        )
        
        resolved, warnings = resolve_container_path("$XDG_CONFIG_HOME/pi/agent", schema=schema)
        assert resolved == "/home/pi/.config/pi/agent"
        assert warnings == []

    def test_resolve_unknown_variable(self) -> None:
        """Test resolving a path with unknown environment variable."""
        schema = ImageEnvSchema(image_name="test")
        
        resolved, warnings = resolve_container_path("$UNKNOWN/var", schema=schema)
        assert resolved == "$UNKNOWN/var"  # Variable not replaced
        assert "$UNKNOWN" in warnings

    def test_resolve_braced_variable(self) -> None:
        """Test resolving ${VAR} syntax."""
        schema = ImageEnvSchema(
            image_name="test",
            vars={
                "HOME": ImageEnvVar(name="HOME", default_value="/home/pi"),
            },
        )
        
        resolved, warnings = resolve_container_path("${HOME}/.config", schema=schema)
        assert resolved == "/home/pi/.config"


class TestConfigSchema:
    """Tests for configuration key schema validation."""

    def test_valid_config_key(self) -> None:
        """Test validating known configuration keys."""
        from pi_docker_agent.config import ConfigDB
        
        db = ConfigDB.__new__(ConfigDB)
        is_valid, message = db.validate_config_key("docker_image")
        assert is_valid is True
        assert "docker_image" in message.lower() or "image" in message.lower()

    def test_invalid_config_key(self) -> None:
        """Test validating unknown configuration keys."""
        from pi_docker_agent.config import ConfigDB
        
        db = ConfigDB.__new__(ConfigDB)
        is_valid, message = db.validate_config_key("unknown_key_123")
        assert is_valid is False
        assert "unknown" in message.lower()

    def test_get_key_definition(self) -> None:
        """Test getting key definition."""
        key = CURRENT_CONFIG_SCHEMA.get_key("docker_image")
        assert key is not None
        assert key.name == "docker_image"
        
        key = CURRENT_CONFIG_SCHEMA.get_key("nonexistent")
        assert key is None


class TestDatabaseMigrations:
    """Tests for database schema migrations."""

    def test_database_version(self, config_db: ConfigDB) -> None:
        """Test that database is at correct schema version."""
        assert config_db.SCHEMA_VERSION == 6
        
        version = config_db._get_version()
        assert version == 6

    def test_database_initialization(self, temp_db_path: Path) -> None:
        """Test that new database is properly initialized."""
        import sqlite3
        
        db = ConfigDB(db_path=temp_db_path)
        try:
            # Should have all expected tables
            with sqlite3.connect(temp_db_path) as conn:
                cursor = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
                tables = {row[0] for row in cursor.fetchall()}
                
                expected_tables = {
                    "schema_version",
                    "path_mappings",
                    "compose_overrides",
                    "settings",
                    "image_schemas",
                    "compose_files",
                }
                assert expected_tables.issubset(tables)
        finally:
            db.close()
