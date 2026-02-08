# pda - Pi Docker Agent

Personal Digital Assistant for managing pi-coding-agent containers.

## Installation

```bash
cd pi_docker_agent
uv sync
```

## Usage

### CLI

```bash
# Show help
uv run pda --help

# Spawn a new agent
uv run pda spawn my-agent --workspace ./workspaces/my-agent

# List agents
uv run pda list

# Open shell in agent
uv run pda shell my-agent

# View logs
uv run pda logs my-agent --follow

# Stop agent
uv run pda stop my-agent

# Remove agent
uv run pda rm my-agent --force
```

### TUI

```bash
uv run pda-tui
```

Key bindings:
- `q` - Quit
- `s` - Spawn new agent
- `Enter` - Open shell
- `d` - Toggle dark mode

## Development

```bash
# Run tests
uv run pytest

# Type check
uv run mypy src/pi_docker_agent
```
