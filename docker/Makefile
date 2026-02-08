.PHONY: build run start stop shell test clean

# Build the Docker image
build:
	docker build -t pi-agent-base .

# Start the container in detached mode
start:
	docker compose up -d --no-build

# Stop the container
stop:
	docker compose down

# Access the container shell
shell:
	docker compose exec pi-agent bash

# Run environment tests
test:
	docker compose exec pi-agent bash -c "/workspace/test-environment.sh"

# Clean up unused images and containers
clean:
	docker system prune -f
	docker volume prune -f

# Show container logs
logs:
	docker compose logs -f
