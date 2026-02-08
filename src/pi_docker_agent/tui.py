"""TUI interface for pi-docker-agent using textual."""

from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical
from textual.widgets import Footer, Header, Static, Button, Label

from pi_docker_agent import __version__


class AgentList(Static):
    """Widget displaying list of agent containers."""

    def compose(self) -> ComposeResult:
        yield Label("Agent Containers", classes="header")
        yield Static("[dim]No agents running[/]", id="agent-list-content")


class AgentActions(Horizontal):
    """Action buttons for agent management."""

    def compose(self) -> ComposeResult:
        yield Button("Spawn", id="spawn", variant="primary")
        yield Button("Shell", id="shell", variant="default")
        yield Button("Stop", id="stop", variant="warning")
        yield Button("Remove", id="remove", variant="error")


class AgentDetail(Static):
    """Widget showing details of selected agent."""

    def compose(self) -> ComposeResult:
        yield Label("Agent Details", classes="header")
        yield Static("[dim]Select an agent to view details[/]", id="agent-detail-content")


class PiDockerTUI(App):
    """Textual TUI for managing pi-docker-agent containers.

    TODO: This TUI is a work in progress. Use the CLI (`pda`) for full functionality.
    """

    CSS = """
    Screen {
        layout: grid;
        grid-size: 2 3;
        grid-columns: 2fr 1fr;
        grid-rows: auto 1fr auto;
    }

    Header {
        column-span: 2;
    }

    Footer {
        column-span: 2;
    }

    AgentList {
        column-span: 1;
        row: 1;
    }

    AgentDetail {
        column-span: 1;
        row: 1;
    }

    AgentActions {
        column-span: 2;
        row: 2;
        height: auto;
        align: center middle;
    }

    .header {
        text-style: bold;
        margin-bottom: 1;
    }

    Button {
        margin: 1 2;
    }
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("s", "spawn", "Spawn"),
        ("enter", "shell", "Shell"),
        ("d", "toggle_dark", "Toggle dark mode"),
    ]

    TITLE = f"pda - Pi Docker Agent v{__version__} [TODO: WIP]"

    def compose(self) -> ComposeResult:
        yield Header()
        yield AgentList()
        yield AgentDetail()
        yield AgentActions()
        yield Footer()

    def action_toggle_dark(self) -> None:
        """Toggle dark mode."""
        self.dark = not self.dark

    def action_spawn(self) -> None:
        """Spawn a new agent."""
        self.query_one("#agent-list-content", Static).update(
            "[yellow]TODO: Spawn dialog[/]"
        )

    def action_shell(self) -> None:
        """Open shell in selected agent."""
        self.query_one("#agent-detail-content", Static).update(
            "[yellow]TODO: Shell connection[/]"
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        """Handle button presses."""
        button_id = event.button.id
        if button_id == "spawn":
            self.action_spawn()
        elif button_id == "shell":
            self.action_shell()
        elif button_id == "stop":
            self.query_one("#agent-detail-content", Static).update(
                "[yellow]TODO: Stop agent[/]"
            )
        elif button_id == "remove":
            self.query_one("#agent-detail-content", Static).update(
                "[yellow]TODO: Remove agent[/]"
            )


def main() -> None:
    """Entry point for the TUI."""
    app = PiDockerTUI()
    app.run()


if __name__ == "__main__":
    main()
