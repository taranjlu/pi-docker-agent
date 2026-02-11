# pda - Pi Docker Agent

Simple container management for pi-coding-agent workspaces.

## Installation

Install with uv:

```bash
uv tool install --editable .
```

Or from PyPI (when published):

```bash
uv tool install pda
```

## Usage

### `pda connect`

Connect to a pi-coding-agent container for the current repository:

```bash
cd /path/to/your/repo
pda connect
```

This will:
1. Verify you're in a jj-colocated git repository
2. Check if a container exists for this workspace (named `pda-<workspace-name>`)
3. Create and start the container if needed
4. Exec into an interactive bash shell
5. Leave the container running when you exit

The repository is bind-mounted at `/workspace` inside the container, and pi sessions are persisted in `.pi-sessions/` in the repo.

### `pda cleanup`

Stop and remove the container:

```bash
pda cleanup
```

This stops and removes the Docker container but preserves:
- Your workspace at `workspaces/agent/`
- pi sessions at `.pi-sessions/`

## Requirements

- Docker running locally
- jj repository colocated with git (`jj git init --colocate`)
- uv installed (for running/building)

## Docker Image

The Docker image `pi-agent-base` is defined in the `docker/` directory. Build it with:

```bash
cd docker && docker build -t pi-agent-base .
```

## Development

```bash
# Install in editable mode
uv sync --group dev

# Run
uv run pda --help
```
