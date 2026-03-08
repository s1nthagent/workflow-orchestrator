"""
Schema definitions and validation for workflow YAML configs.
Uses Pydantic v2 for robust validation with helpful error messages.
"""
from __future__ import annotations
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator, model_validator


class LLMConfig(BaseModel):
    """LLM configuration block"""
    model: str = Field(default="gpt-4o-mini", description="Model identifier")
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: Optional[int] = Field(default=None)
    api_base: Optional[str] = Field(default=None, description="Custom API base URL (e.g. Ollama)")


class WorkflowConfig(BaseModel):
    """Top-level workflow configuration"""
    process: str = Field(default="sequential", pattern="^(sequential|hierarchical)$")
    max_rpm: int = Field(default=10, ge=1, le=100, description="Max requests per minute")
    verbose: bool = Field(default=True)
    memory: bool = Field(default=False, description="Enable CrewAI memory")
    llm: LLMConfig = Field(default_factory=LLMConfig)
    retry_attempts: int = Field(default=3, ge=1, le=10)
    retry_delay: float = Field(default=2.0, ge=0.5, description="Base retry delay in seconds")


class AgentConfig(BaseModel):
    """Agent definition"""
    id: str = Field(..., description="Unique agent identifier")
    role: str = Field(..., description="Agent's role title")
    goal: str = Field(..., description="Agent's primary objective (supports {variable} templating)")
    backstory: str = Field(..., description="Agent's background and personality")
    tools: List[str] = Field(default_factory=list, description="Tool names this agent can use")
    allow_delegation: bool = Field(default=False)
    max_iter: int = Field(default=5, ge=1, le=25)
    llm: Optional[LLMConfig] = Field(default=None, description="Override workflow-level LLM for this agent")
    verbose: bool = Field(default=True)

    @field_validator("id")
    @classmethod
    def validate_id(cls, v: str) -> str:
        if not v.replace("_", "").replace("-", "").isalnum():
            raise ValueError(f"Agent id '{v}' must be alphanumeric (underscores/hyphens ok)")
        return v


class TaskConfig(BaseModel):
    """Task definition"""
    id: str = Field(..., description="Unique task identifier")
    agent: str = Field(..., description="Agent id to execute this task")
    description: str = Field(..., description="What this task should do (supports {variable} templating)")
    expected_output: str = Field(..., description="Description of expected output format")
    depends_on: List[str] = Field(default_factory=list, description="Task ids that must complete first")
    async_execution: bool = Field(default=False)
    retry_on_fail: bool = Field(default=True)

    @field_validator("id")
    @classmethod
    def validate_id(cls, v: str) -> str:
        if not v.replace("_", "").replace("-", "").isalnum():
            raise ValueError(f"Task id '{v}' must be alphanumeric (underscores/hyphens ok)")
        return v


class OutputConfig(BaseModel):
    """Output configuration"""
    format: str = Field(default="markdown", pattern="^(markdown|json|text)$")
    file: str = Field(default="report_{topic}_{timestamp}.md")
    include_metadata: bool = Field(default=True)
    include_verification: bool = Field(default=True)
    directory: str = Field(default="output")


class WorkflowDefinition(BaseModel):
    """Root workflow definition (maps to full YAML file)"""
    workflow: WorkflowMetadata
    config: WorkflowConfig = Field(default_factory=WorkflowConfig)
    agents: List[AgentConfig] = Field(..., min_length=1)
    tasks: List[TaskConfig] = Field(..., min_length=1)
    output: OutputConfig = Field(default_factory=OutputConfig)

    @model_validator(mode="after")
    def validate_references(self) -> WorkflowDefinition:
        """Ensure all agent refs in tasks exist, and depends_on refs are valid."""
        agent_ids = {a.id for a in self.agents}
        task_ids = {t.id for t in self.tasks}

        for task in self.tasks:
            if task.agent not in agent_ids:
                raise ValueError(
                    f"Task '{task.id}' references unknown agent '{task.agent}'. "
                    f"Available agents: {sorted(agent_ids)}"
                )
            for dep in task.depends_on:
                if dep not in task_ids:
                    raise ValueError(
                        f"Task '{task.id}' depends on unknown task '{dep}'. "
                        f"Available tasks: {sorted(task_ids)}"
                    )

        # Check for circular dependencies
        _check_cycles(self.tasks)
        return self


class WorkflowMetadata(BaseModel):
    """Workflow metadata block"""
    name: str = Field(..., description="Human-readable workflow name")
    description: str = Field(default="", description="What this workflow does")
    version: str = Field(default="1.0.0")
    author: str = Field(default="Workflow Orchestrator")
    tags: List[str] = Field(default_factory=list)


def _check_cycles(tasks: List[TaskConfig]) -> None:
    """Topological sort to detect circular dependencies."""
    graph: Dict[str, List[str]] = {t.id: list(t.depends_on) for t in tasks}
    visited: set = set()
    in_stack: set = set()

    def dfs(node: str) -> None:
        if node in in_stack:
            raise ValueError(f"Circular dependency detected involving task '{node}'")
        if node in visited:
            return
        in_stack.add(node)
        visited.add(node)
        for dep in graph.get(node, []):
            dfs(dep)
        in_stack.discard(node)

    for task_id in graph:
        dfs(task_id)


def topological_sort(tasks: List[TaskConfig]) -> List[TaskConfig]:
    """Return tasks in dependency order (dependencies first)."""
    task_map = {t.id: t for t in tasks}
    result: List[TaskConfig] = []
    visited: set = set()

    def visit(task_id: str) -> None:
        if task_id in visited:
            return
        task = task_map[task_id]
        for dep in task.depends_on:
            visit(dep)
        visited.add(task_id)
        result.append(task)

    for t in tasks:
        visit(t.id)
    return result
