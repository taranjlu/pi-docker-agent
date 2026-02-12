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

### `pda shell`

Open an interactive shell in the pi-coding-agent container:

```bash
cd /path/to/your/repo
pda shell
```

This will:
1. Verify you're in a jj-colocated git repository
2. Check if a container exists for this workspace (named `pda-<workspace-name>`)
3. Create and start the container if needed
4. Exec into an interactive bash shell
5. Leave the container running when you exit

The repository is bind-mounted at `/workspace` inside the container.

### `pda run`

Run a command in the container and exit (container stays running):

```bash
# Run a single command
pda run -- ls -la

# Run multiple commands
pda run -- bash -c "echo hello && python --version"
```

Useful for one-off commands without opening an interactive shell.

### `pda connect` (deprecated)

`pda connect` is deprecated and will be removed in a future version. Use `pda shell` instead.

### `pda cleanup`

Stop and remove the container:

```bash
pda cleanup
```

This stops and removes the Docker container but preserves:
- Your workspace at `workspaces/agent/`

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
