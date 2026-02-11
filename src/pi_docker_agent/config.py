"""Configuration management for pda using SQLite."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from platformdirs import user_data_dir

Mode = Literal["rw", "ro"]
Scope = Literal["global", "project"]


@dataclass
class PathMapping:
    """Represents a path mapping configuration."""

    id: int
    local_path: Path
    container_path: Path | None
    mode: Mode
    scope: Scope
    created_at: datetime


class ConfigDB:
    """SQLite-backed configuration database."""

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
        self._init_db()

    def _init_db(self) -> None:
        """Initialize the database schema."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS path_mappings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    local_path TEXT NOT NULL UNIQUE,
                    container_path TEXT,
                    mode TEXT DEFAULT 'rw' CHECK (mode IN ('rw', 'ro')),
                    scope TEXT DEFAULT 'project' CHECK (scope IN ('global', 'project')),
                    project_path TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()

    def add_path(
        self,
        local_path: Path,
        container_path: Path | None = None,
        mode: Mode = "rw",
        scope: Scope = "project",
        project_path: Path | None = None,
    ) -> int:
        """Add a path mapping.

        Args:
            local_path: Path on the host to map
            container_path: Path in container (None = auto-generate based on local_path name)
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

        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute(
                """
                INSERT INTO path_mappings (local_path, container_path, mode, scope, project_path)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(local_path) DO UPDATE SET
                    container_path = excluded.container_path,
                    mode = excluded.mode,
                    scope = excluded.scope,
                    project_path = excluded.project_path
                """,
                (
                    str(local_path),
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
        with sqlite3.connect(self.db_path) as conn:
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
        query = "SELECT id, local_path, container_path, mode, scope, created_at FROM path_mappings"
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

        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(query, params).fetchall()

        return [
            PathMapping(
                id=row["id"],
                local_path=Path(row["local_path"]),
                container_path=Path(row["container_path"]) if row["container_path"] else None,
                mode=row["mode"],  # type: ignore
                scope=row["scope"],  # type: ignore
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

    def get_path_by_id(self, mapping_id: int) -> PathMapping | None:
        """Get a single path mapping by ID.

        Args:
            mapping_id: The ID to look up

        Returns:
            The path mapping or None if not found
        """
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                """SELECT id, local_path, container_path, mode, scope, created_at
                   FROM path_mappings WHERE id = ?""",
                (mapping_id,),
            ).fetchone()

        if row is None:
            return None

        return PathMapping(
            id=row["id"],
            local_path=Path(row["local_path"]),
            container_path=Path(row["container_path"]) if row["container_path"] else None,
            mode=row["mode"],  # type: ignore
            scope=row["scope"],  # type: ignore
            created_at=datetime.fromisoformat(row["created_at"]),
        )
