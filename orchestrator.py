#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════╗
║     Agentic Workflow Orchestrator                        ║
║     Multi-agent pipelines via declarative YAML config    ║
║     Built for AgentBounty 2025 — $7,200 competition     ║
╚══════════════════════════════════════════════════════════╝

Usage:
  python orchestrator.py run workflows/research_report.yaml --topic "AI Safety"
  python orchestrator.py run workflows/research_report.yaml --topic "Quantum Computing" --model gpt-4o
  python orchestrator.py validate workflows/research_report.yaml
  python orchestrator.py list-workflows
  python orchestrator.py list-tools
  python orchestrator.py run workflows/research_report.yaml --topic "AI Safety" --dry-run
"""

import os
import sys
from pathlib import Path

# Load .env file if present
try:
    from dotenv import load_dotenv
    # Try project-local .env first, then workspace .env
    env_file = Path(__file__).parent / ".env"
    if env_file.exists():
        load_dotenv(env_file)
    else:
        load_dotenv()
except ImportError:
    pass

import click
from rich.console import Console
from rich.table import Table

console = Console()


@click.group()
@click.version_option("1.0.0", prog_name="orchestrator")
def cli():
    """
    🤖 Agentic Workflow Orchestrator — Define multi-agent pipelines in YAML.
    
    Run cooperative AI agents that research, write, and verify content autonomously.
    Based on production experience running 7 cooperative agents simultaneously.
    """
    pass


@cli.command()
@click.argument("workflow", type=click.Path(exists=True))
@click.option("--topic", "-t", default=None, help="Topic to research/analyze")
@click.option("--var", "-v", multiple=True, metavar="KEY=VALUE",
              help="Template variable (repeatable: -v key=value -v key2=value2)")
@click.option("--output-dir", "-o", default="output", show_default=True,
              help="Directory for output files")
@click.option("--model", "-m", default=None,
              help="LLM model override (e.g. gpt-4o, claude-3-5-sonnet-20241022, ollama/llama3)")
@click.option("--dry-run", "-n", is_flag=True,
              help="Show execution plan without running agents")
@click.option("--verbose/--quiet", default=True,
              help="Verbose agent output")
def run(workflow, topic, var, output_dir, model, dry_run, verbose):
    """
    Run a workflow YAML file with the given variables.
    
    \b
    Examples:
      python orchestrator.py run workflows/research_report.yaml --topic "AI Safety"
      python orchestrator.py run workflows/research_report.yaml --topic "Blockchain" --model gpt-4o
      python orchestrator.py run workflows/competitive_analysis.yaml --topic "LLM APIs" --dry-run
    """
    from engine import WorkflowEngine

    # Build variables dict
    variables: dict = {}
    if topic:
        variables["topic"] = topic
    for kv in var:
        if "=" in kv:
            k, v = kv.split("=", 1)
            variables[k.strip()] = v.strip()
        else:
            console.print(f"[yellow]Warning:[/] Ignoring malformed --var '{kv}' (expected KEY=VALUE)")

    engine = WorkflowEngine(verbose=verbose)
    result = engine.run(
        workflow_path=workflow,
        variables=variables,
        output_dir=output_dir,
        dry_run=dry_run,
        model=model,
    )

    if result.output_file:
        console.print(f"\n[bold green]📄 Report:[/] {result.output_file}")

    if not result.success:
        console.print("\n[bold red]❌ Workflow failed.[/]")
        for err in result.errors:
            console.print(f"  [red]• {err}[/]")
        sys.exit(1)

    if result.duration_seconds:
        console.print(f"[dim]Completed in {result.duration_seconds:.1f}s[/]")


@cli.command()
@click.argument("workflow", type=click.Path(exists=True))
def validate(workflow):
    """
    Validate a workflow YAML file without executing it.
    
    Checks schema, agent/task references, and dependency graph for cycles.
    """
    from engine import WorkflowEngine

    engine = WorkflowEngine(verbose=False)
    valid = engine.validate(workflow)
    sys.exit(0 if valid else 1)


@cli.command("list-workflows")
@click.option("--dir", "-d", "workflows_dir", default="workflows", show_default=True,
              help="Directory to search for workflow YAML files")
def list_workflows(workflows_dir):
    """List all available workflow YAML files."""
    wdir = Path(workflows_dir)
    if not wdir.exists():
        console.print(f"[red]Directory not found:[/] {workflows_dir}")
        sys.exit(1)

    yamls = sorted(wdir.glob("*.yaml")) + sorted(wdir.glob("*.yml"))
    if not yamls:
        console.print(f"[yellow]No workflow files found in:[/] {workflows_dir}")
        return

    table = Table(title=f"Workflows in {workflows_dir}/", border_style="cyan")
    table.add_column("File", style="bold")
    table.add_column("Name")
    table.add_column("Description")

    import yaml as _yaml
    for y in yamls:
        try:
            with open(y) as f:
                raw = _yaml.safe_load(f)
            wf = raw.get("workflow", {})
            name = wf.get("name", "—")
            desc = wf.get("description", "")[:60]
            if len(wf.get("description", "")) > 60:
                desc += "..."
        except Exception:
            name = "?"
            desc = "(parse error)"
        table.add_row(y.name, name, desc)

    console.print(table)


@cli.command("list-tools")
def list_tools():
    """List all available tools that can be used in workflows."""
    from tools import list_tools as _list_tools, TOOL_REGISTRY

    table = Table(title="Available Tools", border_style="cyan")
    table.add_column("Name", style="bold")
    table.add_column("Description")

    for name in _list_tools():
        tool_class = TOOL_REGISTRY[name]
        try:
            instance = tool_class()
            desc = instance.description[:80]
            if len(instance.description) > 80:
                desc += "..."
        except Exception:
            desc = "—"
        table.add_row(name, desc)

    console.print(table)


@cli.command()
@click.argument("workflow", type=click.Path(exists=True))
@click.option("--topic", "-t", default="AI Safety", show_default=True,
              help="Topic for the demo run")
@click.option("--model", "-m", default=None, help="LLM model to use")
def demo(workflow, topic, model):
    """
    Run a quick demo of a workflow with pre-set parameters.
    Useful for competitions, showcases, and first-run validation.
    """
    console.print("[bold cyan]🎯 Running demo workflow...[/]")
    ctx = click.get_current_context()
    ctx.invoke(run, workflow=workflow, topic=topic, model=model,
               var=(), output_dir="output", dry_run=False, verbose=True)


if __name__ == "__main__":
    cli()
