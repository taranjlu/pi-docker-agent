# Build the package with version baked in
build:
    uv run python -c "from pi_docker_agent.version import get_version; print(f'BUILD_VERSION = \"{get_version()}\"')" > src/pi_docker_agent/__BUILD_VERSION__.py
    uv build

# Clean build artifacts
clean:
    rm -rf dist/
    rm -f src/pi_docker_agent/__BUILD_VERSION__.py

# Run tests
test:
    uv run pytest
