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

# =============================================================================
# Docker Commands
# =============================================================================

# Build the Docker image
docker-build:
    cd docker && docker build -t pi-agent-base .

# Start the container in detached mode
docker-start:
    cd docker && docker compose up -d --no-build

# Stop the container
docker-stop:
    cd docker && docker compose down

# Access the container shell
docker-shell:
    cd docker && docker compose exec pi-agent bash

# Run environment tests in container
docker-test:
    cd docker && docker compose exec pi-agent bash -c "/workspace/test-environment.sh"

# Show container logs
docker-logs:
    cd docker && docker compose logs -f

# Clean up unused Docker images and containers
docker-clean:
    docker system prune -f
    docker volume prune -f
