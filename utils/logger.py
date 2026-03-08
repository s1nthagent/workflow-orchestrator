"""
Rich-based logger with beautiful terminal output.
Provides structured logging with panels, progress indicators, and color-coded levels.
"""
import logging
from rich.console import Console
from rich.logging import RichHandler
from rich.panel import Panel
from rich.text import Text
from rich.theme import Theme

# Shared console instance with custom theme
custom_theme = Theme({
    "info": "bold cyan",
    "success": "bold green",
    "warning": "bold yellow",
    "error": "bold red",
    "agent": "bold magenta",
    "task": "bold blue",
    "highlight": "bold white on dark_blue",
})

console = Console(theme=custom_theme)


def get_logger(name: str) -> logging.Logger:
    """Get a configured logger that renders via Rich."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(message)s",
        datefmt="[%X]",
        handlers=[
            RichHandler(
                console=console,
                rich_tracebacks=True,
                markup=True,
                show_path=False,
            )
        ],
        force=True,
    )
    logger = logging.getLogger(name)
    return logger


def print_banner(title: str, subtitle: str = "") -> None:
    """Print a styled banner panel."""
    content = Text()
    content.append(title, style="bold white")
    if subtitle:
        content.append(f"\n{subtitle}", style="dim")
    console.print(Panel(content, border_style="cyan", padding=(1, 4)))


def print_workflow_start(workflow_name: str, variables: dict) -> None:
    """Print a workflow start notification."""
    lines = [f"[bold cyan]Workflow:[/] {workflow_name}"]
    if variables:
        for k, v in variables.items():
            lines.append(f"[dim]  {k}:[/] {v}")
    console.print(Panel("\n".join(lines), title="🚀 Starting Workflow", border_style="green"))


def print_task_start(task_id: str, agent_id: str) -> None:
    """Print task execution start."""
    console.print(f"\n[task]▶ Task:[/] [bold]{task_id}[/] → [agent]@{agent_id}[/]")


def print_task_complete(task_id: str, output_preview: str = "") -> None:
    """Print task completion."""
    preview = output_preview[:200] + "..." if len(output_preview) > 200 else output_preview
    console.print(f"[success]✓ Task complete:[/] [bold]{task_id}[/]")
    if preview:
        console.print(f"  [dim]{preview}[/]")


def print_error(msg: str, exc: Exception | None = None) -> None:
    """Print an error message."""
    console.print(f"[error]✗ Error:[/] {msg}")
    if exc:
        console.print(f"  [dim]{type(exc).__name__}: {exc}[/]")


def print_success(msg: str) -> None:
    """Print a success message."""
    console.print(f"[success]✓ {msg}[/]")


def print_warning(msg: str) -> None:
    """Print a warning message."""
    console.print(f"[warning]⚠ {msg}[/]")
