"""Configuration management for pda using SQLite."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from platformdirs import user_data_dir

Mode = Literal["rw", "ro"]
Scope = Literal["global", "project"]


class ConfigKey(BaseModel):
    """Definition of a supported configuration key for pda."""
    name: str
    description: str
    default_value: str | None = None
    example: str | None = None
    since_version: str = "0.1.0"  # When this key was added


class ConfigSchema(BaseModel):
    """Schema defining all supported configuration keys for pda.
    
    This allows validation of config keys and provides documentation.
    The version field enables schema migrations and feature detection.
    """
    version: str = "1.0.0"  # Schema version for migrations
    keys: dict[str, ConfigKey] = Field(default_factory=dict)
    
    def get_key(self, name: str) -> ConfigKey | None:
        """Get a config key definition by name."""
        return self.keys.get(name)
    
    def is_valid_key(self, name: str) -> bool:
        """Check if a key name is a supported configuration key."""
        return name in self.keys
    
    def get_valid_keys(self) -> list[str]:
        """Get list of all valid key names."""
        return sorted(self.keys.keys())


# The current schema for this version of pda
CURRENT_CONFIG_SCHEMA = ConfigSchema(
    version="1.0.0",
    keys={
        "docker_image": ConfigKey(
            name="docker_image",
            description="The Docker image to use for pi-coding-agent containers",
            example="ghcr.io/mariozechner/pi-coding-agent:latest",
            since_version="0.1.0",
        ),
        "container_workdir": ConfigKey(
            name="container_workdir",
            description="Working directory inside the container",
            default_value="/workspace",
            example="/workspace",
            since_version="0.1.0",
        ),
        "container_timezone": ConfigKey(
            name="container_timezone",
            description="Timezone for the container",
            default_value="UTC",
            example="America/New_York",
            since_version="0.1.0",
        ),
        "container_shell": ConfigKey(
            name="container_shell",
            description="Default shell for the container",
            default_value="/bin/bash",
            example="/bin/zsh",
            since_version="0.1.0",
        ),
        "workspace_suffix": ConfigKey(
            name="workspace_suffix",
            description="Suffix to use for agent workspace names",
            default_value="agent",
            example="ai",
            since_version="0.1.0",
        ),
    }
)


class ImageEnvVar(BaseModel):
    """Definition of an environment variable in a Docker image."""
    name: str
    default_value: str | None = None
    derived_from: str | None = None
    description: str | None = None


class ImageEnvSchema(BaseModel):
    """Schema defining environment variables available in a Docker image."""
    image_name: str
    version: str = "1.0.0"  # Schema version for migrations
    vars: dict[str, ImageEnvVar] = Field(default_factory=dict)
    
    def get_resolved_vars(self) -> dict[str, str]:
        """Get all vars with their fully resolved values."""
        resolved: dict[str, str] = {}
        
        # First pass: vars with default values (not derived)
        for name, var in self.vars.items():
            if var.default_value and not var.derived_from:
                resolved[name] = var.default_value
        
        # Second pass: derived vars (may reference other vars)
        changed = True
        while changed:
            changed = False
            for name, var in self.vars.items():
                if name in resolved:
                    continue
                if var.derived_from:
                    # Try to resolve the template
                    value = var.derived_from
                    for var_name, var_value in resolved.items():
                        value = value.replace(f"${{{var_name}}}", var_value)
                        value = value.replace(f"${var_name}", var_value)
                    # If fully resolved (no $ left), add it
                    if "$" not in value:
                        resolved[name] = value
                        changed = True
        
        return resolved







def resolve_container_path(
    path: str,
    schema: ImageEnvSchema | None = None,
    warn_on_unresolved: bool = True,
) -> tuple[str, list[str]]:
    """Resolve a container path with known environment variables.
    
    Args:
        path: The path potentially containing env var references
        schema: Optional ImageEnvSchema to use for resolution
        warn_on_unresolved: Whether to collect warnings for unresolved vars
        
    Returns:
        Tuple of (resolved_path, list_of_warnings)
    """
    import re
    
    warnings = []
    
    # Get resolved env vars from schema or empty dict
    if schema:
        env = schema.get_resolved_vars()
    else:
        env = {}
    
    # Pattern matches $VAR or ${VAR}
    pattern = re.compile(r'\$\{([^}]+)\}|\$([A-Za-z_][A-Za-z0-9_]*)')
    
    def replace_var(match):
        var_name = match.group(1) or match.group(2)
        if var_name in env:
            return env[var_name]
        if warn_on_unresolved:
            warnings.append(f"${var_name}")
        return match.group(0)  # Keep original if not found
    
    resolved = pattern.sub(replace_var, path)
    return resolved, warnings


@dataclass
class PathMapping:
    """Represents a path mapping configuration."""

    id: int
    local_path: Path
    container_path_raw: str | None  # Original path with env vars
    container_path: Path | None  # Resolved path
    mode: Mode
    scope: Scope
    project_path: Path | None  # Project path for project-scoped mappings
    created_at: datetime


class ConfigDB:
    """SQLite-backed configuration database."""

    SCHEMA_VERSION = 6

    def __init__(self, db_path: Path | None = None) -> None:
        """Initialize the config database.

        Args:
            db_path: Path to the SQLite database. If None, uses platform-specific
                    user data directory.
        """
        if db_path is None:
            data_dir = Path(user_data_dir("pda"))
            data_dir.mkdir(parents=True, exist_ok=True)
            db_path = data_dir / "config.db"

        self.db_path = db_path
        self._conn: sqlite3.Connection | None = None
        self._migrate()

    def __enter__(self) -> ConfigDB:
        """Enter context manager."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Exit context manager and close connection."""
        self.close()

    def close(self) -> None:
        """Close any open database connections."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __del__(self):
        """Destructor to ensure connection is closed on garbage collection."""
        try:
            self.close()
        except AttributeError:
            # Object may not be fully initialized
            pass

    def _connect(self) -> sqlite3.Connection:
        """Get or create a database connection."""
        if self._conn is None:
            self._conn = sqlite3.connect(self.db_path)
            self._conn.row_factory = sqlite3.Row
        return self._conn

    def _get_version(self) -> int:
        """Get current schema version."""
        with self._connect() as conn:
            try:
                result = conn.execute("SELECT version FROM schema_version").fetchone()
                return result[0] if result else 0
            except sqlite3.OperationalError:
                return 0

    def _set_version(self, version: int) -> None:
        """Set schema version."""
        with self._connect() as conn:
            conn.execute("DELETE FROM schema_version")
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))
            conn.commit()

    def _migrate(self) -> None:
        """Run database migrations."""
        current_version = self._get_version()

        if current_version >= self.SCHEMA_VERSION:
            return

        # Migration 0 -> 1: Initial schema
        if current_version < 1:
            self._migrate_v0_to_v1()

        # Migration 1 -> 2: Add settings table
        if current_version < 2:
            self._migrate_v1_to_v2()

        # Migration 2 -> 3: Add image_schemas table
        if current_version < 3:
            self._migrate_v2_to_v3()

        # Migration 3 -> 4: Update image_schemas to use image_id as key
        if current_version < 4:
            self._migrate_v3_to_v4()

        # Migration 4 -> 5: Add compose_files table
        if current_version < 5:
            self._migrate_v4_to_v5()

        # Migration 5 -> 6: Add bypass_containers table
        if current_version < 6:
            self._migrate_v5_to_v6()

        self._set_version(self.SCHEMA_VERSION)

    def _migrate_v0_to_v1(self) -> None:
        """Migrate from v0 (no schema) to v1."""
        with self._connect() as conn:
            # Create schema version table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS schema_version (
                    version INTEGER PRIMARY KEY
                )
            """)

            # Check if old path_mappings table exists without container_path_raw
            cursor = conn.execute("""
                SELECT name FROM sqlite_master
                WHERE type='table' AND name='path_mappings'
            """)
            old_table_exists = cursor.fetchone() is not None

            if old_table_exists:
                # Check if container_path_raw column exists
                cursor = conn.execute("PRAGMA table_info(path_mappings)")
                columns = {row[1] for row in cursor.fetchall()}

                if "container_path_raw" not in columns:
                    # Need to migrate old table
                    # Rename old table
                    conn.execute("ALTER TABLE path_mappings RENAME TO path_mappings_old")

                    # Create new table with all columns
                    conn.execute("""
                        CREATE TABLE path_mappings (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            local_path TEXT NOT NULL UNIQUE,
                            container_path_raw TEXT,
                            container_path TEXT,
                            mode TEXT DEFAULT 'rw' CHECK (mode IN ('rw', 'ro')),
                            scope TEXT DEFAULT 'project' CHECK (scope IN ('global', 'project')),
                            project_path TEXT,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        )
                    """)

                    # Copy data from old table, setting container_path_raw = container_path
                    conn.execute("""
                        INSERT INTO path_mappings
                        (id, local_path, container_path_raw, container_path, mode, scope, project_path, created_at)
                        SELECT
                            id, local_path, container_path, container_path, mode, scope, project_path, created_at
                        FROM path_mappings_old
                    """)

                    # Drop old table
                    conn.execute("DROP TABLE path_mappings_old")

                # Check if compose_overrides table exists
                cursor = conn.execute("""
                    SELECT name FROM sqlite_master
                    WHERE type='table' AND name='compose_overrides'
                """)
                if cursor.fetchone() is None:
                    conn.execute("""
                        CREATE TABLE compose_overrides (
                            project_path TEXT PRIMARY KEY,
                            override_yaml TEXT NOT NULL,
                            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        )
                    """)

                # Create schema_history table for reference
                cursor = conn.execute("""
                    SELECT name FROM sqlite_master
                    WHERE type='table' AND name='schema_history'
                """)
                if cursor.fetchone() is None:
                    conn.execute("""
                        CREATE TABLE schema_history (
                            version INTEGER PRIMARY KEY,
                            description TEXT NOT NULL,
                            schema_sql TEXT NOT NULL,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        )
                    """)
                    # Insert v0 schema for reference
                    conn.execute("""
                        INSERT INTO schema_history (version, description, schema_sql)
                        VALUES (?, ?, ?)
                    """, (
                        0,
                        "Initial schema with path_mappings table",
                        """CREATE TABLE path_mappings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    local_path TEXT NOT NULL UNIQUE,
    container_path TEXT,
    mode TEXT DEFAULT 'rw',
    scope TEXT DEFAULT 'project',
    project_path TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);"""
                    ))
                    # Insert v1 schema for reference
                    conn.execute("""
                        INSERT INTO schema_history (version, description, schema_sql)
                        VALUES (?, ?, ?)
                    """, (
                        1,
                        "Added container_path_raw and compose_overrides table",
                        """CREATE TABLE path_mappings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    local_path TEXT NOT NULL UNIQUE,
    container_path_raw TEXT,
    container_path TEXT,
    mode TEXT DEFAULT 'rw' CHECK (mode IN ('rw', 'ro')),
    scope TEXT DEFAULT 'project' CHECK (scope IN ('global', 'project')),
    project_path TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE compose_overrides (
    project_path TEXT PRIMARY KEY,
    override_yaml TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE schema_history (
    version INTEGER PRIMARY KEY,
    description TEXT NOT NULL,
    schema_sql TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);"""
                    ))
            else:
                # Fresh database - create all tables
                conn.execute("""
                    CREATE TABLE path_mappings (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        local_path TEXT NOT NULL UNIQUE,
                        container_path_raw TEXT,
                        container_path TEXT,
                        mode TEXT DEFAULT 'rw' CHECK (mode IN ('rw', 'ro')),
                        scope TEXT DEFAULT 'project' CHECK (scope IN ('global', 'project')),
                        project_path TEXT,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                conn.execute("""
                    CREATE TABLE compose_overrides (
                        project_path TEXT PRIMARY KEY,
                        override_yaml TEXT NOT NULL,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                # Create schema_history table for fresh database too
                conn.execute("""
                    CREATE TABLE schema_history (
                        version INTEGER PRIMARY KEY,
                        description TEXT NOT NULL,
                        schema_sql TEXT NOT NULL,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                # Insert schema history for fresh database
                conn.execute("""
                    INSERT INTO schema_history (version, description, schema_sql)
                    VALUES (?, ?, ?)
                """, (
                    0,
                    "Initial schema with path_mappings table",
                    """CREATE TABLE path_mappings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    local_path TEXT NOT NULL UNIQUE,
    container_path TEXT,
    mode TEXT DEFAULT 'rw',
    scope TEXT DEFAULT 'project',
    project_path TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);"""
                ))
                conn.execute("""
                    INSERT INTO schema_history (version, description, schema_sql)
                    VALUES (?, ?, ?)
                """, (
                    1,
                    "Added container_path_raw and compose_overrides table",
                    """CREATE TABLE path_mappings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    local_path TEXT NOT NULL UNIQUE,
    container_path_raw TEXT,
    container_path TEXT,
    mode TEXT DEFAULT 'rw' CHECK (mode IN ('rw', 'ro')),
    scope TEXT DEFAULT 'project' CHECK (scope IN ('global', 'project')),
    project_path TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE compose_overrides (
    project_path TEXT PRIMARY KEY,
    override_yaml TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE schema_history (
    version INTEGER PRIMARY KEY,
    description TEXT NOT NULL,
    schema_sql TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);"""
                ))

            conn.commit()

    def _migrate_v1_to_v2(self) -> None:
        """Migrate from v1 to v2: Add settings table."""
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT NOT NULL,
                    scope TEXT NOT NULL CHECK (scope IN ('global', 'project')),
                    project_path TEXT,
                    value TEXT NOT NULL,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (key, scope, project_path)
                )
            """)
            conn.commit()

    def _migrate_v2_to_v3(self) -> None:
        """Migrate from v2 to v3: Add image_schemas table (legacy - image_name as PK)."""
        # This migration originally created the table with image_name as PK.
        # v3->v4 migrates to the new structure.
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS image_schemas (
                    image_name TEXT PRIMARY KEY,
                    schema_json TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()

    def _migrate_v3_to_v4(self) -> None:
        """Migrate from v3 to v4: Update image_schemas to use image_id as key."""
        with self._connect() as conn:
            # Check if table exists with old structure
            cursor = conn.execute("""
                SELECT name FROM sqlite_master
                WHERE type='table' AND name='image_schemas'
            """)
            if cursor.fetchone():
                # Check if it has the old structure (image_name as PK)
                cursor = conn.execute("PRAGMA table_info(image_schemas)")
                columns = {row[1] for row in cursor.fetchall()}
                
                if "image_name" in columns and "image_id" not in columns:
                    # Old structure - need to migrate
                    # Rename old table
                    conn.execute("ALTER TABLE image_schemas RENAME TO image_schemas_old")
                    
                    # Create new table with correct structure
                    conn.execute("""
                        CREATE TABLE image_schemas (
                            image_id TEXT PRIMARY KEY,
                            image_name TEXT NOT NULL,
                            schema_json TEXT NOT NULL,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        )
                    """)
                    
                    # Note: We can't migrate old data since we don't have image IDs.
                    # The old data is dropped - users will need to re-import schemas.
                    conn.execute("DROP TABLE image_schemas_old")
                    
            conn.commit()

    def _migrate_v4_to_v5(self) -> None:
        """Migrate from v4 to v5: Add compose_files table."""
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS compose_files (
                    project_path TEXT PRIMARY KEY,
                    compose_yaml TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()

    def _migrate_v5_to_v6(self) -> None:
        """Migrate from v5 to v6: Add bypass_containers table."""
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS bypass_containers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_path TEXT NOT NULL,
                    container_name TEXT NOT NULL,
                    workspace_name TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(project_path, container_name)
                )
            """)
            conn.commit()

    def _init_db(self) -> None:
        """Initialize the database schema."""
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS path_mappings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    local_path TEXT NOT NULL UNIQUE,
                    container_path_raw TEXT,
                    container_path TEXT,
                    mode TEXT DEFAULT 'rw' CHECK (mode IN ('rw', 'ro')),
                    scope TEXT DEFAULT 'project' CHECK (scope IN ('global', 'project')),
                    project_path TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            # Table for storing generated compose override per project
            conn.execute("""
                CREATE TABLE IF NOT EXISTS compose_overrides (
                    project_path TEXT PRIMARY KEY,
                    override_yaml TEXT NOT NULL,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            # Table for settings (docker_image, etc.)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT NOT NULL,
                    scope TEXT NOT NULL CHECK (scope IN ('global', 'project')),
                    project_path TEXT,
                    value TEXT NOT NULL,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (key, scope, project_path)
                )
            """)
            # Table for image environment schemas (keyed by image_id/hash)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS image_schemas (
                    image_id TEXT PRIMARY KEY,
                    image_name TEXT NOT NULL,
                    schema_json TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            # Table for generated compose files per project
            conn.execute("""
                CREATE TABLE IF NOT EXISTS compose_files (
                    project_path TEXT PRIMARY KEY,
                    compose_yaml TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()

    def _resolve_container_path(self, path_str: str) -> Path:
        """Resolve environment variables in a container path string.

        Args:
            path_str: Path string that may contain env vars like $XDG_CONFIG_HOME

        Returns:
            Resolved Path
        """
        # Use the shared resolver for known container env vars
        expanded, _ = resolve_container_path(path_str, warn_on_unresolved=False)
        return Path(expanded)

    def add_path(
        self,
        local_path: Path,
        container_path: Path | None = None,
        container_path_raw: str | None = None,
        mode: Mode = "rw",
        scope: Scope = "project",
        project_path: Path | None = None,
    ) -> int:
        """Add a path mapping.

        Args:
            local_path: Path on the host to map
            container_path: Path in container (None = auto-generate based on local_path name)
            container_path_raw: Original path string with env vars (None = same as container_path)
            mode: 'rw' for read-write, 'ro' for read-only
            scope: 'global' or 'project'
            project_path: For project scope, the project root path

        Returns:
            The ID of the created mapping
        """
        local_path = local_path.resolve()

        # Auto-generate container path if not provided
        if container_path is None:
            container_path = Path("/workspace") / local_path.name
            container_path_raw = str(container_path)

        # If raw path provided but no resolved path, resolve it
        if container_path_raw and container_path is None:
            container_path = self._resolve_container_path(container_path_raw)

        # If no raw path provided, use the resolved path
        if container_path_raw is None:
            container_path_raw = str(container_path)

        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO path_mappings (local_path, container_path_raw, container_path, mode, scope, project_path)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(local_path) DO UPDATE SET
                    container_path_raw = excluded.container_path_raw,
                    container_path = excluded.container_path,
                    mode = excluded.mode,
                    scope = excluded.scope,
                    project_path = excluded.project_path
                """,
                (
                    str(local_path),
                    container_path_raw,
                    str(container_path),
                    mode,
                    scope,
                    str(project_path) if project_path else None,
                ),
            )
            conn.commit()
            return cursor.lastrowid or 0

    def remove_path(self, mapping_id: int) -> bool:
        """Remove a path mapping by ID.

        Args:
            mapping_id: The ID of the mapping to remove

        Returns:
            True if a row was deleted, False otherwise
        """
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM path_mappings WHERE id = ?",
                (mapping_id,),
            )
            conn.commit()
            return cursor.rowcount > 0

    def list_paths(
        self,
        scope: Scope | None = None,
        project_path: Path | None = None,
    ) -> list[PathMapping]:
        """List path mappings.

        Args:
            scope: Filter by scope (global or project)
            project_path: For project scope, filter by specific project

        Returns:
            List of path mappings
        """
        query = "SELECT id, local_path, container_path_raw, container_path, mode, scope, project_path, created_at FROM path_mappings"
        params: list[str | None] = []

        conditions = []
        if scope:
            conditions.append("scope = ?")
            params.append(scope)
        if project_path:
            conditions.append("project_path = ?")
            params.append(str(project_path))

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY created_at"

        with self._connect() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(query, params).fetchall()

        return [
            PathMapping(
                id=row["id"],
                local_path=Path(row["local_path"]),
                container_path_raw=row["container_path_raw"],
                container_path=Path(row["container_path"]) if row["container_path"] else None,
                mode=row["mode"],  # type: ignore
                scope=row["scope"],  # type: ignore
                project_path=Path(row["project_path"]) if row["project_path"] else None,
                created_at=datetime.fromisoformat(row["created_at"]),
            )
            for row in rows
        ]

    def get_paths_for_project(self, project_path: Path) -> list[PathMapping]:
        """Get all path mappings applicable to a project.

        Returns both global mappings and project-specific mappings for this project.

        Args:
            project_path: The project root path

        Returns:
            List of applicable path mappings
        """
        global_paths = self.list_paths(scope="global")
        project_paths = self.list_paths(scope="project", project_path=project_path)
        return global_paths + project_paths

    def store_compose_override(self, project_path: Path, override_yaml: str) -> None:
        """Store the compose override YAML for a project.

        Args:
            project_path: The project root path
            override_yaml: The YAML content to store
        """
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO compose_overrides (project_path, override_yaml, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(project_path) DO UPDATE SET
                    override_yaml = excluded.override_yaml,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (str(project_path), override_yaml),
            )
            conn.commit()

    def get_compose_override(self, project_path: Path) -> str | None:
        """Get the stored compose override YAML for a project.

        Args:
            project_path: The project root path

        Returns:
            The YAML content or None if not found
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT override_yaml FROM compose_overrides WHERE project_path = ?",
                (str(project_path),),
            ).fetchone()
            return row[0] if row else None

    def get_schema_history(self) -> list[dict]:
        """Get the schema version history.

        Returns:
            List of dicts with version, description, schema_sql, and created_at
        """
        with self._connect() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT version, description, schema_sql, created_at FROM schema_history ORDER BY version"
            ).fetchall()
        return [
            {
                "version": row["version"],
                "description": row["description"],
                "schema_sql": row["schema_sql"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def get_path_by_id(self, mapping_id: int) -> PathMapping | None:
        """Get a single path mapping by ID.

        Args:
            mapping_id: The ID to look up

        Returns:
            The path mapping or None if not found
        """
        with self._connect() as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                """SELECT id, local_path, container_path_raw, container_path, mode, scope, project_path, created_at
                   FROM path_mappings WHERE id = ?""",
                (mapping_id,),
            ).fetchone()

        if row is None:
            return None

        return PathMapping(
            id=row["id"],
            local_path=Path(row["local_path"]),
            container_path_raw=row["container_path_raw"],
            container_path=Path(row["container_path"]) if row["container_path"] else None,
            mode=row["mode"],  # type: ignore
            scope=row["scope"],  # type: ignore
            project_path=Path(row["project_path"]) if row["project_path"] else None,
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    def get_setting(
        self,
        key: str,
        scope: Scope = "global",
        project_path: Path | None = None,
    ) -> str | None:
        """Get a setting value.

        Args:
            key: The setting key
            scope: 'global' or 'project'
            project_path: For project scope, the project root path

        Returns:
            The setting value or None if not found
        """
        with self._connect() as conn:
            row = conn.execute(
                """SELECT value FROM settings
                   WHERE key = ? AND scope = ? AND project_path IS ?""",
                (key, scope, str(project_path) if project_path else None),
            ).fetchone()
            return row[0] if row else None

    def set_setting(
        self,
        key: str,
        value: str,
        scope: Scope = "global",
        project_path: Path | None = None,
    ) -> None:
        """Set a setting value.

        Args:
            key: The setting key
            value: The value to set
            scope: 'global' or 'project'
            project_path: For project scope, the project root path
        """
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO settings (key, scope, project_path, value, updated_at)
                   VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(key, scope, project_path) DO UPDATE SET
                       value = excluded.value,
                       updated_at = CURRENT_TIMESTAMP""",
                (key, scope, str(project_path) if project_path else None, value),
            )
            conn.commit()

    def get_docker_image(
        self,
        project_path: Path | None = None,
        default: str = "ghcr.io/mariozechner/pi-coding-agent:latest",
    ) -> str:
        """Get the docker image to use.

        Checks project scope first if project_path is provided, then falls back to global.

        Args:
            project_path: The project root path (for project-scoped lookup)
            default: Default image if not configured

        Returns:
            The docker image name/tag
        """
        # Check project scope first
        if project_path:
            project_image = self.get_setting("docker_image", scope="project", project_path=project_path)
            if project_image:
                return project_image
        # Fall back to global
        return self.get_setting("docker_image", scope="global") or default

    def store_image_schema(self, image_id: str, image_name: str, schema: ImageEnvSchema) -> None:
        """Store the environment schema for a Docker image.
        
        Args:
            image_id: The Docker image ID/hash (e.g., sha256:abc123...)
            image_name: The Docker image name/tag
            schema: The ImageEnvSchema to store
        """
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO image_schemas (image_id, image_name, schema_json, updated_at)
                   VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(image_id) DO UPDATE SET
                       image_name = excluded.image_name,
                       schema_json = excluded.schema_json,
                       updated_at = CURRENT_TIMESTAMP""",
                (image_id, image_name, schema.model_dump_json()),
            )
            conn.commit()

    def get_image_schema(self, image_id: str) -> ImageEnvSchema | None:
        """Get the stored environment schema for a Docker image.
        
        Args:
            image_id: The Docker image ID/hash
            
        Returns:
            The ImageEnvSchema or None if not found
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT schema_json FROM image_schemas WHERE image_id = ?",
                (image_id,),
            ).fetchone()
            if row:
                return ImageEnvSchema.model_validate_json(row[0])
            return None

    def get_image_schema_by_name(self, image_name: str) -> ImageEnvSchema | None:
        """Get the stored environment schema for a Docker image by name.
        
        Looks up the most recent schema for the given image name.
        
        Args:
            image_name: The Docker image name/tag
            
        Returns:
            The ImageEnvSchema or None if not found
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT schema_json FROM image_schemas WHERE image_name = ? ORDER BY updated_at DESC LIMIT 1",
                (image_name,),
            ).fetchone()
            if row:
                return ImageEnvSchema.model_validate_json(row[0])
            return None

    def list_image_schemas(self) -> list[tuple[str, str, str]]:
        """List all stored image schemas.
        
        Returns:
            List of (image_id, image_name, version) tuples
        """
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT image_id, image_name, json_extract(schema_json, '$.version') as version
                   FROM image_schemas ORDER BY image_name"""
            ).fetchall()
            return [(row[0], row[1], row[2]) for row in rows]

    def store_compose_file(self, project_path: Path, compose_yaml: str) -> None:
        """Store the generated compose file for a project.
        
        Args:
            project_path: The project root path
            compose_yaml: The complete docker-compose YAML content
        """
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO compose_files (project_path, compose_yaml, updated_at)
                   VALUES (?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(project_path) DO UPDATE SET
                       compose_yaml = excluded.compose_yaml,
                       updated_at = CURRENT_TIMESTAMP""",
                (str(project_path), compose_yaml),
            )
            conn.commit()

    def get_compose_file(self, project_path: Path) -> str | None:
        """Get the stored compose file for a project.
        
        Args:
            project_path: The project root path
            
        Returns:
            The compose YAML content or None if not found
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT compose_yaml FROM compose_files WHERE project_path = ?",
                (str(project_path),),
            ).fetchone()
            return row[0] if row else None

    def store_bypass_container(
        self, project_path: Path, container_name: str, workspace_name: str
    ) -> None:
        """Store a bypass container for cleanup tracking.
        
        Args:
            project_path: The project root path
            container_name: The Docker container name
            workspace_name: The jj workspace name used
        """
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO bypass_containers 
                (project_path, container_name, workspace_name)
                VALUES (?, ?, ?)
                """,
                (str(project_path), container_name, workspace_name),
            )
            conn.commit()

    def get_bypass_containers(self, project_path: Path) -> list[dict[str, str]]:
        """Get all bypass containers for a project.
        
        Args:
            project_path: The project root path
            
        Returns:
            List of dicts with container_name and workspace_name
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT container_name, workspace_name FROM bypass_containers WHERE project_path = ?",
                (str(project_path),),
            ).fetchall()
            return [
                {"container_name": row[0], "workspace_name": row[1]} for row in rows
            ]

    def remove_bypass_container(self, project_path: Path, container_name: str) -> None:
        """Remove a bypass container from tracking.
        
        Args:
            project_path: The project root path
            container_name: The Docker container name
        """
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM bypass_containers WHERE project_path = ? AND container_name = ?",
                (str(project_path), container_name),
            )
            conn.commit()

    def get_stored_config_schema(self) -> ConfigSchema | None:
        """Get the stored config schema for this database.
        
        Returns:
            The stored ConfigSchema or None if not found
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = '_config_schema' AND scope = 'global'"
            ).fetchone()
            if row:
                return ConfigSchema.model_validate_json(row[0])
            return None

    def store_config_schema(self, schema: ConfigSchema) -> None:
        """Store the config schema.
        
        Args:
            schema: The ConfigSchema to store
        """
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO settings (key, scope, project_path, value, updated_at)
                   VALUES ('_config_schema', 'global', NULL, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(key, scope, project_path) DO UPDATE SET
                       value = excluded.value,
                       updated_at = CURRENT_TIMESTAMP""",
                (schema.model_dump_json(),),
            )
            conn.commit()

    def validate_config_key(self, key: str) -> tuple[bool, str]:
        """Validate a config key against the schema.
        
        Args:
            key: The configuration key to validate
            
        Returns:
            Tuple of (is_valid, message)
        """
        # First check current schema (code)
        if CURRENT_CONFIG_SCHEMA.is_valid_key(key):
            config_key = CURRENT_CONFIG_SCHEMA.get_key(key)
            if config_key:
                return True, f"{config_key.description} (since v{config_key.since_version})"
            return True, ""
        
        # Key not found - get list of valid keys
        valid_keys = CURRENT_CONFIG_SCHEMA.get_valid_keys()
        suggestion = ""
        if valid_keys:
            suggestion = f" Valid keys: {', '.join(valid_keys)}"
        
        return False, f"Unknown configuration key: {key}.{suggestion}"
