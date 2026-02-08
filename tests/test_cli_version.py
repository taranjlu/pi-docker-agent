"""Tests for version detection."""

from __future__ import annotations

from io import StringIO
from unittest.mock import patch

import pytest
from rich.console import Console

from pi_docker_agent import __version__
from pi_docker_agent.cli import app
from pi_docker_agent.version import get_version


class TestVersionDetection:
    """Tests for version detection logic."""

    def test_version_string_exists(self) -> None:
        """Should have a version string."""
        assert __version__
        assert isinstance(__version__, str)

    def test_version_uses_build_file(self, tmp_path, monkeypatch) -> None:
        """Should prefer __BUILD_VERSION__.py file."""
        # Create a temp build version file
        build_file = tmp_path / "__BUILD_VERSION__.py"
        build_file.write_text('BUILD_VERSION = "2.0.0+gxyz789"')

        # Patch the path lookup
        import pi_docker_agent.version as v
        original_load = v._load_build_version

        def mock_load():
            from importlib.util import module_from_spec, spec_from_file_location
            spec = spec_from_file_location("__BUILD_VERSION__", build_file)
            if spec is None or spec.loader is None:
                return None
            module = module_from_spec(spec)
            spec.loader.exec_module(module)
            return getattr(module, "BUILD_VERSION", None)

        monkeypatch.setattr(v, "_load_build_version", mock_load)
        assert v.get_version() == "2.0.0+gxyz789"

    def test_version_uses_build_env(self) -> None:
        """Should prefer BUILD_VERSION env var."""
        with patch.dict("os.environ", {"BUILD_VERSION": "1.2.3+gabc123"}):
            assert get_version() == "1.2.3+gabc123"

    def test_version_fallback_without_git(self) -> None:
        """Should fallback when not in git repo and no BUILD_VERSION."""
        with patch.dict("os.environ", {}, clear=True):
            with patch("pi_docker_agent.version.Version.from_git", side_effect=Exception("no git")):
                version = get_version()
                assert version == "0.1.0.dev"


class TestVersionFlag:
    """Tests for the --version flag."""

    def test_version_flag_exits_zero(self) -> None:
        """--version flag should exit with code 0."""
        from pi_docker_agent import cli
        old_console = cli.console
        cli.console = Console(file=StringIO(), force_terminal=False)

        try:
            with pytest.raises(SystemExit) as exc_info:
                app(["--version"])
            assert exc_info.value.code == 0
        finally:
            cli.console = old_console
