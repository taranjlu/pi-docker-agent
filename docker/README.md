# Pi Docker Agent Base Image

This directory contains the Docker-based sandboxed workspace environment for running pi-coding-agent containers.

## Features

- **Arch Linux base** with AUR support for maximum software availability
- **Multi-package manager support**: Linuxbrew, Nix, Flatpak, Snap, and AppImageLauncher
- **Modern version management**: mise for shell-based tool management
- **Node.js, uv, and jj** installed via mise
- **pi-coding-agent** installed globally
- **Shared workspace** between host and container via bind mount
- **Pre-configured credentials** support for pi

## Quick Start

From the repo root, use the justfile commands:

```bash
# Build the image
just docker-build

# Start the container
just docker-start

# Access the container
just docker-shell

# Stop the container
just docker-stop

# View logs
just docker-logs

# Run environment tests
just docker-test

# Clean up Docker resources
just docker-clean
```

## Directory Structure

```
docker/
├── Dockerfile              # Container definition
├── docker-compose.yml      # Container orchestration
├── .dockerignore          # Build optimization
├── config/                # Configuration files
│   ├── bash/.bashrc      # Shell configuration
│   ├── git/gitconfig     # Git configuration
│   ├── jj/config.toml    # Jujutsu VCS configuration
│   └── pi/agent/         # pi agent configuration
├── scripts/
│   └── entrypoint.sh     # Container entrypoint
└── workspace/            # Shared workspace (bind mounted)
```

## Usage Notes

- The container runs with `SYS_ADMIN` capabilities for package manager functionality
- All package managers are pre-configured and ready to use
- `mise` is the preferred tool manager - use `mise exec --` to run tools
- Workspace directory is shared with host for easy file access
- pi config directory is mounted at `/home/pi/.config/pi/agent/`

## pi-coding-agent

The pi-coding-agent is installed globally via npm and available as the `pi` command inside the container.
