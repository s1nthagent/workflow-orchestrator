"""
Core Workflow Engine — Parses YAML, builds CrewAI crews, executes with retry logic.
This is the heart of the orchestrator.
"""
from __future__ import annotations

import os
import sys
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from .schema import (
    AgentConfig,
    TaskConfig,
    WorkflowDefinition,
    topological_sort,
)
from utils.logger import (
    console,
    get_logger,
    print_banner,
    print_error,
    print_success,
    print_task_complete,
    print_task_start,
    print_warning,
    print_workflow_start,
)
from utils.retry import RetryConfig
from utils.template import render_dict, render_template

logger = get_logger(__name__)


@dataclass
class ExecutionResult:
    """Result of a workflow execution."""
    success: bool
    workflow_name: str
    output: str = ""
    output_file: Optional[str] = None
    task_results: Dict[str, str] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    duration_seconds: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


class WorkflowEngine:
    """
    Parses YAML workflow definitions and executes them using CrewAI.
    
    Key responsibilities:
    - YAML loading and validation
    - Variable substitution via Jinja2
    - Dependency graph resolution (topological sort)
    - Agent and task construction
    - Crew execution with retry logic
    - Result aggregation and output formatting
    """

    def __init__(self, verbose: bool = True):
        self.verbose = verbose
        self._workflow: Optional[WorkflowDefinition] = None

    # ─────────────────────────────── Public API ─────────────────────────────

    def run(
        self,
        workflow_path: str,
        variables: Dict[str, Any] = None,
        output_dir: str = "output",
        dry_run: bool = False,
        model: Optional[str] = None,
    ) -> ExecutionResult:
        """
        Load a workflow YAML and execute it end-to-end.
        
        Args:
            workflow_path: Path to workflow YAML file
            variables: Template variables (e.g. {"topic": "AI Safety"})
            output_dir: Directory for output files
            dry_run: Validate and show plan without executing
            model: Override the LLM model from workflow config
        
        Returns:
            ExecutionResult with success status, output, and metadata
        """
        start_time = time.time()
        variables = variables or {}

        print_banner(
            "🤖 Agentic Workflow Orchestrator",
            "Multi-agent pipeline powered by CrewAI",
        )

        # 1. Load and validate
        try:
            workflow_def = self._load_workflow(workflow_path)
        except Exception as e:
            print_error(f"Failed to load workflow: {workflow_path}", e)
            return ExecutionResult(
                success=False,
                workflow_name=workflow_path,
                errors=[str(e)],
            )

        # 2. Apply variable overrides (model, etc.)
        if model:
            workflow_def.config.llm.model = model
            logger.info(f"Model override: {model}")

        # 3. Render template variables
        rendered_def = self._render_variables(workflow_def, variables)

        print_workflow_start(rendered_def.workflow.name, variables)

        if dry_run:
            return self._dry_run(rendered_def)

        # 4. Configure LLM environment
        self._configure_llm(rendered_def.config.llm.model)

        # 5. Execute
        try:
            result = self._execute_workflow(rendered_def, variables, output_dir)
        except Exception as e:
            tb = traceback.format_exc()
            print_error(f"Workflow execution failed", e)
            logger.debug(tb)
            return ExecutionResult(
                success=False,
                workflow_name=rendered_def.workflow.name,
                errors=[str(e)],
                duration_seconds=time.time() - start_time,
            )

        result.duration_seconds = time.time() - start_time
        console.print(f"\n[bold green]✅ Workflow completed in {result.duration_seconds:.1f}s[/]")
        return result

    def validate(self, workflow_path: str) -> bool:
        """Validate a workflow YAML without executing."""
        try:
            self._load_workflow(workflow_path)
            print_success(f"Workflow valid: {workflow_path}")
            return True
        except Exception as e:
            print_error(f"Validation failed: {workflow_path}", e)
            return False

    # ─────────────────────────────── Loading ────────────────────────────────

    def _load_workflow(self, path: str) -> WorkflowDefinition:
        """Load and validate a YAML workflow file."""
        workflow_path = Path(path)
        if not workflow_path.exists():
            raise FileNotFoundError(f"Workflow file not found: {path}")

        with open(workflow_path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f)

        if not isinstance(raw, dict):
            raise ValueError("Workflow YAML must be a mapping at the top level")

        # Flatten structure: YAML has top-level keys matching model fields
        workflow_data = {
            "workflow": raw.get("workflow", {}),
            "config": raw.get("config", {}),
            "agents": raw.get("agents", []),
            "tasks": raw.get("tasks", []),
            "output": raw.get("output", {}),
        }

        definition = WorkflowDefinition(**workflow_data)
        logger.info(
            f"Loaded workflow: [bold]{definition.workflow.name}[/] "
            f"({len(definition.agents)} agents, {len(definition.tasks)} tasks)"
        )
        return definition

    def _render_variables(
        self, definition: WorkflowDefinition, variables: Dict[str, Any]
    ) -> WorkflowDefinition:
        """Render Jinja2/Python template variables throughout the workflow."""
        if not variables:
            return definition

        # Convert to dict, render, then reconstruct
        raw = definition.model_dump()
        rendered = render_dict(raw, variables)
        return WorkflowDefinition(**rendered)

    # ───────────────────────────── Execution ────────────────────────────────

    def _execute_workflow(
        self,
        definition: WorkflowDefinition,
        variables: Dict[str, Any],
        output_dir: str,
    ) -> ExecutionResult:
        """Build the CrewAI crew and execute the workflow."""
        from crewai import Agent, Task, Crew, Process
        from tools import get_tool

        config = definition.config
        retry = RetryConfig(
            max_attempts=config.retry_attempts,
            base_delay=config.retry_delay,
        )

        # ── Build agents ──
        console.print("\n[bold cyan]Building agents...[/]")
        crewai_agents: Dict[str, Agent] = {}

        for agent_cfg in definition.agents:
            agent_llm_config = agent_cfg.llm or config.llm
            llm = self._build_llm(agent_llm_config)

            # Instantiate tools for this agent
            agent_tools = []
            for tool_name in agent_cfg.tools:
                try:
                    agent_tools.append(get_tool(tool_name))
                except ValueError as e:
                    print_warning(f"Agent '{agent_cfg.id}': {e}")

            crewai_agent = Agent(
                role=agent_cfg.role,
                goal=agent_cfg.goal,
                backstory=agent_cfg.backstory,
                tools=agent_tools,
                llm=llm,
                verbose=agent_cfg.verbose and self.verbose,
                allow_delegation=agent_cfg.allow_delegation,
                max_iter=agent_cfg.max_iter,
            )
            crewai_agents[agent_cfg.id] = crewai_agent
            console.print(f"  [green]✓[/] Agent: [bold]{agent_cfg.role}[/] (@{agent_cfg.id})")

        # ── Build tasks in dependency order ──
        console.print("\n[bold cyan]Building task pipeline...[/]")
        ordered_tasks = topological_sort(definition.tasks)
        crewai_tasks: Dict[str, Task] = {}

        for task_cfg in ordered_tasks:
            agent = crewai_agents[task_cfg.agent]

            # Resolve context (previous tasks this one depends on)
            context_tasks = [
                crewai_tasks[dep_id]
                for dep_id in task_cfg.depends_on
                if dep_id in crewai_tasks
            ]

            task_kwargs = dict(
                description=task_cfg.description,
                expected_output=task_cfg.expected_output,
                agent=agent,
            )
            if context_tasks:
                task_kwargs["context"] = context_tasks

            crewai_task = Task(**task_kwargs)
            crewai_tasks[task_cfg.id] = crewai_task
            deps = f" ← [{', '.join(task_cfg.depends_on)}]" if task_cfg.depends_on else ""
            console.print(f"  [green]✓[/] Task: [bold]{task_cfg.id}[/]{deps}")

        # ── Assemble crew ──
        process = (
            Process.sequential
            if config.process == "sequential"
            else Process.hierarchical
        )

        crew = Crew(
            agents=list(crewai_agents.values()),
            tasks=list(crewai_tasks.values()),
            process=process,
            verbose=self.verbose,
            memory=config.memory,
        )

        # ── Execute with retry ──
        console.print("\n[bold green]🚀 Launching crew...[/]")
        console.rule()

        def _run_crew():
            return crew.kickoff()

        crew_result = retry.execute(_run_crew)

        # ── Aggregate results ──
        raw_output = self._extract_output(crew_result)
        task_outputs = self._extract_task_outputs(crew_result, list(crewai_tasks.keys()))

        # ── Save to file ──
        output_file = self._save_output(
            raw_output=raw_output,
            task_outputs=task_outputs,
            definition=definition,
            variables=variables,
            output_dir=output_dir,
        )

        return ExecutionResult(
            success=True,
            workflow_name=definition.workflow.name,
            output=raw_output,
            output_file=str(output_file) if output_file else None,
            task_results=task_outputs,
            metadata={
                "workflow": definition.workflow.name,
                "variables": variables,
                "agents": [a.id for a in definition.agents],
                "tasks": [t.id for t in definition.tasks],
                "model": config.llm.model,
                "process": config.process,
            },
        )

    # ─────────────────────────── LLM Construction ───────────────────────────

    def _configure_llm(self, model: str) -> None:
        """Set up environment for the chosen LLM provider."""
        if model.startswith("gpt") or model.startswith("o1") or model.startswith("o3"):
            api_key = os.getenv("OPENAI_API_KEY")
            if not api_key:
                raise EnvironmentError(
                    "OPENAI_API_KEY not set. Set it in .env or environment.\n"
                    "  export OPENAI_API_KEY=sk-..."
                )
        elif model.startswith("claude"):
            api_key = os.getenv("ANTHROPIC_API_KEY")
            if not api_key:
                raise EnvironmentError(
                    "ANTHROPIC_API_KEY not set. Set it in .env or environment.\n"
                    "  export ANTHROPIC_API_KEY=sk-ant-..."
                )
        elif model.startswith("ollama/"):
            # Local Ollama — no API key needed
            ollama_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
            os.environ.setdefault("OPENAI_API_BASE", f"{ollama_url}/v1")
            os.environ.setdefault("OPENAI_API_KEY", "ollama")

    def _build_llm(self, llm_config):
        """Build an LLM instance for an agent."""
        model = llm_config.model
        temperature = llm_config.temperature

        try:
            if model.startswith("gpt") or model.startswith("o1") or model.startswith("o3"):
                from langchain_openai import ChatOpenAI
                kwargs = dict(model=model, temperature=temperature)
                if llm_config.max_tokens:
                    kwargs["max_tokens"] = llm_config.max_tokens
                if llm_config.api_base:
                    kwargs["base_url"] = llm_config.api_base
                return ChatOpenAI(**kwargs)

            elif model.startswith("claude"):
                from langchain_anthropic import ChatAnthropic
                return ChatAnthropic(
                    model=model,
                    temperature=temperature,
                    max_tokens=llm_config.max_tokens or 4096,
                )

            elif model.startswith("ollama/"):
                from langchain_community.chat_models import ChatOllama
                model_name = model.split("/", 1)[1]
                base_url = llm_config.api_base or os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
                return ChatOllama(model=model_name, base_url=base_url, temperature=temperature)

            else:
                # Generic OpenAI-compatible (works with OpenRouter, LM Studio, etc.)
                from langchain_openai import ChatOpenAI
                return ChatOpenAI(
                    model=model,
                    temperature=temperature,
                    base_url=llm_config.api_base,
                )

        except ImportError as e:
            raise ImportError(
                f"LLM provider not installed for model '{model}': {e}\n"
                f"Run: pip install -r requirements.txt"
            )

    # ──────────────────────────── Output Handling ───────────────────────────

    def _extract_output(self, crew_result) -> str:
        """Extract the final string output from a CrewAI result."""
        if hasattr(crew_result, "raw"):
            return crew_result.raw or str(crew_result)
        if hasattr(crew_result, "output"):
            return crew_result.output or str(crew_result)
        return str(crew_result)

    def _extract_task_outputs(self, crew_result, task_ids: List[str]) -> Dict[str, str]:
        """Extract per-task outputs if available."""
        outputs = {}
        if hasattr(crew_result, "tasks_output"):
            for i, task_output in enumerate(crew_result.tasks_output):
                key = task_ids[i] if i < len(task_ids) else f"task_{i}"
                raw = getattr(task_output, "raw", None) or str(task_output)
                outputs[key] = raw
        return outputs

    def _save_output(
        self,
        raw_output: str,
        task_outputs: Dict[str, str],
        definition: WorkflowDefinition,
        variables: Dict[str, Any],
        output_dir: str,
    ) -> Optional[Path]:
        """Save the final output to a file."""
        try:
            out_cfg = definition.output
            out_dir = Path(output_dir)
            out_dir.mkdir(parents=True, exist_ok=True)

            # Build filename
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            topic_slug = variables.get("topic", "output").lower()
            topic_slug = "".join(c if c.isalnum() else "_" for c in topic_slug)[:40]

            filename_template = out_cfg.file
            filename = render_template(filename_template, {
                "topic": topic_slug,
                "timestamp": timestamp,
                **variables,
            })
            # Ensure proper extension
            if not filename.endswith((".md", ".json", ".txt")):
                filename += ".md"

            output_path = out_dir / filename

            # Build document
            doc_parts = []

            if out_cfg.include_metadata:
                doc_parts.append(self._build_metadata_header(definition, variables, timestamp))

            doc_parts.append(raw_output)

            if out_cfg.include_verification and "verify_claims" in task_outputs:
                doc_parts.append("\n\n---\n\n## 🔍 Verification Report\n\n")
                doc_parts.append(task_outputs["verify_claims"])

            if out_cfg.include_metadata:
                doc_parts.append(self._build_metadata_footer(definition))

            final_doc = "\n".join(doc_parts)
            output_path.write_text(final_doc, encoding="utf-8")

            print_success(f"Report saved: {output_path}")
            return output_path

        except Exception as e:
            print_warning(f"Could not save output file: {e}")
            return None

    def _build_metadata_header(
        self, definition: WorkflowDefinition, variables: Dict[str, Any], timestamp: str
    ) -> str:
        """Build YAML frontmatter header for the output document."""
        topic = variables.get("topic", "Unknown")
        lines = [
            "---",
            f"title: \"{definition.workflow.name}\"",
            f"topic: \"{topic}\"",
            f"generated: \"{timestamp}\"",
            f"workflow: \"{definition.workflow.name}\"",
            f"version: \"{definition.workflow.version}\"",
            f"model: \"{definition.config.llm.model}\"",
            f"agents: [{', '.join(a.id for a in definition.agents)}]",
            "---\n",
        ]
        return "\n".join(lines)

    def _build_metadata_footer(self, definition: WorkflowDefinition) -> str:
        """Build metadata footer."""
        lines = [
            "\n\n---",
            f"*Generated by [Agentic Workflow Orchestrator](https://github.com/synthes-us)*  ",
            f"*Workflow: {definition.workflow.name} v{definition.workflow.version}*  ",
            f"*Model: {definition.config.llm.model}*  ",
            f"*Agents: {', '.join(a.id for a in definition.agents)}*",
        ]
        return "\n".join(lines)

    # ──────────────────────────── Dry Run ───────────────────────────────────

    def _dry_run(self, definition: WorkflowDefinition) -> ExecutionResult:
        """Show the execution plan without running."""
        from rich.table import Table

        console.print("\n[bold yellow]── DRY RUN MODE ──[/]\n")

        # Agents table
        agent_table = Table(title="Agents", border_style="cyan")
        agent_table.add_column("ID", style="bold")
        agent_table.add_column("Role")
        agent_table.add_column("Tools")
        for a in definition.agents:
            agent_table.add_row(a.id, a.role, ", ".join(a.tools) or "(none)")
        console.print(agent_table)

        # Tasks table (in execution order)
        task_table = Table(title="Task Execution Plan", border_style="green")
        task_table.add_column("#", style="dim")
        task_table.add_column("Task ID", style="bold")
        task_table.add_column("Agent")
        task_table.add_column("Depends On")
        for i, t in enumerate(topological_sort(definition.tasks), 1):
            deps = ", ".join(t.depends_on) if t.depends_on else "—"
            task_table.add_row(str(i), t.id, t.agent, deps)
        console.print(task_table)

        console.print(f"\n[bold]LLM:[/] {definition.config.llm.model}")
        console.print(f"[bold]Process:[/] {definition.config.process}")
        console.print(f"[bold]Retry:[/] {definition.config.retry_attempts} attempts, {definition.config.retry_delay}s base delay")
        console.print("\n[yellow]Dry run complete — no agents were executed.[/]")

        return ExecutionResult(
            success=True,
            workflow_name=definition.workflow.name,
            output="[DRY RUN]",
        )
