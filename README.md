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

## Workspace Management

### Workspace Suffix

By default, pda expects workspaces named `{repo_name}_agent`. You can configure the suffix:

```bash
# Use a different suffix (e.g., "ai" instead of "agent")
pda config set workspace_suffix ai

# Now expects workspaces named {repo_name}_ai
```

### Workspace Creation

When running `pda shell` or `pda run` from the default workspace or when there's only one workspace, pda will prompt to create the agent workspace:

```bash
$ pda shell
Not in agent workspace: Current workspace is 'default', expected 'myrepo_agent'

Create the agent workspace now?
Create workspace? [Y/n]: y
Workspace 'myrepo_agent' created
Please change to the new workspace and run the command again
  cd /path/to/repo/workspaces/myrepo_agent
```

To bypass this check (use with caution):

```bash
pda shell --skip-workspace-check
pda run --skip-workspace-check -- ls -la
```

### `pda doctor`

Run health checks on your pda configuration and environment:

```bash
pda doctor
```

Checks include:
- Required commands (docker, git, jj, python, bash)
- Docker daemon connectivity
- Configuration (docker_image, workspace_suffix)
- Docker image availability
- Image schema storage
- Git repository and jj colocation
- Agent workspace existence
- Path mappings
- Host config directory and auth.json

Use `--verbose` to see details for all checks.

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
