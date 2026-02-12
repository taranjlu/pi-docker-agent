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
- Your workspace at `{repo_name}_agent/`

If you have containers created with `--skip-workspace-check`, you'll be prompted to clean those up as well.

## Workspace Management

### Workspace Suffix

By default, pda expects workspaces named `{repo_name}_agent`. You can configure the suffix:

```bash
# Use a different suffix (e.g., "ai" instead of "agent")
pda config set workspace_suffix ai

# Now expects workspaces named {repo_name}_ai
```

### Workspace Creation

When the agent workspace doesn't exist and you're in the default workspace (or there's only one workspace), pda will prompt to create it:

```bash
$ pda shell
Agent workspace not found: myrepo_agent

Create the agent workspace now?
Create workspace? [Y/n]: y
Workspace 'myrepo_agent' created
```

### Using from Any Workspace

You can run `pda shell` or `pda run` from any workspace within the repository. If the agent workspace exists, pda will connect to that workspace's container even if you're currently in a different workspace:

```bash
$ cd /path/to/repo                    # in default workspace
$ pda shell                           # connects to myrepo_agent container
Warning: Connecting to 'myrepo_agent' from 'default'
...

$ cd /path/to/repo/workspaces/other   # in another workspace  
$ pda shell                           # still connects to myrepo_agent container
Warning: Connecting to 'myrepo_agent' from 'other'
...
```

To use the current workspace regardless of the expected agent workspace:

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
