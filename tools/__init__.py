"""
Tool registry for the Workflow Orchestrator.
All tools are registered here and referenced by name in YAML configs.
"""
from .web_search import WebSearchTool
from .fact_checker import FactCheckerTool
from .markdown_writer import MarkdownWriterTool

# Registry: tool name (as used in YAML) → class
TOOL_REGISTRY: dict = {
    "web_search": WebSearchTool,
    "fact_checker": FactCheckerTool,
    "markdown_writer": MarkdownWriterTool,
}


def get_tool(name: str):
    """Instantiate a tool by its registry name."""
    if name not in TOOL_REGISTRY:
        available = sorted(TOOL_REGISTRY.keys())
        raise ValueError(
            f"Unknown tool '{name}'. Available tools: {available}"
        )
    return TOOL_REGISTRY[name]()


def list_tools() -> list[str]:
    return sorted(TOOL_REGISTRY.keys())
