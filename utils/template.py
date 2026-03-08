"""
Template rendering using Jinja2 for variable substitution in workflow YAML.
Supports {variable} Python-style and {{ variable }} Jinja2-style placeholders.
"""
from __future__ import annotations
import re
from typing import Any, Dict


def render_template(text: str, variables: Dict[str, Any]) -> str:
    """
    Render a template string with variable substitution.
    Supports both {variable} and {{ variable }} syntax.
    Missing variables are left as-is (not raised as errors in most cases).
    
    Args:
        text: Template string with {variable} placeholders
        variables: Dictionary of variable name → value
    
    Returns:
        Rendered string with variables substituted
    """
    if not variables or not text:
        return text

    result = text

    # First pass: handle {variable} style (Python format)
    for key, value in variables.items():
        placeholder = "{" + key + "}"
        result = result.replace(placeholder, str(value))

    # Second pass: handle {{ variable }} style (Jinja2)
    try:
        from jinja2 import Environment, Undefined
        
        class SilentUndefined(Undefined):
            """Return empty string for undefined variables instead of raising."""
            def __str__(self):
                return f"{{{{ {self._undefined_name} }}}}"
        
        env = Environment(undefined=SilentUndefined)
        template = env.from_string(result)
        result = template.render(**variables)
    except Exception:
        pass  # If Jinja2 fails, use what we have from the first pass

    return result


def extract_variables(text: str) -> list[str]:
    """Extract all {variable} placeholders from a template string."""
    # Match {word} patterns (not {{ }})
    pattern = r"(?<!\{)\{([a-zA-Z_][a-zA-Z0-9_]*)\}(?!\})"
    return list(set(re.findall(pattern, text)))


def render_dict(data: Any, variables: Dict[str, Any]) -> Any:
    """Recursively render all string values in a dict/list structure."""
    if isinstance(data, str):
        return render_template(data, variables)
    elif isinstance(data, dict):
        return {k: render_dict(v, variables) for k, v in data.items()}
    elif isinstance(data, list):
        return [render_dict(item, variables) for item in data]
    return data
