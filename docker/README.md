# Pi Mono Docker Workspace

This repository contains a Docker-based sandboxed workspace environment for running pi-mono agents.

## Features

- **Arch Linux base** with AUR support for maximum software availability
- **Multi-package manager support**: Linuxbrew, Nix, Flatpak, Snap, and AppImageLauncher
- **Modern version management**: mise for shell-based tool management
- **Node.js, uv, and jj** installed via mise
- **pi-mono** installed globally
- **Shared workspace** between host and container via bind mount
- **Pre-configured credentials** support for pi and future AWS integration

## Quick Start

1. Build the image:
   ```bash
   docker-compose build
   ```

2. Start the container:
   ```bash
   docker-compose up -d
   ```

3. Access the container:
   ```bash
   docker-compose exec pi-workspace bash
   ```

## Directory Structure

```
.
├── Dockerfile              # Container definition
├── docker-compose.yml      # Container orchestration
├── .dockerignore          # Build optimization
├── workspace/             # Shared workspace (bind mounted)
├── pi-config/             # pi configuration (read-only)
└── pi-credentials/        # pi credentials (read-only)
```

## Usage Notes

- The container runs with `SYS_ADMIN` capabilities for package manager functionality
- All package managers are pre-configured and ready to use
- `mise` is the preferred tool manager - use `mise exec --` to run tools
- Workspace directory is shared with host for easy file access
- Credentials directories are mounted read-only for security

## Adding AWS Credentials

When ready to add AWS credentials, place them in the `pi-credentials/` directory. The container will mount them automatically at `/home/pi/.pi/`.