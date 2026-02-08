"""Version detection for pi-docker-agent."""

from __future__ import annotations

import os
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from dunamai import Version


def _load_build_version() -> str | None:
    """Load version from build-time generated file."""
    build_version_file = Path(__file__).parent / "__BUILD_VERSION__.py"
    if not build_version_file.exists():
        return None

    spec = spec_from_file_location("__BUILD_VERSION__", build_version_file)
    if spec is None or spec.loader is None:
        return None

    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, "BUILD_VERSION", None)


def get_version() -> str:
    """Get the version string.

    Priority:
    1. __BUILD_VERSION__.py (baked in during package build)
    2. BUILD_VERSION env var
    3. Git detection via dunamai (for development)
    4. Fallback to base version
    """
    # Prefer baked-in build version from file
    baked = _load_build_version()
    if baked:
        return baked

    # Check env var
    build_version = os.environ.get("BUILD_VERSION")
    if build_version:
        return build_version

    # Fallback to runtime git detection
    try:
        version = Version.from_git()
        parts = [version.base]
        if version.commit:
            parts.append(f"+g{version.commit}")
        if version.dirty:
            parts.append(".dirty")
        return "".join(parts)
    except Exception:
        pass

    # Final fallback
    return "0.1.0.dev"


__version__ = get_version()
